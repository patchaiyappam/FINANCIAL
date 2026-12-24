# =============================================================================
# PLAYER ROUTES — All player-facing API endpoints
# =============================================================================

import math
from flask import Blueprint, request, jsonify, g
from supabase_client import supabase
from services.auth_service import get_user_id as authenticated_id
from services.game_service import (
    get_all_event_logs, get_market_scenario_row, allocation_key, PlayerTxnError
)
from services.live_reads import init_screens, screens
from models.constants import (
    INITIAL_BUDGET, SELL_PENALTY_RATE, BIKE_DOWN_PAYMENT,
    LIFESTYLE_COSTS, ARCHETYPES, WEDDING_COST, SPOUSE_BASE_EXPENSE, MARRIAGE_MONTH,
    MONTHLY_INCOME, LOAN_INTEREST_RATE, LOAN_TERM_OPTIONS, LOAN_MIN_AMOUNT,
    MAX_EMI_TO_INCOME, INSURANCE_PLANS,
    NEGOTIATION_MAX_ROUNDS, SATISFACTION_START, FESTIVAL_EVENT
)
from services import solo_service
from services import game_service as hosted
from services import negotiation_service as negsvc
from services import festival_service, family_budget
from services import ai_service
from models.negotiation_intents import IntentError, validate
from engine.monthly_processor import _amortized_emi, household_expenses
from engine.scoring import calculate_financial_health_score
from engine.market_engine import (
    calculate_risk_score, resolve_market_scenario, calculate_inflation_adjustment
)
from engine.investment_engine import (
    INVESTMENT_PRODUCTS, add_investment_lot, empty_portfolio, normalize_portfolio,
    portfolio_value, portfolio_locked_value, portfolio_risk_exposure, sell_investment
)

player_bp = Blueprint('player', __name__)


@player_bp.record_once
def setup_live_reads(state):
    init_screens(state.app)


def get_user_id(req):
    uid = authenticated_id(req)
    if uid:
        g.player_id = uid
    return uid


def player_identity(req):
    if g.get('solo'):
        return g.solo.data['id']
    return get_user_id(req)


def get_game_state():
    return g.solo.game if g.get('solo') else hosted.get_game_state()


def get_player(uid):
    return g.solo.player if g.get('solo') else hosted.get_player(uid)


def get_active_loans(uid):
    return g.solo.loans if g.get('solo') else hosted.get_active_loans(uid)


def allocation_done(uid, month):
    if g.get('solo'):
        return g.solo.has_action(month, allocation_key(month))
    return hosted.allocation_done(uid, month)


def require_playable(uid):
    if g.get('solo'):
        if g.solo.game['game_status'] != 'active':
            return None, None, ('Solo play is unavailable.', 409)
        return g.solo.player, g.solo.game, None
    return hosted.require_playable(uid)


def apply_player_txn(*args, **kwargs):
    if g.get('solo'):
        return g.solo.apply(*args, **kwargs)
    return hosted.apply_player_txn(*args, **kwargs)


def save_log(row):
    if g.get('solo'):
        g.solo.log(row)
    else:
        supabase.table('player_month_log').insert(row).execute()


def _finite_amount(data, key, default=0.0):
    """Parse a currency amount and reject NaN, infinity and sub-cent values."""
    value = float(data.get(key, default) or 0)
    if not math.isfinite(value) or value < 0 or abs(value * 100 - round(value * 100)) > 1e-7:
        raise ValueError(f"{key} must be a finite nonnegative amount with at most two decimals.")
    return round(value, 2)


# ──────────────────────────────────────────────
# GAME STATUS
# ──────────────────────────────────────────────
@player_bp.route('/game-status', methods=['GET'])
def get_status():
    if request.args.get('watch') == '1':
        live = screens()
        uid = None
        if 'Authorization' in request.headers:
            uid = get_user_id(request)
            if not uid:
                return jsonify(error="Unauthorized"), 401
        response = jsonify(game=live.game(), revision=live.version(uid))
        response.cache_control.no_store = True
        return response
    return jsonify(get_game_state())


# ──────────────────────────────────────────────
# CASE STUDY
# ──────────────────────────────────────────────
@player_bp.route('/case-study', methods=['GET'])
def get_case_study():
    res = supabase.table('case_study').select('*').limit(1).execute()
    return jsonify({**(res.data[0] if res.data else {}),
                    'lifestyles': LIFESTYLE_COSTS, 'initial_budget': INITIAL_BUDGET})


# ──────────────────────────────────────────────
# MONTH 1 ALLOCATION
# Backend validates total = ₹1,00,000
# ──────────────────────────────────────────────
@player_bp.route('/allocate', methods=['POST'])
def allocate_month1():
    user_id = player_identity(request)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    game = get_game_state()
    if not game or game['game_status'] != 'active' or game['current_month'] != 1:
        return jsonify({"error": "Game is not currently active."}), 400

    # Check if player already allocated
    existing = get_player(user_id)
    if existing:
        return jsonify({"error": "You have already allocated for this game."}), 400

    data = request.json
    if not isinstance(data, dict):
        return jsonify({"error": "Allocation data must be an object."}), 400
    try:
        fields = ['rent', 'transport', 'food', 'family', 'stocks',
                   'gold', 'emergency_fund', 'misc', 'bike_down_payment', *INVESTMENT_PRODUCTS.keys()]
        amounts = {field: _finite_amount(data, field) for field in fields}
        total = sum(amounts.values())
    except (ValueError, TypeError):
        return jsonify({"error": "Invalid numerical data."}), 400

    if abs(total - INITIAL_BUDGET) > 0.1:
        return jsonify({
            "error": f"Must allocate exactly ₹{INITIAL_BUDGET:,}. Current total: ₹{total:,.0f}"
        }), 400

    bike_status = data.get('bike_status', False)
    if not isinstance(bike_status, bool):
        return jsonify({"error": "bike_status must be true or false."}), 400
    down_payment = amounts['bike_down_payment']
    if bike_status and down_payment != BIKE_DOWN_PAYMENT:
        return jsonify({"error": f"A bike requires the full ₹{BIKE_DOWN_PAYMENT:,} down payment."}), 400
    if not bike_status and down_payment != 0:
        return jsonify({"error": "Set the bike down payment to zero when you do not buy a bike."}), 400
    lifestyle = data.get('lifestyle_type', 'city')

    if lifestyle not in ('city', 'outer'):
        return jsonify({"error": "Invalid lifestyle type. Must be 'city' or 'outer'."}), 400

    stocks = float(data.get('stocks', 0))
    gold_val = float(data.get('gold', 0))
    emergency = float(data.get('emergency_fund', 0))
    try:
        investment_allocations = {key: amounts[key] for key in INVESTMENT_PRODUCTS}
    except (ValueError, TypeError):
        return jsonify({"error": "Investment allocation values must be numbers."}), 400

    # Money conservation: everything the player didn't invest and didn't spend
    # on the bike stays as starting CASH. Previously only 'misc' was kept and
    # the rent/transport/food/family buckets silently vanished (and month-1 net
    # worth was hard-coded to the full budget), which made net worth appear to
    # crash between month 1 and month 2. Recurring living costs are charged from
    # month 2 onward by the monthly processor, so month-1 living isn't lost here.
    bike_down_payment = down_payment
    cash = (float(data.get('misc', 0)) + float(data.get('rent', 0))
            + float(data.get('transport', 0)) + float(data.get('food', 0))
            + float(data.get('family', 0)))

    # The bike down payment is the one bucket genuinely consumed — it buys the
    # bike (which grants the transport discount + EMI). Only deduct it if a bike
    # was actually purchased, so the money can't disappear on a mismatch.
    if not bike_status:
        cash += bike_down_payment  # no bike bought → keep the money as cash
        bike_down_payment = 0

    # Validate no negative values
    if any(v < 0 for v in [cash, stocks, gold_val, emergency, bike_down_payment, *investment_allocations.values()]):
        return jsonify({"error": "Allocation values cannot be negative."}), 400

    investment_portfolio = empty_portfolio()
    for product_key, amount in investment_allocations.items():
        if amount > 0:
            investment_portfolio = add_investment_lot(investment_portfolio, product_key, amount, 1)
    other_investments = portfolio_value(investment_portfolio)

    # Honest month-1 net worth = liquid assets + all investment holdings - liabilities.
    # The bike down payment is spent, so it is not counted as an asset.
    initial_net_worth = cash + stocks + gold_val + emergency + other_investments

    # Initial risk + Financial Health Score (ADR-008) — deterministic from allocation
    initial_state = {"cash": cash, "stocks": stocks, "gold": gold_val,
                     "emergency_fund": emergency, "investment_portfolio": investment_portfolio, "loans": 0}
    initial_risk = calculate_risk_score(initial_state)
    monthly_expense = LIFESTYLE_COSTS.get(lifestyle, LIFESTYLE_COSTS['city'])['total']
    initial_score = calculate_financial_health_score(
        net_worth=initial_net_worth, month=1,
        emergency_fund=emergency, monthly_expense=monthly_expense,
        loans=0, total_assets=cash + stocks + gold_val + emergency + other_investments,
        risk_score=initial_risk, discipline_avg=100
    )

    new_state = {
        "user_id": user_id,
        "month": 1,
        "cash": cash,
        "stocks": stocks,
        "gold": gold_val,
        "emergency_fund": emergency,
        "investment_portfolio": investment_portfolio,
        "lifestyle_type": lifestyle,
        "bike_status": bike_status,
        "bike_lock_in_months": 3 if bike_status else 0,
        "loans": 0,
        "pending_cash_next_month": 0,
        "net_worth": initial_net_worth,
        "trust_score": 0,
        "risk_level": initial_risk,
        "discipline_score": 100,
        "financial_health_score": initial_score['score'],
        "status": "waiting"
    }

    try:
        if g.get('solo'):
            g.solo.initialize(new_state)
            new_state = g.solo.player
        else:
            new_state = supabase.rpc('initialize_player', {'p_state': new_state}).execute().data
    except Exception as e:
        if 'PLAYER_ABSENT' in str(e):
            return jsonify(error='Marked absent. Ask your host to restore your place in Month 1.'), 409
        print(f"DEBUG: Allocation Database Error: {e}")
        return jsonify({"error": f"Database processing failed: {str(e)}"}), 500

    return jsonify({
        "message": "Month 1 allocation confirmed. Your turn is locked.",
        "state": new_state
    })


