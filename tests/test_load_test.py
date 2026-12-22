import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import load_test


class LoadTestContract(unittest.TestCase):
    def test_partial_failures_and_invalid_success_bodies_exit_nonzero(self):
        class Handler(BaseHTTPRequestHandler):
            calls = 0

            def log_message(self, *args):
                pass

            def respond(self, payload):
                data = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self.respond({"name": "mnist-8", "versions": ["v2"]})

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                Handler.calls += 1
                output = {"name": "Plus214_Output_0", "shape": [1, 10], "datatype": "FP32",
                          "data": [0.0] * (10 if Handler.calls == 1 else 9)}
                self.respond({"model_name": "mnist-8", "model_version": "v2", "outputs": [output]})

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                with tempfile.TemporaryDirectory() as tmp:
                    output = Path(tmp) / "samples.json"
                    with patch("sys.argv", ["load_test.py", "--url", f"http://127.0.0.1:{server.server_port}",
                                            "--requests", "2", "--output", str(output)]):
                        self.assertEqual(load_test.main(), 1)
                    result = json.loads(output.read_text())
                    self.assertEqual(result["summary"]["successes"], 1)
                    self.assertEqual(result["summary"]["errors"], 1)
                    self.assertEqual(len(result["samples"]), 2)
            finally:
                server.shutdown()
                thread.join()
