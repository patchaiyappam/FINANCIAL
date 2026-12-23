"""A private, versioned 12-month run. Only the server constructs financial state."""
from hashlib import sha256
from uuid import uuid4
import re

from flask import g, request, jsonify, make_response
from engine.monthly_processor import process_month_for_player
from engine.scoring import score_player_snapshot
from models.constants import TOTAL_MONTHS, SATISFACTION_START, MARRIAGE_MONTH, FESTIVAL_EVENT
from services.game_service import PlayerTxnError

MESSAGES = {
    'paused': 'Solo play is paused. Your saved progress is safe.',
    'finish': 'Only existing solo games can continue right now.',
    'stale': 'Your game changed in another tab. Refresh before continuing.',
}


class SoloGame:
    def __init__(self, row, mode):
        self.mode = mode
        self.version = row['revision'] if row else 0
        self.data = row['snapshot'] if row else {
            'id': str(uuid4()), 'finished': False, 'player_state': None,
            'player_loans': [], 'player_relative_score': [], 'player_month_log': [],
            'player_spouse_reveals': [], 'player_month_actions': [],
            'player_month_allocations': [], 'negotiations': [], 'sales': [],
        }

    @property
    def player(self):
        return self.data['player_state']

    @property
    def game(self):
        month = self.player['month'] if self.player else 1
        status = 'ended' if self.data['finished'] else ('paused' if self.mode == 'paused' else 'active')
        return dict(current_month=month, game_status=status, solo_mode=self.mode,
                    marriage_round_active=month == MARRIAGE_MONTH,
                    negotiation_enabled=month == FESTIVAL_EVENT['month'],
                    auto_market=True, auto_events=True)

    @property
    def loans(self):
        return [loan for loan in self.data['player_loans'] if loan['status'] == 'active']

    def log(self, row):
        self.data['player_month_log'].append(row)

    def initialize(self, state):
        self.data['player_state'] = dict(state, spouse_archetype=None,
            spouse_satisfaction=SATISFACTION_START, household_expense_modifier=0,
            insurance_plan='none')
        self.log(dict(month=1, summary='Initial allocation completed.', starting_cash=100000,
                      ending_cash=state['cash'], net_worth=state['net_worth']))
        self.advance()

    def advance(self):
        month = self.player['month']
        if month == TOTAL_MONTHS:
            self.player.update(score_player_snapshot(self.player))
            self.player['status'] = 'finished'
            self.data['finished'] = True
            return
        result = process_month_for_player(self.player, month+1, admin_events=[],
            active_loans=self.loans, pending_sales=self.data['sales'],
            auto_events=True, auto_market=True)
        self.data['sales'] = []
        self.data['player_state'] = result['updated_state']
        self.update_loans(result['loan_updates'], result['new_loans'])
        self.log(dict(month=month+1, summary=' | '.join(result['event_log']),
                      starting_cash=result['starting_cash'], ending_cash=result['ending_cash'],
                      net_worth=result['net_worth']))

    def update_loans(self, updates, inserts):
        loans = self.data['player_loans']
        for change in updates or []:
            loans[change['id']-1].update(change)
        for row in inserts or []:
            loans.append(dict(row, id=len(loans)+1, user_id=self.data['id']))

    def has_action(self, month, key):
        return dict(month=month, action_key=key) in self.data['player_month_actions']

    def apply(self, uid, month, *, action_key=None, require_cash=None, deltas=None,
              sets=None, clamp_satisfaction=False, recompute_networth=False,
              loan_updates=None, loan_inserts=None, expected_investment_portfolio=None):
        p = self.player
        if uid != self.data['id'] or month != p['month'] or p['status'] != 'active':
            raise PlayerTxnError('TURN_NOT_PLAYABLE')
        if action_key and self.has_action(month, action_key):
            raise PlayerTxnError('DUPLICATE_ACTION')
        if require_cash is not None and p['cash'] < require_cash:
            raise PlayerTxnError('INSUFFICIENT_CASH')
        if expected_investment_portfolio is not None and p['investment_portfolio'] != expected_investment_portfolio:
            raise PlayerTxnError('PORTFOLIO_CHANGED')
        if action_key:
            self.data['player_month_actions'].append(dict(month=month, action_key=action_key))
        for field, amount in (deltas or {}).items():
            p[field] = round(p.get(field, 0) + amount, 2)
        if clamp_satisfaction:
            p['spouse_satisfaction'] = max(0, min(100, p['spouse_satisfaction']))
        for key, value in (sets or {}).items():
            if key == 'negotiation':
                row = next(r for r in self.data['negotiations'] if r['id'] == value['id'])
                row.update(value, confirmed=True)
            elif key == 'reveal':
                self.data['player_spouse_reveals'].append(value)
            elif key == 'status' and value == 'waiting':
                self.advance()
            else:
                p[key] = value
        self.update_loans(loan_updates, loan_inserts)
        if recompute_networth:
            p.update(score_player_snapshot(p))
        return dict(self.player, reveal_cost=0)

    def sell(self, asset, amount, rate):
        self.player[asset] = round(self.player[asset] - amount, 2)
        credit = round(amount * (1-rate), 2)
        self.data['sales'].append(dict(asset_type=asset, cash_to_receive=credit))
        return dict(penalty=round(amount-credit, 2), cash_to_receive=credit)

    def save_message(self, row):
        # Keep confirmed rounds and only the most recent unconfirmed proposal.
        history = self.data['negotiations']
        pending = dict(row, id=(history[-1]['id']+1 if history else 1))
        self.data['negotiations'] = [r for r in history if r['confirmed']] + [pending]
        return pending['id']


