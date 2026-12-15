"""The HUB login asks Google only for identity (no 'unverified app' screen);
connecting a YouTube channel still asks for the YouTube scopes."""
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from config import settings
from utils import oauth


class LoginScopesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.original_file = oauth.OAUTH_STATES_FILE
        oauth.OAUTH_STATES_FILE = Path(self.temp.name) / 'oauth_states.json'

    def tearDown(self):
        oauth.OAUTH_STATES_FILE = self.original_file
        self.temp.cleanup()

    def query(self, flow_type):
        url, _ = oauth.get_authorization_url(flow_type=flow_type, dashboard_context={'email': 'ana@hfnew.test'})
        return {key: value[0] for key, value in parse_qs(urlsplit(url).query).items()}

    def test_dashboard_login_requests_only_identity(self):
        query = self.query('dashboard')
        self.assertEqual(query['scope'].split(), ['openid', 'email', 'profile'])
        self.assertNotIn('youtube', query['scope'])
        self.assertEqual(query['prompt'], 'select_account')
        self.assertEqual(query['access_type'], 'online')
        self.assertEqual(query['include_granted_scopes'], 'false')

    def test_youtube_connection_keeps_the_youtube_scopes(self):
        query = self.query('youtube_connection')
        self.assertEqual(query['scope'].split(), list(settings.GOOGLE_OAUTH_SCOPES))
        self.assertIn('youtube.upload', query['scope'])
        self.assertEqual(query['access_type'], 'offline')
        self.assertIn('consent', query['prompt'])


if __name__ == '__main__':
    unittest.main()
