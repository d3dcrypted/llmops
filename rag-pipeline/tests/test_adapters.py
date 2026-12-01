import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from adapters import http_embedder, http_reranker

class Fake(BaseHTTPRequestHandler):
    """Canned replies on loopback: the parse path is exercised without a network."""
    reply = {}

    def do_POST(self):
        Fake.seen = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        body = json.dumps(Fake.reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass

class AdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Fake)
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def test_embedder_orders_by_index(self):
        Fake.reply = {"data": [{"index": 1, "embedding": [0.0, 1.0]},
                               {"index": 0, "embedding": [1.0, 0.0]}]}
        self.assertEqual(http_embedder(self.url, "m")(["a", "b"]), [[1.0, 0.0], [0.0, 1.0]])
        self.assertEqual(Fake.seen, {"model": "m", "input": ["a", "b"]})

    def test_reranker_maps_scores_back_to_input_order(self):
        Fake.reply = {"results": [{"index": 1, "relevance_score": 0.9},
                                  {"index": 0, "relevance_score": 0.1}]}
        self.assertEqual(http_reranker(self.url, "m")("q", ["a", "b"]), [0.1, 0.9])

    def test_malformed_reply_is_an_error(self):
        Fake.reply = {"data": [{"index": 0, "embedding": "nope"}]}
        with self.assertRaises(ValueError): http_embedder(self.url, "m")(["a"])
        Fake.reply = {"results": [{"index": 5, "relevance_score": 0.1}]}
        with self.assertRaises(ValueError): http_reranker(self.url, "m")("q", ["a"])

    def test_rejects_non_http_scheme(self):
        with self.assertRaises(ValueError): http_embedder("file:///etc/passwd", "m")(["a"])

if __name__ == "__main__": unittest.main()
