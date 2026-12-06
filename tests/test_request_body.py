"""Regression tests for the request body sent to the backend.

Direct mode must send the required "model" field (issue #1); adapter mode
must keep sending the bare {state, questions} document.
"""
import importlib
import json
import unittest
from unittest import mock

from jev_skill_router import mcp_server


def _capture_urlopen(records):
    """Return a urlopen stand-in that records the request body and answers 200."""

    def fake_urlopen(req, timeout=0):
        records.append({
            "url": req.full_url,
            "body": json.loads(req.data.decode("utf-8")),
            "auth": req.get_header("Authorization"),
        })
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = json.dumps({
            "model": "jev-latest",
            "answers": {"which": {"choice": "a", "probabilities": {"a": 1.0}}},
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }).encode("utf-8")
        return response

    return fake_urlopen


class CallAdapterBodyTests(unittest.TestCase):
    def setUp(self):
        self.records = []
        patcher = mock.patch.object(mcp_server.urllib.request, "urlopen", _capture_urlopen(self.records))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.document = {"state": {"request": "x", "recent_context": ""}, "questions": {"which": {}}}

    def test_direct_mode_sends_model(self):
        with mock.patch.object(mcp_server, "ADAPTER_URL", ""), \
                mock.patch.object(mcp_server, "TYPESAFE_API_KEY", "test-key"):
            mcp_server.call_adapter(self.document)

        self.assertEqual(len(self.records), 1)
        sent = self.records[0]["body"]
        self.assertEqual(sent["model"], "jev-latest")
        # The caller's document is not mutated.
        self.assertNotIn("model", self.document)
        # state and questions are passed through unchanged.
        self.assertEqual(sent["state"], self.document["state"])
        self.assertEqual(sent["questions"], self.document["questions"])

    def test_direct_mode_sends_model_to_typesafe_url(self):
        with mock.patch.object(mcp_server, "ADAPTER_URL", ""), \
                mock.patch.object(mcp_server, "TYPESAFE_API_KEY", "test-key"):
            mcp_server.call_adapter(self.document)

        self.assertEqual(self.records[0]["url"], mcp_server.TYPESAFE_URL)

    def test_adapter_mode_body_is_unchanged(self):
        with mock.patch.object(mcp_server, "ADAPTER_URL", "http://adapter.example:3004"), \
                mock.patch.object(mcp_server, "ADAPTER_TOKEN", "adapter-token"):
            mcp_server.call_adapter(self.document)

        self.assertEqual(len(self.records), 1)
        sent = self.records[0]["body"]
        self.assertEqual(sent, self.document)
        self.assertNotIn("model", sent)
        self.assertEqual(self.records[0]["url"], "http://adapter.example:3004/")

    def test_adapter_mode_wins_over_direct_mode(self):
        with mock.patch.object(mcp_server, "ADAPTER_URL", "http://adapter.example:3004"), \
                mock.patch.object(mcp_server, "ADAPTER_TOKEN", "adapter-token"), \
                mock.patch.object(mcp_server, "TYPESAFE_API_KEY", "test-key"):
            mcp_server.call_adapter(self.document)

        self.assertNotIn("model", self.records[0]["body"])
        self.assertEqual(self.records[0]["auth"], "Bearer adapter-token")

    def test_direct_mode_without_key_raises_before_sending(self):
        with mock.patch.object(mcp_server, "ADAPTER_URL", ""), \
                mock.patch.object(mcp_server, "TYPESAFE_API_KEY", ""):
            with self.assertRaises(RuntimeError):
                mcp_server.call_adapter(self.document)

        self.assertEqual(self.records, [])


class TypesafeModelDefaultTests(unittest.TestCase):
    """TYPESAFE_MODEL is read once at import time; reload with a patched env."""

    def _reload_with_env(self, env):
        with mock.patch.dict(mcp_server.os.environ, env, clear=True):
            return importlib.reload(mcp_server)

    def tearDown(self):
        importlib.reload(mcp_server)

    def test_default_is_jev_latest(self):
        fresh = self._reload_with_env({})
        self.assertEqual(fresh.TYPESAFE_MODEL, "jev-latest")

    def test_env_override(self):
        fresh = self._reload_with_env({"JEV_TYPESAFE_MODEL": "jev-1.14.0"})
        self.assertEqual(fresh.TYPESAFE_MODEL, "jev-1.14.0")

    def test_env_override_is_sent(self):
        records = []
        fresh = self._reload_with_env({"JEV_TYPESAFE_MODEL": "jev-1.14.0", "JEV_TYPESAFE_API_KEY": "test-key"})
        with mock.patch.object(fresh.urllib.request, "urlopen", _capture_urlopen(records)):
            fresh.call_adapter({"state": {}, "questions": {}})
        self.assertEqual(records[0]["body"]["model"], "jev-1.14.0")


if __name__ == "__main__":
    unittest.main()