# ──────────────────────────────────────────────
# DASHBOARD — Full player state + event history
# ──────────────────────────────────────────────
@player_bp.route('/dashboard', methods=['GET'])
def get_dashboard():
    user_id = player_identity(request)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    if g.get('solo'):
        revision = g.solo.version
        rows = dict(g.solo.data, player_loans=g.solo.loans)
    else:
        revision = screens().version(user_id)
        rows = hosted.get_dashboard_rows(user_id)
    player = rows.get('player_state')
    if not player:
        return jsonify({"error": "No player state found"}), 404

    loans_detail = rows['player_loans']
    outstanding = sum(float(loan['current_amount']) for loan in loans_detail)
    player['loans'] = round(outstanding, 2)
    # Derived values are refreshed from the same authoritative snapshot scorer
    # used by the final leaderboard, so purchases, sales and other live actions
    # are reflected before the next monthly roll.
    from engine.scoring import score_player_snapshot
    player.update(score_player_snapshot(player))
    game = get_game_state()
    trust_scores = rows['player_relative_score']
    event_logs = sorted(rows['player_month_log'], key=lambda row: row['month'])
    portfolio = normalize_portfolio(player.get('investment_portfolio') or {})
    portfolio_total = portfolio_value(portfolio)
    portfolio_principal = sum(float(lot['principal']) for lots in portfolio.values() for lot in lots)
    monthly_fee_estimate = sum(
        float(lot['value']) * float(INVESTMENT_PRODUCTS[key].get('monthly_fee', 0))
        for key, lots in portfolio.items() for lot in lots
    )
    future_maturities = [int(lot['maturity_month']) for key, lots in portfolio.items()
                         if key not in ('ppf', 'nps') for lot in lots
                         if lot.get('maturity_month') is not None and int(lot['maturity_month']) > int(player['month'])]
    investment_summary = {
        'value': portfolio_total,
        'principal': round(portfolio_principal, 2),
        'profit_loss': round(portfolio_total - portfolio_principal, 2),
        'estimated_monthly_fees': round(monthly_fee_estimate, 2),
        'locked_value': portfolio_locked_value(portfolio, int(player['month'])),
        'risk_weighted_exposure': portfolio_risk_exposure(portfolio),
        'next_maturity_month': min(future_maturities) if future_maturities else None,
        'products': INVESTMENT_PRODUCTS,
    }

    # ── Courtship & Spouse metadata ──
    revealed_rows = rows['player_spouse_reveals']
    for row in revealed_rows:
        row['revealed_value'] = _get_revealed_value(row['archetype_id'], row['trait_key'])
    
    spouse_options = []
    for arch_id, data in ARCHETYPES.items():
        spouse_options.append({
            "id": arch_id,
            "name": data["name"],
            "description": data["description"],
            "income": data["income"],
            "expense": SPOUSE_BASE_EXPENSE + data["expense_mod"],
            "assets": data["stocks"] + data["gold"] + data["ef"],
            "debt": data["loan"]
        })
        
    courtship = {
        "marriage_month": MARRIAGE_MONTH,
        "wedding_cost": WEDDING_COST,
        "spouse_base_expense": SPOUSE_BASE_EXPENSE,
        "extra_date_cost": 0,
        "spouse_options": spouse_options,
        "reveals": revealed_rows,
        "dates_used": len(revealed_rows)
    }

    # ── Market scenario for the month just played (what happened and WHY) ──
    month = int(player.get('month') or 1)
    scenario_row = None if g.get('solo') else get_market_scenario_row(month)
    if scenario_row:
        market = {
            "name": scenario_row.get('name'),
            "reason": scenario_row.get('reason'),
            "stock_pct": float(scenario_row.get('stock_pct') or 0),
            "gold_pct": float(scenario_row.get('gold_pct') or 0),
            "source": "admin"
        }
    else:
        game_auto = bool((game or {}).get('auto_market', False))
        market = resolve_market_scenario(month, None, game_auto)

    # ── Loan detail (the dashboard previously showed only a balance number) ──
    actions = {a['action_key'] for a in rows['player_month_actions'] if a['month'] == month}
    loan_info = family_budget.loan_limits(loans_detail, f"loan:{month}" in actions)

    # ── Allocation status: what the player must still do this round ──
    allocation = {
        "required": month >= 2 and float(player.get('cash', 0)) > 0.5,
        "done": allocation_key(month) in actions,
        "available_cash": round(float(player.get('cash', 0)), 2),
        "record": next((r for r in rows['player_month_allocations'] if r['month'] == month), None)
    }

    response = jsonify({
        "revision": revision,
        "player": player,
        "game": game,
        "choices": [],
        "trust_scores": trust_scores,
        "event_logs": event_logs,
        "courtship": courtship,
        "expenses": household_expenses(player, month),
        "market": market,
        "loan_info": loan_info,
        "allocation": allocation,
        "insurance": {
            "current": player.get('insurance_plan') or 'none',
            "plans": [{"id": k, **v} for k, v in INSURANCE_PLANS.items()]
        },
        "investment_summary": investment_summary,
        "negotiation": _dashboard_negotiation(user_id, player, game)
    })
    response.cache_control.no_store = True
    return response


