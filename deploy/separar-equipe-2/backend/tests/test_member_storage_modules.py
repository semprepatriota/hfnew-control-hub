"""Ranking Multimidia, Forge 50/50 and Teleprompter keep each team member's work
private inside the internal workspace; the primary owner keeps the legacy folders."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from fastapi import HTTPException

from config import settings
from services import member_storage
from utils.user_context import reset_current_user, set_current_user, user_id

OWNER, ANA, BRUNO = 'dono@hfnew.test', 'ana@hfnew.test', 'bruno@hfnew.test'


def internal(email):
    return {'role': 'owner', 'workspace_type': 'internal', 'storage_scope': 'legacy_owner',
            'workspace_id': 'ws_hfnew_internal', 'email': email, 'user_id': user_id(email), 'is_guest': False}


class ModuleSeparationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.storage = settings.STORAGE_DIR
        settings.STORAGE_DIR = str(Path(self.temp.name) / 'storage')
        path = member_storage.config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'primary_email': OWNER, 'enabled': True}))
        self.tokens = []

    def tearDown(self):
        while self.tokens:
            reset_current_user(self.tokens.pop())
        settings.STORAGE_DIR = self.storage
        self.temp.cleanup()

    def login(self, email):
        self.tokens.append(set_current_user(internal(email)))

    def logout(self):
        reset_current_user(self.tokens.pop())

    def test_ranking_folders_and_signed_media(self):
        from services import ranking_service as ranking
        self.login(ANA)
        ana_root = ranking.root()
        (ana_root / 'media' / ('a' * 32 + '.mp4')).write_bytes(b'cena')
        url = ranking.media_url('media', 'a' * 32 + '.mp4')
        self.logout()
        self.login(OWNER)
        owner_root = ranking.root()
        self.logout()
        self.assertEqual(owner_root, Path(settings.STORAGE_DIR).resolve() / 'ranking')
        self.assertEqual(ana_root, owner_root / 'members' / user_id(ANA))
        self.login(BRUNO)
        self.assertNotEqual(ranking.root(), ana_root)
        self.logout()
        query = {key: value[0] for key, value in parse_qs(urlsplit(url).query).items()}
        found = ranking.resolve_media('media', 'a' * 32 + '.mp4', query['scope'], int(query['expires']), query['sig'])
        self.assertEqual(found.read_bytes(), b'cena')

    def test_forge5050_projects_are_private_and_media_still_plays(self):
        from routes import forge_5050 as forge
        project_id = 'forge5050_20261210_120000_abcdef12'
        self.login(ANA)
        ana_projects = forge._projects_root()
        project = forge._project_dir(project_id)
        (project / 'videos' / 'cena.mp4').write_bytes(b'video')
        self.assertEqual(forge._existing_project_dir(project_id), project)
        self.logout()
        self.login(OWNER)
        owner_projects = forge._projects_root()
        self.logout()
        self.assertEqual(owner_projects, (Path(settings.STORAGE_DIR) / 'forge_50_50' / 'projects').resolve())
        self.assertEqual(ana_projects, (owner_projects.parent / 'members' / user_id(ANA) / 'projects').resolve())
        # Bruno and the owner cannot open Ana's project through the API...
        for email in (OWNER, BRUNO):
            self.login(email)
            with self.assertRaises(HTTPException):
                forge._existing_project_dir(project_id)
            self.logout()
        # ...but the media link used by the player (public, no member) still finds it.
        self.assertEqual(forge._media_project_dir(project_id, None), project.resolve())
        with self.assertRaises(HTTPException):
            forge._media_project_dir('../../etc', None)

    def test_teleprompter_scripts_are_private(self):
        from services import teleprompter_service as service
        self.login(ANA)
        service.sync_scripts(service.SyncRequest(scripts=[{'id': 'tp_ana1', 'title': 'Ana', 'text': 'roteiro', 'updatedAt': 10}]))
        self.assertEqual([item['id'] for item in service.list_scripts()['scripts']], ['tp_ana1'])
        self.logout()
        for email in (OWNER, BRUNO):
            self.login(email)
            self.assertEqual(service.list_scripts()['scripts'], [], email)
            self.logout()


if __name__ == '__main__':
    unittest.main()
