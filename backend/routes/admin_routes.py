# =============================================================================
# ADMIN ROUTES — Game control, month processing, event/choice management
# Uses the modular engine for all game logic.
# =============================================================================

import math
import re
from collections import defaultdict
from flask import Blueprint, request, jsonify, g
from supabase_client import supabase
from services.auth_service import admin_required
from services.game_service import (
    get_game_state, get_all_players, get_player, get_total_loans,
    get_admin_events_for_month, validate_rpc_payload,
    get_market_scenario_row
)
from engine.monthly_processor import process_month_for_player
from engine.market_engine import resolve_market_scenario
from models.constants import MARKET_REGIMES
from models.news_library import list_events, get_event, events_by_category
from engine.scoring import score_player_snapshot
from models.constants import TOTAL_MONTHS

admin_bp = Blueprint('admin', __name__)


def _admin_action(action, message, uid=None, payload=None, **result):
    errors = {
        'MONTH_BUSY': 'The month is processing. Retry after it finishes.',
        'MONTH_ONE_ONLY': 'Attendance and player resets are available only during Month 1.',
        'INVALID_PLAYER': 'Choose a registered player.',
        'ALREADY_PLAYING': 'A player who has started cannot be marked absent.',
        'STALE_PLAYER': 'Player or game changed. Refresh the roster before editing.',
        'INVALID_DEBT': 'Correct debt by reducing the outstanding balance. Use a loan for new borrowing.',
        'ROUND_LOCKED': 'Choose a future month between 2 and 12. Released rounds are locked.',
        'GAME_INACTIVE': 'The game is not active.',
    }
    try:
        supabase.rpc('admin_game_action', {
            'p_actor': g.admin_id, 'p_action': action, 'p_user': uid, 'p_data': payload or {}
        }).execute()
    except Exception as exc:
        for code, description in errors.items():
            if code in str(exc):
                return jsonify(error=description), 409
        return jsonify(error='Could not confirm the change. Refresh before retrying.'), 500
    return jsonify(message=message, **result)


@admin_bp.route('/start-game', methods=['POST'])
@admin_required
def start_game():
    return _admin_action('start', 'Game restarted. Player progress cleared.')


def _group_by_player(table, column, value):
    """Page through Supabase results even when a round has many loans or sales."""
    grouped = defaultdict(list)
    offset = 0
    while True:
        rows = (supabase.table(table).select('*').eq(column, value)
                .order('id').range(offset, offset + 499).execute().data or [])
        for row in rows:
            grouped[row['user_id']].append(row)
        if len(rows) < 500:
            return grouped
        offset += len(rows)