def _dashboard_negotiation(user_id, player, game):
    """Negotiation state for the dashboard. Never raises — it is one panel."""
    try:
        ctx, err = _negotiation_context(user_id, player, game)
        if err:
            return {"active": False, "note": err}
        return {
            "active": True,
            "proposal": ctx['proposal'],
            "income": MONTHLY_INCOME + ARCHETYPES[ctx['archetype']]['income'],
            "round": ctx['round'],
            "max_rounds": NEGOTIATION_MAX_ROUNDS,
            "satisfaction": ctx['satisfaction'],
            "history": [
                {"round": r.get('round'), "raw_text": r.get('raw_text'),
                 "intent": r.get('intent'), "outcome": r.get('outcome')}
                for r in ctx['history'] if r.get('confirmed')
            ],
        }
    except Exception:
        return {"active": False, "note": "unavailable"}


# ──────────────────────────────────────────────
# MONTHLY ALLOCATION (months 2-12)
# The core loop fix: every month the player must decide where their available
# cash goes. Previously allocation happened ONCE in month 1 and cash simply piled
# up untouched for the remaining 11 rounds, so the player was a spectator and the
# only decision that ever mattered was made before they had seen a single event.
# ──────────────────────────────────────────────
@player_bp.route('/allocate-month', methods=['POST'])
def allocate_month():
    user_id = player_identity(request)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    # A-02: unified gate — active game + turn not locked/processing.
    player, game, err = require_playable(user_id)
    if err:
        return jsonify({"error": err[0]}), err[1]

    month = int(player['month'])
    if month < 2:
        return jsonify({"error": "Month 1 uses the initial allocation screen."}), 400

    if allocation_done(user_id, month):
        return jsonify({"error": f"You have already allocated for Month {month}."}), 400

    available = float(player.get('cash', 0))
    if available <= 0:
        return jsonify({"error": "You have no cash available to allocate."}), 400

    data = request.json or {}
    if not isinstance(data, dict):
        return jsonify({"error": "Allocation data must be an object."}), 400
    try:
        to_stocks = _finite_amount(data, 'stocks')
        to_gold = _finite_amount(data, 'gold')
        to_ef = _finite_amount(data, 'emergency_fund')
        to_prepay = _finite_amount(data, 'loan_prepay')
        investment_allocations = {key: _finite_amount(data, key) for key in INVESTMENT_PRODUCTS}
    except (ValueError, TypeError):
        return jsonify({"error": "Invalid numerical data."}), 400

    buckets = [to_stocks, to_gold, to_ef, to_prepay, *investment_allocations.values()]
    if any(v < 0 for v in buckets):
        return jsonify({"error": "Allocation values cannot be negative."}), 400

    # ── Money conservation by CONSTRUCTION ────────────────────────────────────
    # Whatever the player does not invest simply stays as cash. The server derives
    # the residual instead of requiring the client to send a `keep_cash` that sums
    # to exactly `available`.
    #
    # The old "must total exactly" rule was unshippable: `cash` carries decimals
    # from market growth (e.g. 8117.51), the frontend rendered it with Math.floor
    # (8,117) while the backend rendered it with round() (8,118), and the client
    # re-parsed its own DISPLAYED string back into a number. The player allocated
    # every rupee the screen showed them and still got
    # "Must allocate exactly ... 8,118 / current total 8,117" with no way to win.
    # Deriving the remainder here removes the whole class of bug AND the rule the
    # player had to satisfy.
    invested = sum(buckets)
    updated_portfolio = normalize_portfolio(player.get('investment_portfolio') or {})
    for product_key, amount in investment_allocations.items():
        if amount > 0:
            updated_portfolio = add_investment_lot(updated_portfolio, product_key, amount, month)
    available = round(available, 2)
    invested = round(invested, 2)
    if invested > available:
        return jsonify({
            "error": f"You allocated ₹{invested:,.0f} but only have ₹{available:,.0f} available."
        }), 400

    keep_cash = round(available - invested, 2)

    # ── Loan prepayment: cannot prepay more than is outstanding ──
    active_loans = get_active_loans(user_id) if to_prepay else []
    outstanding = sum(float(l['current_amount']) for l in active_loans)
    if to_prepay > round(outstanding, 2):
        return jsonify({
            "error": f"Prepayment ₹{to_prepay:,.0f} exceeds outstanding debt of ₹{outstanding:,.0f}."
        }), 400

    # Prepayment distribution (oldest-loan-first), computed from the snapshot and
    # applied atomically below as loan_updates.
    loan_writes = []
    remaining_prepay = to_prepay
    for loan in sorted(active_loans, key=lambda l: l['id']):
        if remaining_prepay <= 0:
            break
        bal = float(loan['current_amount'])
        pay = min(bal, remaining_prepay)
        new_bal = round(bal - pay, 2)
        remaining_prepay -= pay
        loan_writes.append({
            "id": loan['id'],
            "current_amount": new_bal,
            "status": 'paid' if new_bal <= 0.01 else 'active'
        })

    # A-01: one atomic, row-locked transaction. Balances move as ADDITIVE deltas
    # (cash out, assets in, loans down) so a concurrent loan/relative/etc. composes
    # correctly instead of racing. The alloc:{month} claim is inside the same txn.
    # require_cash carries the ±1 rupee tolerance the old max(0, available-invested)
    # allowed for float/display rounding.
    try:
        apply_player_txn(
            user_id, month, action_key=allocation_key(month),
            require_cash=invested,
            deltas={
                "cash": -invested,
                "stocks": round(to_stocks, 2),
                "gold": round(to_gold, 2),
                "emergency_fund": round(to_ef, 2),
                "loans": -round(to_prepay, 2),
            },
            sets={"investment_portfolio": updated_portfolio},
            recompute_networth=True,
            loan_updates=loan_writes,
        )
    except PlayerTxnError as e:
        if e.kind == 'DUPLICATE_ACTION':
            return jsonify({"error": f"You have already allocated for Month {month}."}), 400
        if e.kind == 'INSUFFICIENT_CASH':
            return jsonify({"error": "Your available cash changed — refresh and try again."}), 409
        if e.kind == 'PLAYER_NOT_FOUND':
            return jsonify({"error": "No player state found."}), 404
        return jsonify({"error": "Allocation could not be processed. No money moved."}), 400
    except Exception as e:
        print(f"DEBUG: Monthly allocation DB error: {e}")
        return jsonify({"error": f"Database processing failed: {str(e)}"}), 500

    # Best-effort allocation record (audit/dashboard display; not a balance).
    try:
        record = {
            "user_id": user_id,
            "month": month,
            "available_cash": round(available, 2),
            "to_stocks": round(to_stocks, 2),
            "to_gold": round(to_gold, 2),
            "to_emergency_fund": round(to_ef, 2),
            "investment_allocations": {key: round(value, 2) for key, value in investment_allocations.items() if value > 0},
            "to_loan_prepay": round(to_prepay, 2),
            "kept_as_cash": round(keep_cash, 2)
        }
        if g.get('solo'):
            g.solo.data['player_month_allocations'].append(record)
        else:
            supabase.table('player_month_allocations').insert(record).execute()
    except Exception as e:
        print(f"DEBUG: allocation record insert failed: {e}")

    return jsonify({
        "message": f"Month {month} allocation confirmed.",
        "allocated": {
            "stocks": to_stocks, "gold": to_gold, "emergency_fund": to_ef,
            "investments": {key: value for key, value in investment_allocations.items() if value > 0},
            "loan_prepay": to_prepay, "kept_as_cash": keep_cash
        }
    })


# ──────────────────────────────────────────────
# INSURANCE — buy / change / cancel cover
# Replaces the Social Investment (trust) mechanic, which cost the player real
# money while contributing almost nothing to the ADR-008 score and teaching no
# financial lesson. Insurance is a genuine risk-management decision.
# ──────────────────────────────────────────────
@player_bp.route('/insurance', methods=['POST'])
def set_insurance():
    user_id = player_identity(request)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    # A-02: unified gate — active game + turn not locked/processing.
    player, game, err = require_playable(user_id)
    if err:
        return jsonify({"error": err[0]}), err[1]

    plan_id = (request.json or {}).get('plan', 'none')
    if plan_id not in INSURANCE_PLANS:
        return jsonify({"error": f"Unknown plan. Choose one of {list(INSURANCE_PLANS)}."}), 400

    try:
        apply_player_txn(user_id, player['month'], sets={'insurance_plan': plan_id})
    except PlayerTxnError as e:
        return jsonify({'error': str(e)}), 409
    except Exception as e:
        return jsonify({"error": f"Database processing failed: {str(e)}"}), 500

    plan = INSURANCE_PLANS[plan_id]
    return jsonify({
        "message": f"Cover set to {plan['name']}."
                   + (f" Rs{plan['premium']:,}/month will be deducted from next month."
                      if plan['premium'] else " No premium."),
        "plan": {"id": plan_id, **plan}
    })


