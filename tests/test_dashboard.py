import http.client
from pathlib import Path
import tempfile
from threading import Thread
import unittest

from agentnos.dashboard import make_server
from agentnos.domain import Task
from agentnos.storage import SqliteStore
from agentnos.workflow import new_state


class DashboardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = SqliteStore(Path(temp.name))
        self.server = make_server(self.store, 0)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, method="GET", path="/", headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            conn.request(method, path, headers=headers or {})
            response = conn.getresponse()
            return response.status, dict(response.getheaders()), response.read().decode()
        finally:
            conn.close()

    def test_loopback_and_read_only(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        status, headers, body = self.request()
        self.assertEqual(status, 200)
        self.assertIn("No workflows yet", body)
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(self.request("POST")[0], 405)
        self.assertEqual(self.request(headers={"Host":"example.invalid"})[0], 403)
        self.assertEqual(self.request(headers={"Origin":"https://example.invalid"})[0], 403)
        self.assertEqual(self.request(path="/run/not-a-uuid")[0], 404)

    def test_dashboard_escapes_task_content(self):
        state = new_state(Task('<script>alert("x")</script>', (), ("criterion",)), {},
                          baseline={"id":"test","digest":"a"*64}, commit="a", max_revisions=1,
                          max_calls=5, deadline_seconds=10)
        self.store.create(state)
        rid = state["run_id"]
        status, _, body = self.request(path="/run/"+rid)
        self.assertEqual(status, 200)
        self.assertNotIn("<script>", body)
        self.assertIn("&lt;script&gt;", body)
        self.assertIn(rid, body)
        self.assertEqual(self.request()[0], 200)
