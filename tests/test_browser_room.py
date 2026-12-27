import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from browser_room import Handler, ASSETS


class BrowserRoomHTTPTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def request(self, path, method="GET", headers=None):
        c = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            c.request(method, path, headers=headers or {})
            r = c.getresponse()
            return r.status, dict(r.getheaders()), r.read()
        finally:
            c.close()

    def test_static_assets_and_policy(self):
        for path in ASSETS:
            status, headers, body = self.request(path)
            self.assertEqual(status, 200)
            self.assertIn("connect-src 'none'", headers["Content-Security-Policy"])
            self.assertIn("frame-src 'none'", headers["Content-Security-Policy"])
            self.assertTrue(body)

    def test_disallows_api_and_file_access(self):
        for path in ("/api/state", "/credentials.py", "/../treehouse.py"):
            self.assertEqual(self.request(path)[0], 404)
        self.assertEqual(self.request("/", "POST")[0], 501)
        self.assertEqual(self.request("/", headers={"Host":"example.com"})[0],403)