# ──────────────────────────────────────────────
# TAKE A LOAN (player-initiated)
# Previously the dashboard rendered a loan BALANCE but there was no way to
# borrow — the only loans that existed were the involuntary auto-loans issued
# when a player went cash-negative. This makes debt a strategy, not a punishment.
# ──────────────────────────────────────────────
@player_bp.route('/loan', methods=['POST'])
def take_loan():
    user_id = player_identity(request)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    # A-02: unified gate — active game + turn not locked/processing.
    player, game, err = require_playable(user_id)
    if err:
        return jsonify({"error": err[0]}), err[1]

    month = int(player['month'])
    data = request.json or {}
    if not isinstance(data, dict):
        return jsonify({"error": "Loan request must be an object."}), 400
    try:
        amount = _finite_amount(data, 'amount')
        term = int(data.get('term_months', 6))
    except (ValueError, TypeError):
        return jsonify({"error": "Invalid loan request."}), 400

    if term not in LOAN_TERM_OPTIONS:
        return jsonify({"error": f"Term must be one of {LOAN_TERM_OPTIONS} months."}), 400

    if amount < LOAN_MIN_AMOUNT:
        return jsonify({"error": f"Minimum loan is ₹{LOAN_MIN_AMOUNT:,}."}), 400

    limits = family_budget.loan_limits(get_active_loans(user_id), False)
    outstanding, debt_cap = limits["outstanding"], limits["debt_cap"]
    if outstanding + amount > debt_cap:
        headroom = max(0, debt_cap - outstanding)
        return jsonify({
            "error": f"Debt ceiling is ₹{debt_cap:,.0f}. You can borrow at most "
                     f"₹{headroom:,.0f} more."
        }), 400

    # ── EMI affordability: total EMIs may not exceed MAX_EMI_TO_INCOME of income ──
    new_emi = _amortized_emi(amount, LOAN_INTEREST_RATE, term)
    existing_emi, emi_cap = limits["monthly_emi"], limits["emi_cap"]
    if existing_emi + new_emi > emi_cap:
        return jsonify({
            "error": f"EMI ₹{new_emi:,.0f} would push your total monthly repayment to "
                     f"₹{existing_emi + new_emi:,.0f}, above the ₹{emi_cap:,.0f} limit "
                     f"({int(MAX_EMI_TO_INCOME*100)}% of income). Borrow less or pick a longer term."
        }), 400

    # A-01: atomic apply. loan:{month} idempotency (one voluntary loan/month) is now
    # claimed inside the row-locked transaction, and cash/loans move as ADDITIVE deltas
    # so a concurrent allocate/relative/etc. cannot lose or duplicate the credit.
    try:
        apply_player_txn(
            user_id, month, action_key=f"loan:{month}",
            deltas={"cash": round(amount, 2), "loans": round(amount, 2)},
            loan_inserts=[{
                "principal": round(amount, 2), "current_amount": round(amount, 2),
                "interest_rate": LOAN_INTEREST_RATE, "month_taken": month,
                "term_months": term, "loan_type": "player",
                "emi": round(new_emi, 2), "status": "active",
            }],
        )
    except PlayerTxnError as e:
        if e.kind == 'DUPLICATE_ACTION':
            return jsonify({"error": "You have already taken a loan this month."}), 400
        if e.kind == 'PLAYER_NOT_FOUND':
            return jsonify({"error": "No player state found."}), 404
        return jsonify({"error": "Loan could not be processed. No money moved."}), 400
    except Exception as e:
        print(f"DEBUG: Loan DB error: {e}")
        return jsonify({"error": f"Database processing failed: {str(e)}"}), 500

    total_repay = new_emi * term
    return jsonify({
        "message": f"Loan of ₹{amount:,.0f} approved and credited to your cash.",
        "emi": round(new_emi, 2),
        "term_months": term,
        "interest_rate": LOAN_INTEREST_RATE,
        "total_repayment": round(total_repay, 2),
        "total_interest": round(total_repay - amount, 2)
    })


# ──────────────────────────────────────────────
# LOAN QUOTE — preview EMI before committing
# ──────────────────────────────────────────────
@player_bp.route('/loan/quote', methods=['POST'])
def loan_quote():
    user_id = player_identity(request)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    data = request.json or {}
    try:
        if not isinstance(data, dict):
            return jsonify({"error": "Quote request must be an object."}), 400
        amount = _finite_amount(data, 'amount')
        term = int(data.get('term_months', 6))
    except (ValueError, TypeError):
        return jsonify({"error": "Invalid request."}), 400

    if term not in LOAN_TERM_OPTIONS or amount <= 0:
        return jsonify({"error": "Invalid amount or term."}), 400

    emi = _amortized_emi(amount, LOAN_INTEREST_RATE, term)
    total = emi * term
    return jsonify({
        "amount": amount,
        "term_months": term,
        "interest_rate": LOAN_INTEREST_RATE,
        "emi": round(emi, 2),
        "total_repayment": round(total, 2),
        "total_interest": round(total - amount, 2)
    })


# ──────────────────────────────────────────────
# SPOUSE NEGOTIATION (ADR-014)
#
# TWO-STEP by design. /negotiate only INTERPRETS — it moves no money and writes
# no state beyond the audit row. The player must then confirm the interpretation
# via /negotiate/commit before the rules engine runs. That confirmation gate is
# an ADR-003 constraint: we never spend someone's money on an inference they
# have not seen and agreed to.
# ──────────────────────────────────────────────
def _negotiation_context(user_id, player, game):
    """Shared state for both negotiation endpoints."""
    arch = player.get('spouse_archetype')
    if not arch or arch == 'single':
        return None, "You are not married."
    if not (game or {}).get('negotiation_enabled'):
        return None, "The organizer has not opened conversations yet."

    month = int(player['month'])
    if month != FESTIVAL_EVENT["month"]:
        return None, "The family function conversation opens in Month " + str(FESTIVAL_EVENT["month"]) + "."

    proposal = festival_service.generate_festival_budget(user_id, month, arch)
    if not proposal:
        return None, "She has nothing to raise this month."

    try:
        rows = g.solo.data['negotiations'] if g.get('solo') else (supabase.table('player_negotiations')
                .select('*').eq('user_id', user_id).eq('month', month)
                .order('round').execute().data or [])
    except Exception:
        return None, "Conversation history is unavailable. Please try again."

    if any(r.get('confirmed') and r.get('outcome') in ('accepted_full', 'accepted_counter', 'refused',
                                'delayed', 'auto_resolved') for r in rows):
        return None, "This month's conversation is already settled."

    committed = [r for r in rows if r.get('confirmed')]
    if len(committed) >= NEGOTIATION_MAX_ROUNDS:
        return None, "This month's conversation has reached its round limit."
    return {
        "archetype": arch, "month": month, "proposal": proposal,
        "round": len(committed) + 1, "history": rows,
        "satisfaction": float(player['spouse_satisfaction'] if player.get('spouse_satisfaction') is not None else SATISFACTION_START),
    }, None


def _family_loan_limits(user_id, month):
    key = f"loan:{month}"
    used = (g.solo.has_action(month, key) if g.get("solo")
            else hosted.action_done(user_id, month, key))
    return family_budget.loan_limits(get_active_loans(user_id), used)