# ──────────────────────────────────────────────
# NEXT MONTH — Core monthly processing using engine
# ──────────────────────────────────────────────
@admin_bp.route('/next-month', methods=['POST'])
@admin_required
def next_month():
    """
    Process next month for ALL players using the modular engine.
    This is the backbone of the game loop.
    """
    req = request.get_json(silent=True)
    exp_month = req.get('expected_month') if isinstance(req, dict) else None
    if type(exp_month) is not int or not 1 <= exp_month <= TOTAL_MONTHS:
        return jsonify(error='Refresh the page and confirm the current month.'), 400
    game = get_game_state()

    if not game:
        return jsonify({"error": "Game control not found."}), 500

    curr_m = game['current_month']
    auto_events = bool(game.get('auto_events', False))
    auto_market = bool(game.get('auto_market', False))

    # Race condition protection
    if exp_month != curr_m:
        return jsonify({
            "error": f"Race condition blocked. System is on month {curr_m}."
        }), 409

    if game['game_status'] != 'active':
        return jsonify({"error": "Cannot advance — game is not active."}), 400

    next_m = curr_m + 1

    try:
        gate = supabase.rpc('begin_month_transition', {'p_expected_month': curr_m}).execute().data
    except Exception as e:
        if 'NO_PLAYERS' in str(e):
            return jsonify(error='At least one player must finish the initial allocation.'), 409
        if 'INVALID_TRANSITION' in str(e):
            return jsonify(error='The game changed. Refresh before advancing.'), 409
        return jsonify(error='Could not check readiness. Verify the database setup and try again.'), 503
    if not gate.get('ready'):
        count = gate['unlocked_count']
        hint = (' Open Players to mark absent anyone who has not started and will not attend.'
                if gate.get('unallocated_count') else '')
        return jsonify({'error': f'Cannot advance: {count} player(s) have not completed and locked their turn.' + hint,
                        'unlocked_count': count,
                        'unallocated_count': gate.get('unallocated_count', 0)}), 409

    def _restore_active():
        supabase.table('game_control').update({'game_status': 'active'}).eq('id', 1).eq('current_month', curr_m).eq('game_status', 'processing').execute()

    try:
        # Fetch all data
        players = get_all_players()
        if not players:
            return jsonify({"error": "No players found to process."}), 400

        if curr_m == TOTAL_MONTHS:
            scores = [{'user_id': p['user_id'], **score_player_snapshot(p)} for p in players]
            supabase.rpc('finish_game_atomically', {'p_scores': scores}).execute()
            return jsonify({'message': f'Month {TOTAL_MONTHS} completed. Game officially ended!'})

        admin_events = get_admin_events_for_month(next_m)

        # ── Resolve the month's market scenario ONCE, for everyone ──
        # Admin-authored row wins; unauthored months fall back to the engine's
        # correlated auto regime (or a flat month when auto_market is off).
        scenario_row = get_market_scenario_row(next_m)
        market_scenario = resolve_market_scenario(next_m, scenario_row, auto_market)

        # Accumulate batch operations
        updates_state = []
        updates_loans = []
        inserts_loans = []
        inserts_logs = []
        all_event_summaries = []

        loans_by_player = _group_by_player('player_loans', 'status', 'active')
        sales_by_player = _group_by_player('player_sales', 'month_to_credit', next_m)
        for player in players:
            uid = player['user_id']
            active_loans = loans_by_player[uid]
            pending_sales = sales_by_player[uid]

            # ── RUN THE ENGINE — route passes data, engine decides what to do ──
            result = process_month_for_player(
                player=player,
                month=next_m,
                admin_events=admin_events,
                active_loans=active_loans,
                pending_sales=pending_sales,
                auto_events=auto_events,
                auto_market=auto_market,
                market_scenario=market_scenario
            )

            # Collect batch data
            updates_state.append(result['updated_state'])

            for lu in result['loan_updates']:
                # Ensure all required fields for loan updates
                matching_loan = next((l for l in active_loans if l['id'] == lu['id']), {})
                updates_loans.append({
                    "id": lu['id'],
                    "user_id": uid,
                    "principal": float(matching_loan.get('principal', 0)),
                    "current_amount": lu['current_amount'],
                    "interest_rate": float(matching_loan.get('interest_rate', 0.12)),
                    "month_taken": int(matching_loan.get('month_taken', next_m)),
                    "status": lu['status']
                })

            inserts_loans.extend(result['new_loans'])

            # Build log entry
            summary = " | ".join(result['event_log'])
            inserts_logs.append({
                "user_id": uid,
                "month": next_m,
                "starting_cash": result['starting_cash'],
                "ending_cash": result['ending_cash'],
                "net_worth": result['net_worth'],
                "summary": summary
            })

            # Collect event summaries for response
            for ev in result.get('events_triggered', []):
                all_event_summaries.append({
                    "player": uid[:8],
                    "event": ev['name'],
                    "category": ev.get('category', 'unknown'),
                    "value": ev['value']
                })

        # Validate the batch payload
        err = validate_rpc_payload(updates_state, updates_loans, inserts_loans, inserts_logs)
        if err:
            return jsonify({"error": f"Validation failed: {err}"}), 500

        # Execute atomically via RPC
        payload = {
            "p_updates_player_state": updates_state,
            "p_updates_loans": updates_loans,
            "p_inserts_loans": inserts_loans,
            "p_inserts_logs": inserts_logs,
            "p_next_month": next_m
        }

        try:
            supabase.rpc('process_month_atomically', payload).execute()
        except Exception as e:
            return jsonify({"error": f"Database processing failed: {e}"}), 500

        # The RPC has already advanced and reopened the game.
        return jsonify({
            "message": f"Success! Advanced to Month {next_m}.",
            "month": next_m,
            "market": market_scenario,
            "players_processed": len(players),
            "events_triggered": len(all_event_summaries),
            "event_details": all_event_summaries[:20]  # Limit for response size
        })
    except Exception as e:
        return jsonify({'error': f'Month processing failed: {e}'}), 500
    finally:
        _restore_active()



# ──────────────────────────────────────────────
# END GAME MANUALLY
# ──────────────────────────────────────────────
@admin_bp.route('/end-game', methods=['POST'])
@admin_required
def end_game():
    return _admin_action('end', 'Game ended manually. Standings reflect current holdings.')


