import io
import json
import tempfile
import unittest
from unittest.mock import patch
from email.message import Message
from urllib.error import HTTPError
from pathlib import Path

from app import Workspace

class StubResponse(io.BytesIO):
    def __init__(self, code, payload):
        super().__init__(json.dumps(payload).encode())
        self.code = code
        self.headers = Message()
        self.headers["Content-Type"] = "application/json"

class StubTransport:
    """Deterministic HTTP transport for tests; no network required."""
    def open(self, request, timeout):
        from urllib.parse import urlsplit
        path = urlsplit(request.full_url).path
        if path == "/mock/error":
            raise HTTPError(request.full_url, 503, "Unavailable", Message(), io.BytesIO(b'{"error":"Unavailable"}'))
        if path == "/mock/echo":
            return StubResponse(200, {"received": json.loads(request.data)})
        if path == "/mock/slow":
            import time
            time.sleep(0.02)
        return StubResponse(200, {"status":"ok"})

class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.workspace = Workspace(Path(self.temp.name)/"tests.db", "http://127.0.0.1:8765")
        self.workspace.opener = StubTransport()
    def test_health_and_assertions(self):
        r=self.workspace.run({"url":"/mock/health","contains":"ok"})
        self.assertEqual(r["status"],200)
        self.assertTrue(r["passed"])
        self.assertEqual(len(r["checks"]),3)
    def test_failed_status(self):
        r=self.workspace.run({"url":"/mock/error","expected_status":200})
        self.assertEqual(r["status"],503)
        self.assertFalse(r["passed"])
    def test_expected_error_passes(self):
        self.assertTrue(self.workspace.run({"url":"/mock/error","expected_status":503})["passed"])
    def test_slow_assertion(self):
        self.assertFalse(self.workspace.run({"url":"/mock/slow","max_ms":1})["passed"])
    def test_post_echo(self):
        r=self.workspace.run({"url":"/mock/echo","method":"POST","body":'{"test":"hello"}',"headers":{"Content-Type":"application/json"},"contains":"hello"})
        self.assertTrue(r["passed"])
    def test_unapproved_origin(self):
        with self.assertRaises(ValueError):
            self.workspace.run({"url":"https://example.com"})
    def test_local_control_api_blocked(self):
        with self.assertRaises(ValueError):
            self.workspace.run({"url":self.workspace.base_url+"/api/history"})
    def test_credentials_blocked(self):
        with self.assertRaises(ValueError):
            self.workspace.run({"url":"/mock/health","headers":{"Authorization":"Bearer test"}})
    def test_monitor_runs_and_persists(self):
        self.workspace.add_monitor({"name":"Test","interval":30,"request":{"url":"/mock/health"}})
        self.workspace.tick()
        m=self.workspace.monitors()[0]
        self.assertIsNotNone(m["last_run"])
        self.assertTrue(any(r["source"]==f'monitor:{m["id"]}' for r in self.workspace.history()))
        self.workspace.change_monitor(m["id"],"toggle")
        self.assertFalse(self.workspace.monitors()[0]["enabled"])
        self.workspace.change_monitor(m["id"],"delete")
        self.assertFalse(self.workspace.monitors())
    def test_non_read_only_monitor_rejected(self):
        with self.assertRaises(ValueError):
            self.workspace.add_monitor({"name":"Unsafe","request":{"method":"POST","url":"/mock/echo"}})
    def test_query_removed_from_history(self):
        result=self.workspace.run({"url":"/mock/health?session=synthetic"})
        self.assertFalse(any("session" in r["url"] for r in self.workspace.history() if r["id"]==result["id"]))

if __name__ == "__main__":
    unittest.main()