@player_bp.route('/negotiate', methods=['POST'])
def negotiate_interpret():
    """STEP 1 — interpret only. No money moves here."""
    user_id = player_identity(request)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    # A-02: unified gate — active game + turn not locked/processing.
    player, game, gerr = require_playable(user_id)
    if gerr:
        return jsonify({"error": gerr[0]}), gerr[1]

    ctx, err = _negotiation_context(user_id, player, game)
    if err:
        return jsonify({"error": err}), 400

    body = request.get_json(silent=True)
    text = body.get("message") if isinstance(body, dict) else None
    if not isinstance(text, str) or not text.strip() or len(text) > 500:
        return jsonify(error="Enter a message of up to 500 characters.", needs_rephrase=True), 400
    # Open conversation runs on the device. Never forward game messages to a hosted model.
    try:
        extracted = ai_service.extract_intent(text, ctx['proposal'], offline=True)
        if extracted["intent"] == "ASK_QUESTION":
            topic = extracted["params"]["topic"]
            target = body.get("budget")
            if type(target) is not int or not 0 < target <= ctx["proposal"]["ask"]:
                target = ctx["proposal"]["ask"]
            limits = None
            if topic in ("loan", "compare"):
                limits = _family_loan_limits(user_id, ctx["month"])
            advice = family_budget.discuss(topic, text, player, ctx, target, limits)
            return jsonify(**extracted, discussion=advice, round=ctx["round"],
                           max_rounds=NEGOTIATION_MAX_ROUNDS, confirmation=advice["spouse_line"])
        arg_features = ai_service.extract_argument_features(text, ctx['proposal'], offline=True)
    except IntentError as e:
        # Rejected, never guessed. Hand it back for rephrasing.
        return jsonify({"error": str(e), "needs_rephrase": True}), 400

    try:
        interpretation = {
            "user_id": user_id, "month": ctx['month'], "round": ctx['round'],
            "raw_text": text, "intent": extracted['intent'],
            "params": extracted['params'], "confirmed": False,
            "rule_input": {"argument_features": arg_features},
            "outcome": "pending", "ai_source": extracted['ai_source'],
        }
        if g.get('solo'):
            pending_id = g.solo.save_message(interpretation)
        else:
            saved = supabase.table('player_negotiations').insert(interpretation).execute()
            pending_id = saved.data[0]['id']
    except Exception as e:
        print(f"DEBUG: negotiation audit insert failed: {e}")
        return jsonify({'error': 'Could not save the interpretation. Please send your message again.'}), 503

    confirmation = _confirmation_text(extracted, ctx["proposal"])
    extra = {}
    ask = ctx["proposal"]["ask"]
    intent = extracted["intent"]
    if intent in ("COUNTER_OFFER", "ACCEPT_PROPOSAL", "PROPOSE_ALTERNATIVE"):
        target = extracted["params"].get("amount", ask * 0.75 if intent == "PROPOSE_ALTERNATIVE" else ask)
        if target > float(player["cash"]):
            extra["discussion"] = family_budget.discuss(
                "shortfall", text, player, ctx, target, _family_loan_limits(user_id, ctx["month"]))
        elif target < ask and ctx["round"] == NEGOTIATION_MAX_ROUNDS:
            confirmation += (" If we can't agree, the full " + family_budget.rupees(ask) +
                             " will be spent." if float(player["cash"]) >= ask else
                             " If we can't agree, we'll postpone without spending.")
    return jsonify({
        **extra,
        "pending_id": pending_id,
        "intent": extracted['intent'],
        "params": extracted['params'],
        "ai_source": extracted['ai_source'],
        "argument_features": arg_features,
        "confirmation": confirmation,
        "round": ctx['round'],
        "max_rounds": NEGOTIATION_MAX_ROUNDS,
    })


def _confirmation_text(extracted, proposal):
    i, p = extracted['intent'], extracted['params']
    if i == 'COUNTER_OFFER':
        return f"Offer {family_budget.rupees(p['amount'])} for the family function?"
    if i == 'ACCEPT_PROPOSAL':
        return f"Spend the full {family_budget.rupees(proposal['ask'])} on the function now?"
    if i == 'REQUEST_DELAY':
        return "Postpone the function? No cash will be spent and happiness will drop."
    if i == 'PROPOSE_ALTERNATIVE':
        return f"Suggest '{p['alternative_id'].replace('_', ' ')}' instead?"
    if i == 'ASK_QUESTION':
        return f"Ask her about '{p['topic']}'? (costs nothing)"
    if i == 'REFUSE':
        return "Decline the function? No cash will be spent and happiness will drop."
    return "Proceed?"


@player_bp.route('/negotiate/commit', methods=['POST'])
def negotiate_commit():
    """STEP 2 — the player confirmed. NOW the rules engine decides."""
    user_id = player_identity(request)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    # A-02: unified gate — active game + turn not locked/processing.
    player, game, gerr = require_playable(user_id)
    if gerr:
        return jsonify({"error": gerr[0]}), gerr[1]

    ctx, err = _negotiation_context(user_id, player, game)
    if err:
        return jsonify({"error": err}), 400

    body = request.json or {}
    try:
        params = validate(body.get('intent'), body.get('params') or {})
    except IntentError as e:
        return jsonify({"error": str(e)}), 400
    intent = body['intent']

    # ── D-05: enforce the confirmation gate. commit may only execute an intent
    # that /negotiate first interpreted and showed the player. We require a
    # matching pending (unconfirmed) interpretation row for this exact
    # (month, round, intent); without it we refuse — money never moves on an
    # inference the player never saw (ADR-003), and the audit chain
    # (interpretation → confirmation → commit) stays complete. If the earlier
    # interpretation write was lost, the player simply re-sends via chat, which
    # re-creates the pending row: self-healing, never a money hole.
    try:
        pending = ([r for r in ctx['history'] if not r['confirmed'] and r['round'] == ctx['round']
                    and r['intent'] == intent and r['outcome'] == 'pending'] if g.get('solo') else
                   (supabase.table('player_negotiations')
                   .select('*')
                   .eq('user_id', user_id).eq('month', ctx['month'])
                   .eq('round', ctx['round']).eq('intent', intent)
                   .eq('confirmed', False).eq('outcome', 'pending')
                   .execute().data or []))
    except Exception:
        pending = []
    pending = [row for row in pending if row.get('params') == params]
    if 'pending_id' in body:
        pending = [row for row in pending if row['id'] == body['pending_id']]
    pending.sort(key=lambda row: row['id'], reverse=True)
    if not pending:
        return jsonify({
            "error": "Send your message to her first, then confirm what she understood.",
            "needs_rephrase": True,
        }), 400

    # Confirm the recorded interpretation even if the AI provider changes.
    arg_features = (pending[0].get('rule_input') or {}).get('argument_features') or {}

    prev_cat = None
    if ctx.get('history'):
        prev_confirmed = [r for r in ctx['history'] if r.get('confirmed')]
        if prev_confirmed:
            rule_in = prev_confirmed[-1].get('rule_input') or {}
            prev_cat = rule_in.get('primary_category')

    # ── DETERMINISTIC. No network. This is the only thing that decides money. ──
    result = negsvc.evaluate(
        intent=intent, params=params, proposal=ctx['proposal'],
        round_no=ctx['round'], satisfaction=ctx['satisfaction'],
        player_cash=float(player.get('cash', 0)),
        argument_features=arg_features, previous_category=prev_cat,
    )

    if intent == 'ASK_QUESTION' or result['outcome'] == 'invalid':
        return jsonify({**result, 'spouse_line': result['reason'],
                        'round': ctx['round'] - 1, 'max_rounds': NEGOTIATION_MAX_ROUNDS})

    new_sat = negsvc.clamp_satisfaction(ctx['satisfaction'] + result['satisfaction_delta'])

    # ── A-01 + D-04: apply satisfaction + any financial effects atomically under
    # the row lock, as ADDITIVE deltas, with the per-(month,round) claim inside the
    # same transaction. A double-click / two tabs / replay collide on the claim and
    # only one turn applies; a concurrent allocate/loan cannot lose the cash effect.
    deltas = {"spouse_satisfaction": result['satisfaction_delta']}
    require_cash = None
    if result['resolved']:
        for field, delta in (result['effects'] or {}).items():
            deltas[field] = deltas.get(field, 0) + delta
        cash_out = -float((result['effects'] or {}).get('cash', 0) or 0)
        if cash_out > 0:
            require_cash = cash_out

    try:
        updated = apply_player_txn(
            user_id, ctx['month'],
            action_key=f"negotiate:{ctx['month']}:{ctx['round']}",
            require_cash=require_cash, deltas=deltas, clamp_satisfaction=True,
            recompute_networth=True,
            sets={'negotiation': {
                'id': pending[0]['id'], 'round': ctx['round'], 'intent': intent,
                'params': params, 'outcome': result['outcome'],
                'rule_input': {'ask': ctx['proposal']['ask'], 'round': ctx['round'],
                               'argument_features': arg_features,
                               'primary_category': arg_features.get('primary_category'),
                               'satisfaction': ctx['satisfaction'],
                               'required_minimum': result['required_minimum']},
                'rule_output': {'outcome': result['outcome'],
                                'agreed_amount': result['agreed_amount'],
                                'effects': result['effects']},
            }},
        )
    except PlayerTxnError as e:
        if e.kind == 'DUPLICATE_ACTION':
            return jsonify({"error": "This negotiation turn has already been submitted."}), 409
        if e.kind == 'INSUFFICIENT_CASH':
            return jsonify({"error": "You do not have the cash to honour that. Counter lower."}), 400
        if e.kind == 'PLAYER_NOT_FOUND':
            return jsonify({"error": "No player state found."}), 404
        return jsonify({"error": "Negotiation could not be processed. No money moved."}), 400
    except Exception as e:
        print(f"DEBUG: negotiation commit failed: {e}")
        return jsonify({"error": f"Database processing failed: {str(e)}"}), 500

    new_sat = updated['spouse_satisfaction']

    try:
        dialogue = [] if g.get('solo') else (supabase.table('spouse_dialogue').select('*')
                    .eq('archetype_id', ctx['archetype']).execute().data or [])
    except Exception:
        dialogue = []

    spouse_name = ARCHETYPES.get(ctx['archetype'], {}).get('name', 'Your spouse')
    voice = ai_service.narrate(result['outcome'], result['reason'], ctx['proposal'],
                               spouse_name, new_sat, dialogue, offline=True)

    if result["outcome"] == "continue" and not dialogue and voice["ai_source"] == "template":
        offered = params.get("amount", ctx["proposal"]["ask"] * 0.75)
        figure = family_budget.rupees(offered)
        if ctx["round"] == 1:
            voice["line"] = (f"Let's talk through {figure}. " + family_budget.compromise(ctx) +
                             " What amount should we settle on?")
        else:
            voice["line"] = (f"I'm worried {figure} won't cover both families. "
                             "Can you come up a little, or should we postpone?")
    return jsonify({
        "outcome": result['outcome'],
        "resolved": result['resolved'],
        "agreed_amount": result['agreed_amount'],
        "reason": result['reason'],
        "spouse_line": voice['line'],
        "ai_source": voice['ai_source'],
        "satisfaction": new_sat,
        "satisfaction_delta": result['satisfaction_delta'],
        "round": ctx['round'],
        "max_rounds": NEGOTIATION_MAX_ROUNDS,
        "effects": result['effects'],
    })