# ──────────────────────────────────────────────
# EVENT MANAGEMENT
# ──────────────────────────────────────────────
# QA-005: event_engine.apply_event_to_state only understands these
# type/target combinations — anything else silently no-ops (the engine
# just doesn't match a branch), so an admin typo previously vanished with
# no error. Validating here surfaces the mistake immediately instead.
_EVENT_TYPES = {'fixed', 'percentage'}
_EVENT_TARGETS = {'cash', 'stocks', 'gold', 'expense_increase'}
_PERCENTAGE_TARGETS = {'cash', 'stocks', 'gold'}  # expense_increase is fixed-only in the engine


@admin_bp.route('/admin/events', methods=['GET'])
@admin_required
def list_events_for_admin():
    return jsonify(supabase.table('events').select('*').order('month').execute().data or [])


@admin_bp.route('/event', methods=['POST'])
@admin_required
def add_event():
    data = request.json
    if not data:
        return jsonify({"error": "No data provided."}), 400

    try:
        month = int(data.get('month'))
    except (TypeError, ValueError):
        return jsonify({"error": "month is required and must be an integer."}), 400

    event_type = data.get('event_type')
    if event_type not in _EVENT_TYPES:
        return jsonify({"error": f"event_type must be one of {sorted(_EVENT_TYPES)}."}), 400

    impact_target = data.get('impact_target')
    if impact_target not in _EVENT_TARGETS:
        return jsonify({"error": f"impact_target must be one of {sorted(_EVENT_TARGETS)}."}), 400
    if event_type == 'percentage' and impact_target not in _PERCENTAGE_TARGETS:
        return jsonify({"error": "expense_increase is only valid for event_type 'fixed'."}), 400

    try:
        value = float(data.get('value'))
    except (TypeError, ValueError):
        return jsonify({"error": "value is required and must be a number."}), 400

    record = {
        "month": month,
        "event_name": data.get('event_name', 'Admin Event'),
        "event_type": event_type,
        "category": data.get('category') or 'admin',
        "impact_target": impact_target,
        "value": value,
        "description": data.get('description', '')
    }
    if not math.isfinite(value):
        return jsonify(error='Enter a finite amount.'), 400
    return _admin_action('event', 'Event scheduled.', payload=record)


@admin_bp.route('/event/<int:id>', methods=['DELETE'])
@admin_required
def del_event(id):
    return _admin_action('delete_event', 'Event removed.', payload={'id': id})


# ──────────────────────────────────────────────
# ADMIN DASHBOARD DATA
# ──────────────────────────────────────────────
@admin_bp.route('/admin/me', methods=['GET'])
@admin_required
def admin_me():
    """Lightweight check the admin login page uses to confirm admin rights."""
    return jsonify({"ok": True})


@admin_bp.route('/admin/players', methods=['GET'])
@admin_required
def admin_players():
    """All players with their name/email, ranked by Financial Health Score (ADR-008)."""
    res = supabase.table('player_state').select('*, users(name, email)').execute()
    players = res.data or []
    for player in players:
        player.update(score_player_snapshot(player))
    players.sort(key=lambda p: (float(p.get('financial_health_score') or 0),
                                float(p.get('net_worth') or 0)), reverse=True)
    game = get_game_state()
    return jsonify({"players": players, "game": game})


# ──────────────────────────────────────────────
# Correct balances without changing locked decisions or creating undocumented debt.
_EDITABLE = ('cash', 'stocks', 'gold', 'emergency_fund', 'loans')


@admin_bp.route('/admin/update-player', methods=['POST'])
@admin_required
def update_player():
    data = request.json or {}
    uid = data.get('user_id')
    if not uid or not any(k in data for k in _EDITABLE):
        return jsonify(error='Choose a player and at least one balance.'), 400
    current = get_player(uid)
    if not current:
        return jsonify(error='Player not found.'), 404
    debt = get_total_loans(uid)
    balances = {}
    for key in _EDITABLE:
        default = debt if key == 'loans' else current[key]
        try:
            amount = float(data.get(key, default))
        except (TypeError, ValueError, OverflowError):
            return jsonify(error='Enter numeric balances.'), 400
        if not math.isfinite(amount) or amount < 0 or round(amount, 2) != amount:
            return jsonify(error='Enter nonnegative balances with up to two decimal places.'), 400
        balances[key] = amount
    if balances['loans'] > debt:
        return jsonify(error='Debt corrections can only reduce existing loans.'), 400
    expected = {k: float(current[k]) for k in _EDITABLE}
    expected.update(month=current['month'], status=current['status'],
                    investment_portfolio=current['investment_portfolio'],
                    spouse_archetype=current.get('spouse_archetype'))
    if 'original' in data and data['original'] != {k:expected[k] for k in (*_EDITABLE, 'month')}:
        return jsonify(error='Balances changed. Refresh players and try again.'), 409
    scores = score_player_snapshot({**current, **balances})
    return _admin_action('correct', 'Player updated.', uid,
                         {**balances, **scores, 'expected': expected}, **scores)



