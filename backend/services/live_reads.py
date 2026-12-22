"""Short-lived, process-local reads for public screens only.

Each slot allows one reader to refresh it. Never use this for authorization,
player data, or the checks that permit a write.
"""
from threading import Lock
from time import monotonic
from uuid import uuid4

from flask import current_app, request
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
        if request.method in ('POST', 'DELETE', 'PATCH', 'PUT'):
            live.board.clear()
            if request.blueprint == 'admin':
                live.status.clear()
                # Same-month corrections and resets must wake player screens too.
                live.revision = uuid4().hex
        return response
