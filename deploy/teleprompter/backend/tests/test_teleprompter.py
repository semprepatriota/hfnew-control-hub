"""Teleprompter backend tests. Run on the VPS by install.py with the real
backend modules, and locally against local_stubs/ (see README)."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import HTTPException

from config import settings
from services import teleprompter_service as service
from utils.user_context import reset_current_user, set_current_user

LOCAL = os.environ.get("TELEPROMPTER_LOCAL_STUBS") == "1"


def script(id_, updated, text="texto", deleted=False, title="Roteiro"):
    return {"id": id_, "title": title, "text": text, "updatedAt": updated, "deleted": deleted}


class MergeTests(unittest.TestCase):
    def test_last_writer_wins_per_script(self):
        server = [script("tp_aaaa", 10, "velho"), script("tp_bbbb", 50, "servidor")]
        client = [script("tp_aaaa", 20, "novo"), script("tp_bbbb", 40, "cliente antigo"), script("tp_cccc", 5, "so no cliente")]
        merged = {item["id"]: item for item in service.merge_scripts(server, client, now_ms=100)}
        self.assertEqual(merged["tp_aaaa"]["text"], "novo")
        self.assertEqual(merged["tp_bbbb"]["text"], "servidor")
        self.assertEqual(merged["tp_cccc"]["text"], "so no cliente")

    def test_deletions_are_kept_as_tombstones_and_win_ties(self):
        merged = service.merge_scripts([script("tp_aaaa", 30, "texto")], [script("tp_aaaa", 30, deleted=True)], now_ms=100)
        self.assertEqual(merged, [{"id": "tp_aaaa", "title": "Roteiro", "text": "", "updatedAt": 30, "deleted": True}])

    def test_old_tombstones_expire(self):
        day = 24 * 3600 * 1000
        merged = service.merge_scripts([script("tp_aaaa", 1, deleted=True)], [], now_ms=service.TOMBSTONE_DAYS * day + 10)
        self.assertEqual(merged, [])

    def test_invalid_ids_are_ignored_and_limit_is_enforced(self):
        merged = service.merge_scripts([], [script("../x", 5), script("tp_good", 6)], now_ms=10)
        self.assertEqual([item["id"] for item in merged], ["tp_good"])
        many = [script(f"tp_{i:05d}", i + 1) for i in range(service.MAX_SCRIPTS + 1)]
        with self.assertRaises(HTTPException) as limited:
            service.merge_scripts([], many, now_ms=10)
        self.assertEqual(limited.exception.status_code, 413)


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.storage = settings.STORAGE_DIR
        settings.STORAGE_DIR = str(Path(self.temp.name) / "storage")
        self.context = {"role": "guest", "workspace_type": "personal", "storage_scope": "test_tp_a", "workspace_id": "ws_tp_a"}
        self.token = set_current_user(self.context)

    def tearDown(self):
        reset_current_user(self.token)
        settings.STORAGE_DIR = self.storage
        self.temp.cleanup()

    def test_sync_persists_and_isolates_workspaces(self):
        body = service.SyncRequest(scripts=[script("tp_aaaa", 10, "meu roteiro")])
        self.assertEqual(service.sync_scripts(body)["scripts"][0]["text"], "meu roteiro")
        self.assertEqual(service.list_scripts()["scripts"][0]["id"], "tp_aaaa")
        other = set_current_user({**self.context, "storage_scope": "test_tp_b", "workspace_id": "ws_tp_b"})
        try:
            self.assertEqual(service.list_scripts()["scripts"], [])
        finally:
            reset_current_user(other)
        newer = service.SyncRequest(scripts=[script("tp_aaaa", 5, "edicao antiga")])
        self.assertEqual(service.sync_scripts(newer)["scripts"][0]["text"], "meu roteiro")

    def test_request_model_rejects_bad_ids(self):
        with self.assertRaises(Exception):
            service.SyncRequest(scripts=[script("tp_../../etc", 1)])


class GenerateTests(unittest.TestCase):
    def response(self, payload, status=200):
        response = Mock(status_code=status)
        response.json.return_value = {"choices": [{"message": {"content": json.dumps(payload)}}]}
        return response

    def test_requires_central_key(self):
        with patch.object(service, "get_central_chatgpt_config", return_value={"api_key": ""}):
            with self.assertRaises(HTTPException) as missing:
                service.generate_script(service.GenerateRequest(topic="cafe"))
        self.assertEqual(missing.exception.status_code, 503)
        with patch.object(service, "get_central_chatgpt_config", return_value={"api_key": ""}):
            self.assertFalse(service.ai_configured())

    def test_generates_clean_script_with_target_length(self):
        text = "Voce sabia que o cafe [pausa] muda seu dia?\n\n\n\n" + " ".join(["palavra"] * 140)
        central = {"api_key": "test-only-not-a-real-key", "model": "test-model"}
        with patch.object(service, "get_central_chatgpt_config", return_value=central), \
                patch.object(service.requests, "post", return_value=self.response({"title": "Cafe", "script": text})) as post:
            result = service.generate_script(service.GenerateRequest(topic="beneficios do cafe", format="top5", duration_seconds=60))
        request = post.call_args.kwargs["json"]
        self.assertEqual(request["model"], "test-model")
        self.assertIn("TOP 5", request["messages"][1]["content"])
        self.assertIn("150 palavras", request["messages"][1]["content"])
        self.assertIn("<<<beneficios do cafe>>>", request["messages"][1]["content"])
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer test-only-not-a-real-key")
        self.assertNotIn("[pausa]", result["text"])
        self.assertNotIn("\n\n\n", result["text"])
        self.assertEqual(result["title"], "Cafe")
        self.assertEqual(result["target_words"], 150)

    def test_rewrite_mode_sends_the_current_script(self):
        central = {"api_key": "k", "model": "m"}
        with patch.object(service, "get_central_chatgpt_config", return_value=central), \
                patch.object(service.requests, "post", return_value=self.response({"title": "T", "script": " ".join(["ok"] * 30)})) as post:
            service.generate_script(service.GenerateRequest(base_text="roteiro atual aqui", instruction="mais curto"))
        prompt = post.call_args.kwargs["json"]["messages"][1]["content"]
        self.assertIn("reescreva", prompt)
        self.assertIn("<<<mais curto>>>", prompt)

    def test_errors_are_clear(self):
        central = {"api_key": "k"}
        with patch.object(service, "get_central_chatgpt_config", return_value=central):
            with self.assertRaises(HTTPException) as empty_topic:
                service.generate_script(service.GenerateRequest(topic="  "))
            self.assertEqual(empty_topic.exception.status_code, 400)
            with patch.object(service.requests, "post", return_value=self.response({}, status=429)):
                with self.assertRaises(HTTPException) as limited:
                    service.generate_script(service.GenerateRequest(topic="x"))
            self.assertEqual(limited.exception.status_code, 429)
            with patch.object(service.requests, "post", return_value=self.response({"title": "T", "script": "curto"})):
                with self.assertRaises(HTTPException) as short:
                    service.generate_script(service.GenerateRequest(topic="x"))
            self.assertEqual(short.exception.status_code, 502)

    def test_words_for_duration(self):
        self.assertEqual(service.words_for(60, "pt-BR"), 150)
        self.assertEqual(service.words_for(60, "en-US"), 160)
        self.assertEqual(service.words_for(5, "pt-BR"), 30)


@unittest.skipIf(LOCAL, "Integration with the real access policy runs on the VPS")
class IntegrationTests(unittest.TestCase):
    def test_api_prefix_is_guarded_by_the_teleprompter_module(self):
        from services.access_policy import module_for_api_path
        from utils.request_auth import is_public_api_request
        self.assertEqual(module_for_api_path("/api/teleprompter/scripts"), "teleprompter")
        self.assertEqual(module_for_api_path("/api/teleprompter/generate"), "teleprompter")
        self.assertFalse(is_public_api_request("/api/teleprompter/scripts"))


if __name__ == "__main__":
    unittest.main()
