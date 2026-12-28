"""Live delivery before dispatch, after completion, and on the private preview boundary."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.client import HTTPConnection
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import patch

from marr.onboarding import resource
from marr.watch import Server, preview_url


class Delivery(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name) / "fresh run"
        self.page = self.out / ".marr/monitor.html"

    def serve(self, *, preview=False):
        if preview:
            # Simulate the trusted proxy on loopback only, with no real Cloud settings.
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            host = "a" * 32 + f"--{port}--preview.chatgpt.site"
            self.enterContext(patch.dict(os.environ, CODEX_PREVIEW_HOST=host))
            bind = HTTPServer.server_bind

            def local(server):
                self.assertEqual(server.server_address, ("0.0.0.0", port))
                server.server_address = ("127.0.0.1", port)
                bind(server)

            with patch.object(HTTPServer, "server_bind", local):
                server = Server(self.out, port, preview=True)
        else:
            server = Server(self.out)
        self.enterContext(server)
        thread = threading.Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.server = server
        return server

    def get(self, path, status=200, host=None, method="GET"):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            conn.request(method, path, headers={"Host": host or self.server.host})
            response = conn.getresponse()
            self.assertEqual(response.status, status)
            return response.read()
        finally:
            conn.close()

    def test_quiet_handoff_is_visible_while_pending_and_file_survives_exit(self):
        args = [sys.executable, "-m", "marr", "handoff", resource("census") / "problem.json",
                "--out", self.out, "--brief", "--quiet", "--wait-seconds", "3"]
        with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
            self.assertIn(self.page.as_uri(), process.stderr.readline())
            self.assertTrue(self.page.is_file())
            deadline = time.monotonic() + 2.5
            while '"kind":"request"' not in self.page.read_text(encoding="utf-8"):
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.05)
            self.assertIsNone(process.poll())
            self.assertNotIn('"type":"end"', self.page.read_text(encoding="utf-8"))
            stdout, _ = process.communicate(timeout=5)
        result = json.loads(stdout)
        self.assertEqual((process.returncode, result["status"]), (5, "paused"))
        self.assertEqual(result["live"], self.page.as_uri())
        self.assertEqual(Path(result["monitor"]), self.page)
        self.assertNotIn("solution_pdf", result)
        self.assertIn('"type":"end"', self.page.read_text(encoding="utf-8"))

    def test_preview_requires_the_environment_origin_and_correct_run(self):
        for host in ("", "localhost", "example.org", "user@abc--3000--preview.chatgpt.site",
                     "a"*32 + "--3000--preview.chatgpt.site.evil"):
            with patch.dict(os.environ, CODEX_PREVIEW_HOST=host), self.assertRaises(ValueError):
                Server(self.out, 3000, preview=True)
        server = self.serve(preview=True)
        self.assertFalse(self.out.exists())
        self.assertEqual(preview_url(self.out), server.url)
        self.assertIsNone(preview_url(self.out.parent))
        with self.assertRaises(ValueError):
            Server(self.out, server.server_port - 1, preview=True)
        self.get("/", 403, "evil.example")
        self.get("/", 403, f"127.0.0.1:{server.server_port}")
        self.get("/", 403, server.host + ":444")
        self.get("/", host=server.host + ":443")
        for path in ("/report.json", "/.marr/trace.jsonl", "/%2e%2e/report.json", "/../stream", "//stream",
                     "/solution.html?file=report.json", "/tree.json", "/events.jsonl", "/.marr/monitor.html"):
            self.get(path, 404)
        self.get("/", 501, method="POST")

    def test_hosted_stream_redacts_bodies_and_solution_is_rendered_from_checked_data(self):
        server = self.serve(preview=True)
        proc = subprocess.run([sys.executable, "-m", "marr", "demo", "--quiet", "--out", self.out],
                              capture_output=True, check=True, text=True)
        receipt = json.loads(proc.stdout)
        self.assertEqual(receipt["live"], server.url)
        self.assertIn(server.url, proc.stderr)
        self.assertIn(self.page.as_uri(), proc.stderr)
        self.assertIn(b"EventSource", self.get("/"))
        data = self.get("/stream")
        rows = [json.loads(line[6:]) for line in data.splitlines() if line.startswith(b"data: ")]
        messages = [row for row in rows if row["type"] == "message"]
        self.assertTrue(messages)
        self.assertTrue(all(row["body"] is None for row in messages))
        self.assertNotIn(b"qualifying_pairs", data)
        self.assertEqual(rows[-1]["status"], "solved")
        self.assertTrue(rows[-1]["solution"])
        for ext in ("html", "pdf"):
            name = f"solution.{ext}"
            path = self.out / name
            self.assertEqual(Path(receipt[f"solution_{ext}"]), path)
            path.write_bytes(b"Untrusted archive content")
            body = self.get("/" + name)
            self.assertNotIn(b"Untrusted archive content", body)
            self.assertIn(b"Executive summary" if ext == "html" else b"%PDF-", body)
        report = self.out / "report.json"
        data = json.loads(report.read_text(encoding="utf-8"))
        data["root"]["answer"] = "tampered"
        report.write_text(json.dumps(data), encoding="utf-8")
        self.get("/solution.html", 404)

    def test_public_tree_has_no_invented_messages_and_cannot_read_linked_report(self):
        prefix = self.serve().prefix
        subprocess.run([sys.executable, "-m", "marr", "demo", "--quiet", "--out", self.out],
                       capture_output=True, check=True)
        self.get("/", 404)
        self.get(prefix, 403, "localhost")
        private = self.page.parent
        backup = self.out.parent / "private"
        private.rename(backup)
        rows = [json.loads(line[6:]) for line in self.get(prefix + "stream").splitlines()
                if line.startswith(b"data: ")]
        self.assertEqual([row["type"] for row in rows], ["run", "tree", "end"])
        self.assertEqual(rows[-1]["status"], "solved")
        report = self.out / "report.json"
        original = self.out.parent / "report.json"
        report.rename(original)
        report.symlink_to(original)
        self.get(prefix + "solution.pdf", 404)
        private.symlink_to(backup, target_is_directory=True)
        self.assertFalse(self.get(prefix + "stream"))