# --------------------------------------------------
# GAME CONTROL SETTINGS - admin toggles the automatic layer.
# auto_events  = engine invents random emergencies/opportunities each month.
# auto_market  = stocks/gold move automatically each month.
# Both default OFF (manual control); admin flips them here. Emergency-fund
# interest and salary/expenses/loans are the fixed baseline, always on.
# --------------------------------------------------
@admin_bp.route('/admin/market', methods=['GET'])
@admin_required
def list_market_scenarios():
    """All authored scenarios + the preset regimes the admin can start from."""
    try:
        rows = supabase.table('market_scenarios').select('*').order('month').execute().data or []
    except Exception as e:
        return jsonify({"error": f"market_scenarios table missing? {e}"}), 500

    presets = [{
        "key": k,
        "name": v["name"],
        "reason": v["reason"],
        "stock_pct_range": v["stock"],
        "gold_pct_range": v["gold"],
        # Midpoint is what the admin gets if they click the preset.
        "stock_pct": round(sum(v["stock"]) / 2, 4),
        "gold_pct": round(sum(v["gold"]) / 2, 4)
    } for k, v in MARKET_REGIMES.items()]

    return jsonify({"scenarios": rows, "presets": presets})


@admin_bp.route('/admin/news', methods=['GET'])
@admin_required
def list_news():
    """
    The curated real-world news library, grouped by category, for the admin picker.
    Each entry carries the real headline, real date, the actual historical impact,
    and the lesson it teaches — so a round can be framed as a case study rather
    than as an arbitrary percentage.
    """
    return jsonify({
        "events": list_events(),
        "by_category": events_by_category()
    })


@admin_bp.route('/admin/news/apply', methods=['POST'])
@admin_required
def apply_news():
    """
    Apply a library news event to a month. This writes a normal market_scenarios
    row, so the engine path is identical whether the admin used the library, a
    preset, or hand-typed numbers — one code path, one source of truth.
    """
    d = request.json or {}
    key = d.get('key')
    try:
        month = int(d.get('month'))
    except (TypeError, ValueError):
        return jsonify({"error": "month is required."}), 400

    ev = get_event(key)
    if not ev:
        return jsonify({"error": f"Unknown news event '{key}'."}), 400
    if not (2 <= month <= TOTAL_MONTHS):
        return jsonify({"error": f"Choose a month from 2 to {TOTAL_MONTHS}."}), 400

    # The player-facing reason bundles the real context with the real historical
    # outcome, which is what makes this a case study instead of a random shock.
    reason = f"{ev['context']}\n\nWhat actually happened: {ev['real_note']}"

    row = {
        "month": month,
        "name": f"{ev['headline']} ({ev['date']})",
        "reason": reason,
        "stock_pct": ev['stock_pct'],
        "gold_pct": ev['gold_pct'],
        "regime": f"news:{key}"
    }
    return _admin_action('market', f"Month {month}: {ev['headline']}",
                         payload=row, scenario=row, lesson=ev['lesson'])


@admin_bp.route('/admin/market', methods=['POST'])
@admin_required
def set_market_scenario():
    """
    Author (or overwrite) the market scenario for a month. One scenario drives BOTH
    stocks and gold plus the reason shown to players, so 'war broke out, gold up,
    stocks down' is a single authored row rather than two unrelated numbers.
    """
    d = request.json or {}
    try:
        month = int(d.get('month'))
        stock_pct = float(d.get('stock_pct'))
        gold_pct = float(d.get('gold_pct'))
    except (TypeError, ValueError):
        return jsonify({"error": "month, stock_pct and gold_pct are required numbers."}), 400

    if not (2 <= month <= TOTAL_MONTHS):
        return jsonify({"error": f"Choose a month from 2 to {TOTAL_MONTHS}."}), 400

    name = (d.get('name') or '').strip()
    if not name:
        return jsonify({"error": "Scenario name is required."}), 400
    reason = (d.get('reason') or '').strip()
    if not reason:
        return jsonify({"error": "A reason is required — players must be told WHY the market moved."}), 400

    # Sanity bound. A -95% month is almost always a misplaced decimal, and it would
    # make the round unrecoverable for every player at once.
    for label, v in (("stock_pct", stock_pct), ("gold_pct", gold_pct)):
        if not (-0.60 <= v <= 0.60):
            return jsonify({"error": f"{label} must be between -0.60 and 0.60 (i.e. -60% to +60%)."}), 400

    row = {
        "month": month, "name": name, "reason": reason,
        "stock_pct": stock_pct, "gold_pct": gold_pct,
        "regime": d.get('regime') or 'authored'
    }
    return _admin_action('market', f'Month {month} market scenario saved.', payload=row, scenario=row)