# ──────────────────────────────────────────────
# LOCK TURN — Player confirms they're done
# ──────────────────────────────────────────────
@player_bp.route('/lock-turn', methods=['POST'])
def lock_turn():
    user_id = player_identity(request)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    player = get_player(user_id)
    if not player:
        return jsonify({"error": "Player state not found"}), 404

    # A-02: never lock a turn mid-processing (the batch would overwrite it anyway).
    game = get_game_state()
    if game and game.get('game_status') == 'processing':
        return jsonify({"error": "The month is being processed — try again in a moment."}), 409

    # Guard: from Month 2 onward the player must allocate their available cash
    # before the round can be locked. This is what makes the game a decision every
    # month instead of a single month-1 decision followed by 11 months of watching.
    month = int(player.get('month') or 1)
    if month >= 2 and float(player.get('cash', 0)) > 0.5 and not allocation_done(user_id, month):
        return jsonify({
            "error": f"You still have ₹{float(player['cash']):,.0f} unallocated. "
                     f"Distribute it before completing Month {month}."
        }), 400

    # Story decisions must be completed before allocating and leaving the month.
    if month == MARRIAGE_MONTH and not player.get('spouse_archetype'):
        return jsonify({"error": "Your family has arranged marriage introductions. Choose a spouse or stay single before continuing."}), 409
    if month == FESTIVAL_EVENT["month"] and player.get('spouse_archetype') not in (None, 'single'):
        rows = g.solo.data['negotiations'] if g.get('solo') else (supabase.table('player_negotiations').select('*')
                .eq('user_id', user_id).eq('month', month).execute().data or [])
        if not any(r.get('confirmed') and r.get('outcome') in
                   ('accepted_full', 'accepted_counter', 'refused', 'delayed', 'auto_resolved') for r in rows):
            return jsonify({"error": "Your spouse has planned a big family function. Discuss and confirm the budget before continuing."}), 409

    try:
        apply_player_txn(user_id, month, sets={'status': 'waiting'})
    except PlayerTxnError as e:
        return jsonify({'error': str(e)}), 409

    return jsonify({"message": "Turn confirmed. Waiting for next month to be processed."})


# ──────────────────────────────────────────────
# SELL ASSET
# 10% penalty, cash credited next month
# ──────────────────────────────────────────────
@player_bp.route('/sell', methods=['POST'])
def sell_asset():
    user_id = player_identity(request)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    # A-02: unified gate — active game + turn not locked/processing.
    player, game, gerr = require_playable(user_id)
    if gerr:
        return jsonify({"error": gerr[0]}), gerr[1]

    data = request.json or {}
    if not isinstance(data, dict):
        return jsonify({"error": "Sale details must be an object."}), 400
    asset_type = data.get('asset')
    try:
        amount_to_sell = _finite_amount(data, 'amount')
    except (ValueError, TypeError) as exc:
        return jsonify({"error": str(exc)}), 400

    if asset_type not in ('stocks', 'gold', 'emergency_fund'):
        return jsonify({"error": "Invalid asset type. Must be stocks, gold, or emergency_fund."}), 400

    if amount_to_sell <= 0:
        return jsonify({"error": "Amount must be positive."}), 400

    # Deferred sale proceeds cannot be credited in Month 13. Keep this route
    # guard for a clear response; sell_asset_atomic repeats the check under lock.
    if int(player.get('month', 0)) >= 12:
        return jsonify({"error": "Asset sales are unavailable in the final month."}), 400

    current_val = float(player.get(asset_type, 0))
    if amount_to_sell > current_val:
        return jsonify({"error": f"Insufficient {asset_type} balance. You have ₹{current_val:,.0f}"}), 400

    # Bike lock-in check
    if asset_type == 'emergency_fund' and player.get('bike_lock_in_months', 0) > 0:
        # Allow but warn
        pass

    # QA-003 fix: the balance check above is a friendly pre-check only — the
    # actual decrement + credit-row insert is done atomically in the DB via
    # sell_asset_atomic (locks the player row, re-checks the balance under
    # that lock). This closes a race where two concurrent identical sell
    # requests could both pass the stale Python-side check above and both
    # insert a player_sales row, crediting cash twice for one sale.
    try:
        if g.get('solo'):
            data = g.solo.sell(asset_type, amount_to_sell, SELL_PENALTY_RATE)
        else:
            data = supabase.rpc('sell_asset_atomic', {
                "p_user_id": user_id,
                "p_asset_type": asset_type,
                "p_amount": amount_to_sell,
                "p_month": player['month'],
                "p_penalty_rate": SELL_PENALTY_RATE
            }).execute().data or {}
    except Exception as e:
        return jsonify({"error": f"Sale failed: {e}"}), 400

    penalty = float(data.get('penalty', amount_to_sell * SELL_PENALTY_RATE))
    receive_val = float(data.get('cash_to_receive', amount_to_sell - penalty))

    return jsonify({
        "message": f"Sold ₹{amount_to_sell:,.0f} of {asset_type}. After {SELL_PENALTY_RATE*100:.0f}% penalty, ₹{receive_val:,.0f} will be credited next month.",
        "penalty": penalty,
        "credited_next_month": receive_val
    })