def access(db):
    return db.table('solo_control').select('mode').eq('id', 1).execute().data[0]['mode']


def run(db, action, handler):
    """Execute an allowlisted player route against a private snapshot, then save once."""
    header = request.headers.get('Authorization', '')
    if not re.fullmatch(r'Solo [0-9a-f]{64}', header):
        return jsonify(error='Start a solo game from the home page.'), 401
    digest = sha256(header[5:].encode()).hexdigest()
    creating = action == 'allocate'
    mode = access(db)
    if creating and mode != 'open':
        return jsonify(error=MESSAGES[mode], mode=mode), 403
    write = request.method == 'POST' and action not in ('investment-sale-quote', 'loan/quote')
    if request.method == 'POST':
        if mode == 'paused':
            return jsonify(error=MESSAGES[mode], mode=mode), 403
        request.max_content_length = 8192
        body = request.get_json(silent=True)
        if body is not None and not isinstance(body, dict):
            return jsonify(error='Expected a decision.'), 400
        if action == 'negotiate' and (not isinstance((body or {}).get('message'), str)
                                      or len(body['message']) > 500):
            return jsonify(error='Enter up to 500 characters.'), 400

    fields = 'revision,snapshot'
    rows = db.table('solo_games').select(fields).eq('session_hash', digest).execute().data
    if not rows and action == 'game-status':
        return jsonify(game=None, revision=0)
    if not rows and not creating:
        return jsonify(error='No saved game in this browser.'), 404
    if rows and creating:
        return jsonify(error=MESSAGES['stale']), 409
    solo = g.solo = SoloGame(rows[0] if rows else None, mode)
    if action == 'game-status':
        return jsonify(game=solo.game, revision=solo.version)
    if write and not creating:
        if solo.data['finished'] or request.headers.get('X-Solo-Revision') != str(solo.version):
            return jsonify(error=MESSAGES['stale']), 409
    response = make_response(handler())
    if not write or response.status_code >= 300:
        return response
    if action == 'negotiate' and response.get_json().get('intent') == 'ASK_QUESTION':
        return jsonify(**response.get_json(), revision=solo.version)
    saved = db.rpc('save_solo_game', dict(p_hash=digest, p_revision=solo.version,
                                          p_snapshot=solo.data)).execute().data
    if saved != 'saved':
        return jsonify(error=MESSAGES[saved]), 409 if saved == 'stale' else 403
    data = response.get_json()
    if creating or action == 'lock-turn':
        data['message'] = ('Your final results are ready.' if solo.data['finished']
                           else f"Welcome to Month {solo.player['month']}.")
    return jsonify(**data, revision=solo.version+1)