@admin_bp.route('/admin/market/<int:month>', methods=['DELETE'])
@admin_required
def del_market_scenario(month):
    """Remove an authored scenario; the month reverts to the auto regime."""
    return _admin_action('delete_market', 'Scenario removed.', payload={'month': month})


@admin_bp.route('/admin/market/preview', methods=['GET'])
@admin_required
def preview_market():
    """
    Show the resolved 12-month market path exactly as the engine will run it,
    so the admin can see the arc before the event instead of discovering it live.
    """
    game = get_game_state() or {}
    auto_market = bool(game.get('auto_market', False))
    scenarios = supabase.table('market_scenarios').select('*').execute().data or []
    by_month = {row['month']: row for row in scenarios}
    out = []
    for m in range(2, TOTAL_MONTHS + 1):
        row = by_month.get(m)
        out.append({"month": m, **resolve_market_scenario(m, row, auto_market)})
    return jsonify({"auto_market": auto_market, "path": out})


@admin_bp.route('/admin/proposals', methods=['GET'])
@admin_required
def list_proposals():
    """Authored spouse proposals + the built-in defaults they override."""
    try:
        rows = supabase.table('spouse_proposals').select('*').order('id').execute().data or []
    except Exception as e:
        return jsonify({"error": f"spouse_proposals table missing? {e}"}), 500
    from services.negotiation_service import DEFAULT_PROPOSALS
    return jsonify({"proposals": rows,
                    "defaults": [{"archetype_id": k, **v} for k, v in DEFAULT_PROPOSALS.items()]})


@admin_bp.route('/admin/proposals', methods=['POST'])
@admin_required
def add_proposal():
    d = request.json or {}
    required = ("archetype_id", "kind", "title", "description", "amount_min", "amount_max")
    missing = [f for f in required if not d.get(f)]
    if missing:
        return jsonify({"error": f"Missing: {missing}"}), 400
    if d['kind'] not in ("lifestyle", "investment", "saving", "protection"):
        return jsonify({"error": "kind must be lifestyle, investment, saving or protection."}), 400
    try:
        lo, hi = float(d['amount_min']), float(d['amount_max'])
    except (TypeError, ValueError):
        return jsonify({"error": "amount_min/amount_max must be numbers."}), 400
    if lo > hi:
        return jsonify({"error": "amount_min cannot exceed amount_max."}), 400

    row = {"archetype_id": d['archetype_id'], "month": d.get('month') or None,
           "kind": d['kind'], "title": d['title'], "description": d['description'],
           "amount_min": lo, "amount_max": hi,
           "floor_ratio": float(d.get('floor_ratio') or 0.6),
           "ev_note": d.get('ev_note', '')}
    try:
        supabase.table('spouse_proposals').insert(row).execute()
    except Exception as e:
        return jsonify({"error": f"Save failed: {e}"}), 500
    return jsonify({"message": "Proposal added.", "proposal": row})


@admin_bp.route('/admin/proposals/<int:pid>', methods=['DELETE'])
@admin_required
def del_proposal(pid):
    try:
        supabase.table('spouse_proposals').delete().eq('id', pid).execute()
    except Exception as e:
        return jsonify({"error": f"Delete failed: {e}"}), 500
    return jsonify({"message": f"Proposal {pid} removed."})


@admin_bp.route('/admin/settings', methods=['POST'])
@admin_required
def update_settings():
    data = request.json or {}
    if 'marriage_round_active' in data or 'negotiation_enabled' in data:
        return jsonify(error='Marriage opens automatically in Month 6 and the family function in Month 7.'), 409
    fields = {k: data[k] for k in ('auto_market', 'auto_events') if k in data}
    if not fields or any(type(v) is not bool for v in fields.values()):
        return jsonify(error='Choose an automatic event or market setting.'), 400
    return _admin_action('settings', 'Settings updated.', payload=fields, **fields)


