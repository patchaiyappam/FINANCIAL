"""Short-lived, process-local reads for public screens only.

Each slot allows one reader to refresh it. Never use this for authorization,
player balances, or the checks that permit a write.
"""
from threading import Lock
from time import monotonic
from uuid import uuid4

from flask import current_app, request, g
from services import game_service


class SharedRead:
    def __init__(self):
        self.lock = Lock()
        self.expires = 0
        self.value = None

    def read(self, load):
        with self.lock:
            if monotonic() >= self.expires:
                self.value = load()
                self.expires = monotonic() + 1
            return self.value

    def clear(self):
        with self.lock:
            self.expires = 0


class Screens:
    def __init__(self):
        self.status = SharedRead()
        self.board = SharedRead()
        self.revision = uuid4().hex
        self.player_changes = {}
        self.changes_lock = Lock()

    def version(self, uid=None):
        with self.changes_lock:
            return self.revision + self.player_changes.get(uid, '')

    def changed(self, uid=None):
        with self.changes_lock:
            if uid is None:
                self.revision = uuid4().hex
                self.player_changes.clear()
            else:
                self.player_changes[uid] = uuid4().hex

    def game(self):
        return self.status.read(game_service.get_game_state)

    def standings(self):
        return self.board.read(game_service.get_leaderboard)


def screens():
    return current_app.extensions['live_screens']


def init_screens(app):
    live = app.extensions['live_screens'] = Screens()

    @app.after_request
    def refresh_after_write(response):
        if request.method not in ('POST', 'DELETE', 'PATCH', 'PUT'):
            return response
        if request.endpoint in ('player.loan_quote', 'player.investment_sale_quote',
                                'player.solo_action', 'admin.change_solo_access'):
            return response
        if 200 <= response.status_code < 300 or response.status_code >= 500:
            live.board.clear()
            if request.blueprint == 'admin':
                live.status.clear()
                # Same-month corrections and resets must wake player screens too.
                live.changed()
            elif g.get('player_id'):
                live.changed(g.player_id)
        return response
