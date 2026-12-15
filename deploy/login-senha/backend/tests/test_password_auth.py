"""E-mail + password sign-in: only authorized e-mails, temporary password set by
the primary owner, forced change on first sign-in, brute-force lock, hashes only."""
import json
import stat
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from config import settings
from routes import password_auth
from services import password_store as store

OWNER, ANA, STRANGER = 'dono@hfnew.test', 'ana@hfnew.test', 'estranho@hfnew.test'


class PasswordAuthTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.saved = {name: getattr(settings, name, None)
                      for name in ('STORAGE_DIR', 'IDENTITY_DATABASE_PATH', 'AUTHORIZED_USERS', 'GUEST_USERS', 'OWNER_USERS')}
        # Everything the test writes (passwords, identity/session rows) stays in a temp dir.
        settings.STORAGE_DIR = str(Path(self.temp.name) / 'storage')
        settings.IDENTITY_DATABASE_PATH = str(Path(self.temp.name) / 'identity.sqlite3')
        settings.AUTHORIZED_USERS = [OWNER, ANA]
        settings.GUEST_USERS = []
        settings.OWNER_USERS = []
        identity = Path(settings.STORAGE_DIR) / 'identity'
        identity.mkdir(parents=True)
        (identity / 'member_storage.json').write_text(json.dumps({'primary_email': OWNER, 'enabled': True}))
        app = FastAPI()
        app.include_router(password_auth.router)
        self.client = TestClient(app)

    def tearDown(self):
        for name, value in self.saved.items():
            setattr(settings, name, value)
        self.temp.cleanup()

    def token(self, email, password):
        response = self.client.post('/api/auth/password/login', json={'email': email, 'password': password})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def bootstrap_owner(self):
        store.set_temporary_password(OWNER, 'Dono-temporario-1', OWNER)
        owner = self.token(OWNER, 'Dono-temporario-1')
        return {'Authorization': 'Bearer ' + owner['auth_token']}

    def test_full_flow_with_forced_change(self):
        owner = self.bootstrap_owner()
        response = self.client.post('/api/auth/password/team', headers=owner, json={'email': ANA, 'temporary_password': 'Provisoria-123'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()['must_change'])
        first = self.token(ANA, 'Provisoria-123')
        self.assertTrue(first['must_change'])
        ana = {'Authorization': 'Bearer ' + first['auth_token']}
        self.assertTrue(self.client.get('/api/auth/password/me', headers=ana).json()['must_change'])
        wrong = self.client.post('/api/auth/password/change', headers=ana, json={'current_password': 'errada-000', 'new_password': 'MinhaSenha-456'})
        self.assertEqual(wrong.status_code, 400)
        ok = self.client.post('/api/auth/password/change', headers=ana, json={'current_password': 'Provisoria-123', 'new_password': 'MinhaSenha-456'})
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertFalse(self.token(ANA, 'MinhaSenha-456')['must_change'])
        self.assertEqual(self.client.post('/api/auth/password/login', json={'email': ANA, 'password': 'Provisoria-123'}).status_code, 401)

    def test_errors_do_not_reveal_which_emails_exist(self):
        self.bootstrap_owner()
        wrong_password = self.client.post('/api/auth/password/login', json={'email': OWNER, 'password': 'nao-e-essa'})
        unknown = self.client.post('/api/auth/password/login', json={'email': STRANGER, 'password': 'nao-e-essa'})
        self.assertEqual((wrong_password.status_code, unknown.status_code), (401, 401))
        self.assertEqual(wrong_password.json()['detail'], unknown.json()['detail'])

    def test_only_primary_owner_sets_team_passwords_and_only_for_authorized_emails(self):
        owner = self.bootstrap_owner()
        store.set_temporary_password(ANA, 'Provisoria-123', OWNER)
        ana = {'Authorization': 'Bearer ' + self.token(ANA, 'Provisoria-123')['auth_token']}
        self.assertEqual(self.client.get('/api/auth/password/team', headers=ana).status_code, 403)
        self.assertEqual(self.client.post('/api/auth/password/team', headers=ana, json={'email': OWNER, 'temporary_password': 'Invasao-1234'}).status_code, 403)
        self.assertEqual(self.client.post('/api/auth/password/team', headers=owner, json={'email': STRANGER, 'temporary_password': 'Qualquer-123'}).status_code, 400)
        self.assertEqual(self.client.get('/api/auth/password/team').status_code, 401)
        members = self.client.get('/api/auth/password/team', headers=owner).json()['members']
        self.assertEqual([m['email'] for m in members], [OWNER, ANA])

    def test_brute_force_lock(self):
        self.bootstrap_owner()
        for _ in range(store.MAX_FAILURES):
            self.assertEqual(self.client.post('/api/auth/password/login', json={'email': OWNER, 'password': 'chute-errado'}).status_code, 401)
        locked = self.client.post('/api/auth/password/login', json={'email': OWNER, 'password': 'Dono-temporario-1'})
        self.assertEqual(locked.status_code, 429)

    def test_weak_passwords_are_refused(self):
        owner = self.bootstrap_owner()
        for weak in ('curta', 'aaaaaaaaaa', ' espaco-no-inicio', ANA):
            response = self.client.post('/api/auth/password/team', headers=owner, json={'email': ANA, 'temporary_password': weak})
            self.assertEqual(response.status_code, 400, weak)

    def test_only_hashes_are_stored(self):
        self.bootstrap_owner()
        raw = store.store_path().read_text()
        self.assertNotIn('Dono-temporario-1', raw)
        self.assertIn('scrypt$', raw)
        self.assertEqual(stat.S_IMODE(store.store_path().stat().st_mode), 0o600)


if __name__ == '__main__':
    unittest.main()