# ──────────────────────────────────────────────
# SELL A SIMULATED INVESTMENT PRODUCT
# ──────────────────────────────────────────────
@player_bp.route('/investment-sale-quote', methods=['POST'])
def investment_sale_quote():
    user_id = player_identity(request)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401
    player, game, err = require_playable(user_id)
    if err:
        return jsonify({"error": err[0]}), err[1]
    data = request.json or {}
    if not isinstance(data, dict):
        return jsonify({"error": "Sale details must be an object."}), 400
    product_key = str(data.get('product', ''))
    try:
        amount = _finite_amount(data, 'amount')
        result = sell_investment(player.get('investment_portfolio') or {}, product_key,
                                 amount, int(player.get('month', 1)))
    except (ValueError, TypeError) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({
        "product": product_key,
        "product_name": INVESTMENT_PRODUCTS[product_key]['name'],
        "gross_sold": result['gross_sold'],
        "penalty": result['penalty'],
        "cash_proceeds": result['cash_proceeds'],
        "remaining_value": portfolio_value(result['portfolio']),
    })


@player_bp.route('/sell-investment', methods=['POST'])
def sell_investment_asset():
    user_id = player_identity(request)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401
    player, game, err = require_playable(user_id)
    if err:
        return jsonify({"error": err[0]}), err[1]
    data = request.json or {}
    if not isinstance(data, dict):
        return jsonify({"error": "Sale details must be an object."}), 400
    product_key = str(data.get('product', ''))
    try:
        amount = _finite_amount(data, 'amount')
        request_id = str(data.get('request_id', '')).strip()
        if not request_id or len(request_id) > 64 or not request_id.replace('-', '').replace('_', '').isalnum():
            raise ValueError("A valid sale request ID is required.")
        result = sell_investment(
            player.get('investment_portfolio') or {}, product_key,
            amount, int(player.get('month', 1))
        )
    except (ValueError, TypeError) as exc:
        return jsonify({"error": str(exc)}), 400

    # Compare-and-swap protects against two concurrent requests overwriting each
    # other's portfolio changes. The DB helper checks the expected JSON snapshot
    # inside the same row-locked transaction.
    try:
        updated = apply_player_txn(
            user_id, int(player['month']),
            action_key=f"sell_investment:{request_id}",
            deltas={"cash": result['cash_proceeds']},
            sets={"investment_portfolio": result['portfolio']},
            recompute_networth=True,
            expected_investment_portfolio=player.get('investment_portfolio') or {},
        )
    except PlayerTxnError as exc:
        if exc.kind == 'DUPLICATE_ACTION':
            return jsonify({"error": "This sale request was already processed."}), 409
        if exc.kind == 'INSUFFICIENT_CASH':
            return jsonify({"error": "Portfolio changed. Refresh and try again."}), 409
        return jsonify({"error": "Investment sale could not be processed."}), 400
    except Exception as exc:
        if 'PORTFOLIO_CHANGED' in str(exc).upper():
            return jsonify({"error": "Portfolio changed. Refresh and try again."}), 409
        return jsonify({"error": f"Investment sale failed: {exc}"}), 500

    return jsonify({
        "message": f"Sold {INVESTMENT_PRODUCTS[product_key]['name']} for ₹{result['cash_proceeds']:,.0f} net.",
        "gross_sold": result['gross_sold'], "penalty": result['penalty'],
        "cash_proceeds": result['cash_proceeds'], "state": updated
    })


# ──────────────────────────────────────────────
# Retired actions cannot affect competitive standings.
@player_bp.route('/buy-choice', methods=['POST'])
@player_bp.route('/handle-relative', methods=['POST'])
def retired_action():
    return jsonify(error='This action is closed for this competition.'), 410

# ──────────────────────────────
# LEADERBOARD
# ──────────────────────────────
@player_bp.route('/leaderboard', methods=['GET'])
def get_leaderboard():
    if request.args.get('live') == '1':
        live = screens()
        return jsonify(game=live.game(), standings=live.standings())
    from services.game_service import get_leaderboard
    data = get_leaderboard()
    return jsonify(data)


# ──────────────────────────────
# EVENT HISTORY — Get all logs for the player
# ──────────────────────────────
@player_bp.route('/event-history', methods=['GET'])
def event_history():
    user_id = player_identity(request)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    logs = get_all_event_logs(user_id)
    return jsonify({"logs": logs})


# ──────────────────────────────────────────────
# COURTSHIP & MARRIAGE ENDPOINTS (ADR-002)
# ──────────────────────────────────────────────

@player_bp.route('/courtship/reveal', methods=['POST'])
def courtship_reveal():
    user_id = player_identity(request)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    # A-02: unified gate — active game + turn not locked/processing.
    player, game, gerr = require_playable(user_id)
    if gerr:
        return jsonify({"error": gerr[0]}), gerr[1]

    if player['month'] != MARRIAGE_MONTH or not game.get('marriage_round_active'):
        return jsonify({"error": f"Courtship is only available when the marriage round is active in Month {MARRIAGE_MONTH}."}), 400

    data = request.json or {}
    archetype_id = data.get('archetype_id')
    trait_key = data.get('trait_key')  # 'income', 'expense_mod', 'assets'

    if archetype_id not in ARCHETYPES:
        return jsonify({"error": "Invalid spouse archetype."}), 400
    if trait_key not in ('income', 'expense_mod', 'assets'):
        return jsonify({"error": "Invalid trait key. Must be income, expense_mod, or assets."}), 400

    # Check if already revealed
    existing = supabase.table('player_spouse_reveals').select('*').eq('user_id', user_id).eq('archetype_id', archetype_id).eq('trait_key', trait_key).execute()
    if existing.data:
        return jsonify({
            "message": "Already revealed.",
            "revealed_value": _get_revealed_value(archetype_id, trait_key)
        })

    try:
        updated = apply_player_txn(user_id, player['month'], recompute_networth=True,
                                  sets={'reveal': {'archetype_id': archetype_id,
                                                   'trait_key': trait_key}})
        cost = float(updated['reveal_cost'])
    except PlayerTxnError as e:
        return jsonify({'error': str(e)}), 409
    except Exception:
        return jsonify({'error': 'Date could not be saved. No money moved.'}), 500

    return jsonify({
        "message": "All profile details are free to view.",
        "cost": cost,
        "revealed_value": _get_revealed_value(archetype_id, trait_key)
    })


def _get_revealed_value(archetype_id, trait_key):
    arc = ARCHETYPES[archetype_id]
    if trait_key == 'income':
        return f"+₹{arc['income']:,}/mo"
    elif trait_key == 'expense_mod':
        net_expense = SPOUSE_BASE_EXPENSE + arc['expense_mod']
        return f"₹{net_expense:+,}/mo (Base: ₹{SPOUSE_BASE_EXPENSE:,}, mod: {arc['expense_mod']:+,})"
    elif trait_key == 'assets':
        parts = []
        if arc['stocks'] > 0:
            parts.append(f"Stocks: ₹{arc['stocks']:,}")
        if arc['gold'] > 0:
            parts.append(f"Gold: ₹{arc['gold']:,}")
        if arc['ef'] > 0:
            parts.append(f"Emergency Fund: ₹{arc['ef']:,}")
        if arc['loan'] > 0:
            parts.append(f"Debt: ₹{arc['loan']:,}")
        return " | ".join(parts) if parts else "Brings no assets/liabilities."


