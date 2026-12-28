import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from quotadeck.http import get_json, ProviderError


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/ok":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"status":"running"}')
        else:
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/secret")
            self.end_headers()

    def log_message(self, *args):
        pass


class HttpTests(unittest.TestCase):
    def test_local_get_and_no_redirect(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{srv.server_port}"
            self.assertEqual(get_json(url + "/ok"), {"status": "running"})
            with self.assertRaises(ProviderError):
                get_json(url + "/redirect")
        finally:
            srv.shutdown()
            srv.server_close()
            thread.join()