@admin_bp.route('/admin/attendance', methods=['POST'])
@admin_required
def attendance():
    data = request.json or {}
    if not data.get('user_id') or type(data.get('absent')) is not bool:
        return jsonify(error='Select a player and attendance status.'), 400
    return _admin_action('attendance', 'Attendance saved.', data['user_id'], {'absent': data['absent']})


# --------------------------------------------------
# PLAYER ROSTER - every provisioned login, and whether they have started.
# public.users has a row per created account (via the signup trigger). A
# player only gets a player_state row once they do their month-1 allocation,
# so "played" distinguishes started vs. waiting. Admins (public.admins) excluded.
# --------------------------------------------------
@admin_bp.route('/admin/roster', methods=['GET'])
@admin_required
def admin_roster():
    users = supabase.table('users').select('id, name, email').execute().data or []
    admin_rows = supabase.table('admins').select('user_id').execute().data or []
    played_rows = supabase.table('player_state').select('user_id').execute().data or []
    admin_ids = {r['user_id'] for r in admin_rows}
    played_ids = {r['user_id'] for r in played_rows}
    absent_rows = supabase.table('player_month_actions').select('user_id').eq('month', 0).eq('action_key', 'absent').execute().data or []
    absent_ids = {r['user_id'] for r in absent_rows}
    roster = []
    for u in users:
        if u['id'] in admin_ids:
            continue
        email = u.get('email') or ''
        username = email.split('@')[0] if '@' in email else email
        roster.append({
            'user_id': u['id'],
            'username': username,
            'name': u.get('name') or username,
            'played': u['id'] in played_ids,
            'absent': u['id'] in absent_ids and u['id'] not in played_ids,
        })
    roster.sort(key=lambda r: r['username'])
    game = get_game_state()
    return jsonify(roster=roster, can_mark=game['current_month'] == 1 and game['game_status'] == 'active')


# --------------------------------------------------
# CREATE PLAYER - admin provisions a login (username + password).
# Uses the service_role admin API to create the auth user; the
# on_auth_user_created trigger then creates the public.users profile row.
# Players log in with just a username; the real email is username@event.local.
# --------------------------------------------------
PLAYER_EMAIL_DOMAIN = 'event.local'
_USERNAME_RE = re.compile(r'^[a-z0-9_.-]{3,32}$')


@admin_bp.route('/admin/create-player', methods=['POST'])
@admin_required
def create_player():
    game = get_game_state()
    if game['game_status'] == 'processing' or (game['game_status'] == 'active' and game['current_month'] > 1):
        return jsonify(error='Registration closed after Month 1.'), 409
    data = request.json or {}
    username = str(data.get('username', '')).strip().lower()
    password = str(data.get('password', ''))
    name = str(data.get('name', '')).strip() or username

    if not _USERNAME_RE.match(username):
        return jsonify({"error": "Username must be 3-32 chars: letters, numbers, . _ - only."}), 400
    if len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters."}), 400

    email = f"{username}@{PLAYER_EMAIL_DOMAIN}"
    try:
        supabase.auth.admin.create_user({
            "email": email,
            "password": password,
            "email_confirm": True,
            "user_metadata": {"name": name},
        })
    except Exception as e:
        msg = str(e)
        if 'already' in msg.lower() or 'registered' in msg.lower() or 'exists' in msg.lower():
            return jsonify({"error": f"Username '{username}' already exists."}), 409
        return jsonify({"error": f"Could not create player: {msg}"}), 500

    return jsonify({"message": f"Player '{username}' created. They can log in now.", "username": username})


@admin_bp.route('/admin/reset-player', methods=['POST'])
@admin_required
def reset_player():
    data = request.json or {}
    uid = data.get('user_id')
    if not uid:
        return jsonify({"error": "user_id is required."}), 400
    return _admin_action('reset', 'Player reset. They can allocate again.', uid)


@admin_bp.post('/admin/solo')
@admin_required
def change_solo_access():
    body = request.get_json(silent=True)
    mode = body.get('mode') if isinstance(body, dict) else None
    if mode not in ('open', 'finish', 'paused'):
        return jsonify(error='Choose a valid guest access setting.'), 400
    result = supabase.table('solo_control').update({'mode': mode}).eq('id', 1).execute()
    if not result.data:
        return jsonify(error='Solo play is unavailable.'), 503
    return jsonify(mode=result.data[0]['mode'])