@player_bp.route('/courtship/marry', methods=['POST'])
def courtship_marry():
    user_id = player_identity(request)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    # A-02: unified gate — active game + turn not locked/processing.
    player, game, gerr = require_playable(user_id)
    if gerr:
        return jsonify({"error": gerr[0]}), gerr[1]

    if player['month'] != MARRIAGE_MONTH or not game.get('marriage_round_active'):
        return jsonify({"error": f"Marriage round is only available when active in Month {MARRIAGE_MONTH}."}), 400

    if player.get('spouse_archetype'):
        return jsonify({"error": "You have already made a marriage decision."}), 400

    data = request.json or {}
    choice = data.get('choice')

    if choice != 'single' and choice not in ARCHETYPES:
        return jsonify({"error": "Invalid selection."}), 400

    cash = float(player.get('cash', 0))
    stocks = float(player.get('stocks', 0))
    gold = float(player.get('gold', 0))
    ef = float(player.get('emergency_fund', 0))
    loans = float(player.get('loans', 0))
    discipline_avg = float(player.get('discipline_score', 100))

    if choice == 'single':
        # A-01: the one-time 'marry' claim + the state set are one atomic txn.
        try:
            apply_player_txn(user_id, MARRIAGE_MONTH, action_key='marry',
                             sets={"spouse_archetype": "single"})
        except PlayerTxnError as e:
            if e.kind == 'DUPLICATE_ACTION':
                return jsonify({"error": "You have already made a marriage decision."}), 400
            if e.kind == 'PLAYER_NOT_FOUND':
                return jsonify({"error": "Player state not found"}), 404
            return jsonify({"error": "Could not process. No changes made."}), 400
        try:
            save_log({
                "user_id": user_id, "month": MARRIAGE_MONTH,
                "starting_cash": cash, "ending_cash": cash,
                "net_worth": player.get('net_worth', 0),
                "summary": "💍 You chose to stay single and focus on your individual goals."
            })
        except Exception as e:
            print(f"DEBUG: single month_log insert failed: {e}")
        return jsonify({"message": "You chose to stay single.", "spouse_archetype": "single"})

    # Friendly pre-check; the authoritative wedding-cost check is under the lock.
    if cash < WEDDING_COST:
        return jsonify({"error": f"Insufficient cash for wedding. Need ₹{WEDDING_COST:,} but have ₹{cash:,.0f}."}), 400

    # ── Formulas (UNCHANGED) computed in Python; the RPC only applies them atomically ──
    arc = ARCHETYPES[choice]
    spouse_income = arc['income']
    spouse_expense = SPOUSE_BASE_EXPENSE + arc['expense_mod']

    proj_cash = cash - WEDDING_COST
    proj_stocks = stocks + arc['stocks']
    proj_gold = gold + arc['gold']
    proj_ef = ef + arc['ef']
    proj_loans = loans + arc['loan']
    existing_investment_assets = portfolio_value(player.get('investment_portfolio') or {})
    net_worth = proj_cash + proj_stocks + proj_gold + proj_ef + existing_investment_assets - proj_loans

    risk_level = calculate_risk_score({
        'cash': proj_cash, 'stocks': proj_stocks, 'gold': proj_gold,
        'emergency_fund': proj_ef,
        'investment_portfolio': player.get('investment_portfolio') or {},
        'loans': proj_loans
    })

    # ── D-07: score against the real household living expense (inflation-adjusted
    # lifestyle cost, with the bike discount), matching monthly_processor's basis. ──
    lifestyle = player.get('lifestyle_type', 'city')
    living = LIFESTYLE_COSTS.get(lifestyle, LIFESTYLE_COSTS['city'])
    adjusted_living = calculate_inflation_adjustment(living['total'], MARRIAGE_MONTH)
    if player.get('bike_status'):
        adjusted_living -= living['transport'] * 0.5

    # ── D-03: fold the spouse's one-time resource injection into scoring. ──
    spouse_assets = arc['stocks'] + arc['gold'] + arc['ef'] - arc['loan']

    score_result = calculate_financial_health_score(
        net_worth=net_worth, month=MARRIAGE_MONTH,
        emergency_fund=proj_ef, monthly_expense=adjusted_living,
        loans=proj_loans, total_assets=proj_cash + proj_stocks + proj_gold + proj_ef + existing_investment_assets,
        risk_score=risk_level, discipline_avg=discipline_avg,
        spouse_income=spouse_income,
        spouse_assets=spouse_assets, wedding_cost=WEDDING_COST
    )

    loan_inserts = []
    if arc['loan'] > 0:
        loan_inserts.append({
            "principal": arc['loan'], "current_amount": arc['loan'],
            "interest_rate": LOAN_INTEREST_RATE, "month_taken": MARRIAGE_MONTH, "status": "active",
        })

    # Recurring spouse cash flow begins at the next month roll.
    # A-01: wedding cost, spouse asset/liability injection, the
    # 'marry' claim and the spouse-loan insert all commit in ONE row-locked txn.
    try:
        updates = apply_player_txn(
            user_id, MARRIAGE_MONTH, action_key='marry', require_cash=float(WEDDING_COST),
            deltas={
                "cash": -float(WEDDING_COST),
                "stocks": round(arc['stocks'], 2),
                "gold": round(arc['gold'], 2),
                "emergency_fund": round(arc['ef'], 2),
                "loans": round(arc['loan'], 2),
            },
            sets={"spouse_archetype": choice, "risk_level": risk_level,
                  "financial_health_score": score_result['score']},
            recompute_networth=True, loan_inserts=loan_inserts,
        )
    except PlayerTxnError as e:
        if e.kind == 'DUPLICATE_ACTION':
            return jsonify({"error": "You have already made a marriage decision."}), 400
        if e.kind == 'INSUFFICIENT_CASH':
            return jsonify({"error": f"Insufficient cash for wedding. Need ₹{WEDDING_COST:,}."}), 400
        if e.kind == 'PLAYER_NOT_FOUND':
            return jsonify({"error": "Player state not found"}), 404
        return jsonify({"error": "Marriage could not be processed. No money moved."}), 400

    summary = (
        f"💍 Married {arc['name']}! Paid ₹{WEDDING_COST:,} wedding cost. "
        f"Spouse added assets (Stocks +₹{arc['stocks']:,}, Gold +₹{arc['gold']:,}, EF +₹{arc['ef']:,}). "
        f"Monthly spouse income {spouse_income:,} and expenses {spouse_expense:,} start in Month {MARRIAGE_MONTH + 1}."
    )
    try:
        save_log({
            "user_id": user_id, "month": MARRIAGE_MONTH,
            "starting_cash": player['cash'], "ending_cash": round(proj_cash, 2),
            "net_worth": round(net_worth, 2), "summary": summary
        })
    except Exception as e:
        print(f"DEBUG: marriage month_log insert failed: {e}")

    return jsonify({
        "message": f"Successfully married {arc['name']}!",
        "spouse_archetype": choice,
        "state": updates
    })


# Guest endpoints have no hosted identity. Keep an explicit allowlist so a new
# hosted action can never be reached as a guest by accident.
_SOLO_GET = {'dashboard': get_dashboard, 'game-status': get_status}
_SOLO_POST = {
    'allocate': allocate_month1, 'allocate-month': allocate_month, 'lock-turn': lock_turn,
    'sell': sell_asset, 'loan': take_loan, 'loan/quote': loan_quote, 'insurance': set_insurance,
    'investment-sale-quote': investment_sale_quote, 'sell-investment': sell_investment_asset,
    'courtship/marry': courtship_marry, 'negotiate': negotiate_interpret,
    'negotiate/commit': negotiate_commit,
}


@player_bp.get('/solo/access')
def solo_access():
    response = jsonify(mode=solo_service.access(supabase))
    response.cache_control.no_store = True
    return response


@player_bp.route('/solo/<path:action>', methods=['GET','POST'])
def solo_action(action):
    handler = (_SOLO_POST if request.method == 'POST' else _SOLO_GET).get(action)
    if not handler:
        return jsonify(error='Unknown solo action.'), 404
    return solo_service.run(supabase, action, handler)
