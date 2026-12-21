"""Verify authentication failures cannot run an action or trigger a false logout."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import httpx
from flask import Flask, g

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class AuthAvailabilityTests(unittest.TestCase):
    def setUp(self):
        db = Mock()
        with patch.dict(sys.modules, {'supabase_client': SimpleNamespace(supabase=db)}):
            from services import auth_service
        override = patch.object(auth_service, 'supabase', db)
        override.start()
        self.addCleanup(override.stop)
        self.lookup = db.auth.get_user
        self.lookup.return_value.user.id = 'host'
        self.check = db.table.return_value.select.return_value.eq.return_value.limit.return_value.execute
        self.check.return_value.data = [{'user_id': 'host'}]
        self.action = Mock()
        app = Flask(__name__)

        @app.post('/action')
        @auth_service.admin_required
        def action():
            self.action(g.admin_id)
            return 'done'

        self.client = app.test_client()

    def post(self, token='token'):
        return self.client.post('/action', headers={'Authorization': 'Bearer ' + token})

    def test_read_retry_runs_action_once(self):
        self.lookup.side_effect = [httpx.ReadError('retry'), self.lookup.return_value]
        self.assertEqual(self.post().status_code, 200)
        self.assertEqual(self.lookup.call_count, 2)
        self.action.assert_called_once_with('host')

    def test_outage_is_not_logout(self):
        self.lookup.side_effect = httpx.ReadError('unavailable')
        self.assertEqual(self.post().status_code, 503)
        self.assertEqual(self.lookup.call_count, 2)
        self.action.assert_not_called()

    def test_role_lookup_failure_blocks_action(self):
        self.check.side_effect = httpx.ConnectError('unavailable')
        self.assertEqual(self.post().status_code, 503)
        self.action.assert_not_called()

    def test_bad_credentials(self):
        self.assertEqual(self.post('').status_code, 401)
        self.lookup.assert_not_called()
        error = Exception('expired')
        error.status = 403
        self.lookup.side_effect = error
        self.assertEqual(self.post().status_code, 401)
        self.lookup.assert_called_once()
        self.action.assert_not_called()
