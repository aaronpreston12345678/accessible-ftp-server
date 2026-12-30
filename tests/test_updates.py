"""The update checker, against a stand-in for GitHub."""
import http.server, json, os, sys, threading, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import server_core as core, updates


class Updates(unittest.TestCase):
    def setUp(self):
        test = self
        class Page(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                test.asked = (self.path, dict(self.headers))
                self.send_response(test.code); self.end_headers()
                self.wfile.write(test.body)
            def log_message(self, *a): pass
        self.web = http.server.HTTPServer(("127.0.0.1", 0), Page)
        threading.Thread(target=self.web.serve_forever, daemon=True).start()
        updates.REPO, updates.API = "me/prog", f"http://127.0.0.1:{self.web.server_port}/repos/{{}}/latest"
        self.code = 200

    def tearDown(self):
        self.web.shutdown(); self.web.server_close()

    def release(self, tag):
        self.body = json.dumps({"tag_name": tag, "body": "a\r\nb"}).encode()
        return updates.newer()

    def test_versions(self):
        self.assertEqual(self.release("v99.0"), ("99.0", "a\nb"))
        self.assertEqual(self.asked[0], "/repos/me/prog/latest")
        for same_or_old in ("v" + core.APP_VERSION, core.APP_VERSION + ".0", "v1.0.0", "nightly", ""):
            self.assertIsNone(self.release(same_or_old), same_or_old)
        self.assertGreater(updates.numbers("1.10"), updates.numbers("1.9.9"))

    def test_problems(self):
        self.body, self.code = b"{}", 404
        self.assertIsNone(updates.newer())
        for self.code, self.body in ((500, b""), (200, b"<html>"), (200, b"[]"), (200, b"{}")):
            with self.assertRaises(updates.UpdateError):
                updates.newer()
        updates.API = "http://127.0.0.1:1/{}"
        with self.assertRaisesRegex(updates.UpdateError, "internet"):
            updates.newer()
        updates.REPO = ""
        with self.assertRaisesRegex(updates.UpdateError, "set up"):
            updates.newer()
