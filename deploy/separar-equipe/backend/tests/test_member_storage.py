"""Each team member of the internal workspace sees only their own Forge Max 3.0
videos and TOP 10 projects; the primary owner keeps the legacy folders."""
import json
import tempfile
import unittest
from pathlib import Path

from config import settings
from services import member_storage
from utils.user_context import reset_current_user, set_current_user, user_id


def internal(email):
    return {'role': 'owner', 'workspace_type': 'internal', 'storage_scope': 'legacy_owner',
            'workspace_id': 'ws_hfnew_internal', 'email': email, 'user_id': user_id(email), 'is_guest': False}


OWNER, ANA, BRUNO = 'dono@hfnew.test', 'ana@hfnew.test', 'bruno@hfnew.test'


class MemberStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.storage = settings.STORAGE_DIR
        settings.STORAGE_DIR = str(Path(self.temp.name) / 'storage')
        self.tokens = []

    def tearDown(self):
        while self.tokens:
            reset_current_user(self.tokens.pop())
        settings.STORAGE_DIR = self.storage
        self.temp.cleanup()

    def enable(self, primary=OWNER):
        path = member_storage.config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'primary_email': primary, 'enabled': True}))

    def login(self, email):
        self.tokens.append(set_current_user(internal(email)))

    def logout(self):
        reset_current_user(self.tokens.pop())

    def test_unconfigured_server_keeps_the_shared_folder(self):
        self.assertIsNone(member_storage.member_partition(internal(ANA)))
        self.assertEqual(member_storage.member_module_root('top10', internal(ANA)),
                         member_storage.member_module_root('top10', internal(OWNER)))

    def test_primary_keeps_legacy_folder_and_members_get_private_ones(self):
        self.enable()
        owner = member_storage.member_module_root('forge_max_extractor', internal(OWNER))
        ana = member_storage.member_module_root('forge_max_extractor', internal(ANA))
        bruno = member_storage.member_module_root('forge_max_extractor', internal(BRUNO))
        self.assertEqual(owner, Path(settings.STORAGE_DIR).resolve() / 'forge_max_extractor')
        self.assertEqual(ana, owner / 'members' / user_id(ANA))
        self.assertNotEqual(ana, bruno)
        self.assertNotIn('@', str(ana))

    def test_guest_workspaces_are_not_changed(self):
        self.enable()
        guest = {'role': 'guest', 'workspace_type': 'personal', 'storage_scope': 'user_' + 'a' * 20,
                 'email': ANA, 'user_id': user_id(ANA)}
        self.assertIsNone(member_storage.member_partition(guest))

    def test_top10_projects_are_private_per_member(self):
        from services import top10_service as studio
        self.enable()
        self.login(ANA)
        project = studio.create_project('Projeto da Ana')
        self.assertEqual([item['id'] for item in studio.list_projects()], [project['id']])
        self.logout()
        for email in (OWNER, BRUNO):
            self.login(email)
            self.assertEqual(studio.list_projects(), [], email)
            with self.assertRaises(Exception):
                studio.read_project(project['id'])
            self.logout()

    def test_top10_signed_media_of_a_member_still_resolves(self):
        from urllib.parse import parse_qs, urlsplit
        from services import top10_service as studio
        self.enable()
        self.login(ANA)
        project = studio.create_project('Midia da Ana')
        files = studio.project_root(project['id']) / 'files'
        (files / 'cena.mp4').write_bytes(b'video')
        url = studio.media_url(project['id'], 'cena.mp4')
        self.logout()
        query = {key: value[0] for key, value in parse_qs(urlsplit(url).query).items()}
        path = studio.resolve_media(project['id'], 'cena.mp4', query['scope'], int(query['expires']), query['sig'])
        self.assertEqual(path.read_bytes(), b'video')

    def test_forge_max_videos_are_private_per_member(self):
        from services.forge_max import extractor_service as extractor
        self.enable()
        self.login(ANA)
        ana_root = extractor._videos_root()
        video_id = 'extractor_' + 'c' * 16
        (ana_root / video_id).mkdir(parents=True)
        extractor._write_manifest(ana_root / video_id, {'id': video_id, 'status': 'ready', 'media_key': 'k' * 32,
                                                         'source_path': str(ana_root / video_id / 'source/original.mp4'),
                                                         'clips': [], 'scenes': []})
        self.logout()
        for email in (OWNER, BRUNO):
            self.login(email)
            self.assertNotEqual(extractor._videos_root(), ana_root)
            self.assertFalse((extractor._videos_root() / video_id).exists())
            self.logout()
        # Media links (protected by the media key) still find the member's video.
        found, _ = extractor._media_manifest(video_id, 'k' * 32)
        self.assertEqual(found, (ana_root / video_id).resolve())


if __name__ == '__main__':
    unittest.main()
