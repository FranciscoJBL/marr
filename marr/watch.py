"""One live, portable run page. HTTP is opt-in and never serves a directory."""

import asyncio
import hashlib
import json
import os
import re
import secrets
import stat
import time
from contextvars import ContextVar
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event

from .kernel import encode
from .observe import LEGACY_PRIVATE, PRIVATE, atomic, public_event

# CLI calls, including nested campaign runs, get one announcement per output.
# A library caller need not open a socket or write to the terminal.
announce = ContextVar("announce", default=None)


def page(raw=None):
    template = Path(__file__).with_name("monitor.html").read_text(encoding="utf-8")
    # Do not let an untrusted message end the data block.
    # JSON strings can contain Unicode line separators. Only LF delimits records.
    payload = "null" if raw is None else "[" + ",".join(raw.rstrip("\n").split("\n")) + "]"
    return template.replace("__JOURNAL__", payload.replace("<", "\\u003c").replace(">", "\\u003e")
                            .replace("&", "\\u0026"))


class LivePage:
    def __init__(self, private):
        self.path = private / "monitor.html"
        self.journal = private / "trace.jsonl"
        self.url = self.path.resolve().as_uri()
        self.timer = None

    def update(self, entry):
        # Coalesce bursts without waiting for another event during a long dispatch.
        if entry["type"] in ("run", "end"):
            if self.timer:
                self.timer.cancel()
            self.flush()
            if entry["type"] == "run" and (notify := announce.get()):
                local = self.url
                self.url = preview_url(self.path.parent.parent) or local
                notify(self.url, local)
        elif not self.timer:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                self.flush()
            else:
                self.timer = loop.call_later(1, self.flush)

    def flush(self):
        self.timer = None
        atomic(self.path, page(self.journal.read_text(encoding="utf-8")))


def preview_host():
    host = os.environ.get("CODEX_PREVIEW_HOST", "")
    match = re.fullmatch(r"[a-f0-9]{32}--([1-9][0-9]{0,4})--preview\.chatgpt\.site", host)
    if not match or int(match[1]) > 65535:
        raise ValueError("--preview requires the Codex Cloud CODEX_PREVIEW_HOST for this port")
    return host, int(match[1])


def run_key(directory):
    return hashlib.sha256(os.fsencode(directory.resolve())).hexdigest()


def preview_url(directory):
    """Only advertise a portal if its local viewer is already watching this run."""
    if not os.environ.get("CODEX_PREVIEW_HOST"):
        return None
    try:
        host, port = preview_host()
        conn = HTTPConnection("127.0.0.1", port, timeout=0.5)
        try:
            conn.request("HEAD", "/", headers={"Host": host})
            response = conn.getresponse()
            if response.status == 200 and response.getheader("X-MARR-Run") == run_key(directory):
                return "https://" + host + "/"
        finally:
            conn.close()
    except (OSError, HTTPException, ValueError):
        pass


def regular(path):
    """Reject linked files and directories, special files and replaced entries."""
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or path.resolve() != path or info.st_nlink != 1:
        raise PermissionError("Unsafe monitor source")
    stream = path.open("rb")
    if not os.path.samestat(info, os.fstat(stream.fileno())):
        stream.close()
        raise PermissionError("Monitor source changed")
    return stream


def read_json(path):
    with regular(path) as source:
        return json.load(source)


def snapshot(root):
    """Public archives carry a final tree, without a private journal to replay."""
    tree = read_json(root / "tree.json")
    if tree["status"] == "running":
        return
    ms = tree["elapsed_ms"]
    yield dict(seq=1, ms=0, type="run", mode=tree["mode"], started=tree["started"], trace="snapshot")
    yield dict(seq=2, ms=ms, type="tree", changes=list(tree["nodes"].values()))
    yield dict(seq=3, ms=ms, type="end", status=tree["status"])


class Handler(BaseHTTPRequestHandler):
    types = {"": "text/html; charset=utf-8", "stream": "text/event-stream; charset=utf-8",
             "solution.html": "text/html; charset=utf-8", "solution.pdf": "application/pdf"}

    def log_message(self, *args):
        pass

    def do_GET(self):
        server = self.server
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1 or hosts[0] not in server.hosts:
            self.send_error(403)
            return
        route = self.path.removeprefix(server.prefix)
        # BaseHTTPRequestHandler otherwise silently normalizes a leading //.
        if not self.path.startswith(server.prefix) or route not in self.types or self.requestline.split()[1] != self.path:
            self.send_error(404)
            return
        solution = route.startswith("solution.")
        if solution:
            from .solution import render
            try:
                body = render(read_json(server.root / "report.json"), route, server.root)
            except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, RecursionError):
                self.send_error(404)
                return
        elif not route:
            body = page().encode()
        self.send_response(200)
        self.send_header("Content-Type", self.types[route])
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "SAMEORIGIN" if solution else "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        if route == "stream":
            self.send_header("X-Accel-Buffering", "no")
        else:
            self.send_header("Content-Length", str(len(body)))
        if route == "solution.html":
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'")
        elif not route:
            self.send_header("Content-Security-Policy", "script-src-attr 'none'; object-src 'none'; base-uri 'none'")
        if not route and server.preview and self.command == "HEAD" and self.client_address[0] == "127.0.0.1":
            self.send_header("X-MARR-Run", run_key(server.root))
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            if route == "stream":
                self.stream(int(self.headers.get("Last-Event-ID", "0")))
            else:
                self.wfile.write(body)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, RecursionError):
            return

    do_HEAD = do_GET

    def event(self, row, after):
        if row["seq"] <= after:
            return
        if row["type"] == "end":
            report = self.server.root / "report.json"
            row["solution"] = (row.get("solution", True) and row["status"] == "solved"
                               and report.is_file() and not report.is_symlink())
        if self.server.preview:
            row = public_event(row)
        self.wfile.write(b"id: %d\ndata: " % row["seq"] + encode(row).encode() + b"\n\n")

    def stream(self, after):
        path, root = self.server.source, self.server.root
        offset = last = 0
        while True:
            if path.is_symlink() or path.parent.is_symlink() or root.is_symlink():
                return
            if path.is_file():
                with regular(path) as source:
                    source.seek(offset)
                    for raw in source:
                        if not raw.endswith(b"\n"):
                            break
                        offset += len(raw)
                        row = json.loads(raw)
                        self.event(row, after)
                        last = time.monotonic()
                        if row["type"] == "end":
                            return
            elif not offset and (root / "report.json").is_file() and (root / "tree.json").is_file():
                for row in snapshot(root):
                    self.event(row, after)
                return
            if time.monotonic() - last > 5:
                self.wfile.write(b": waiting\n\n")
                last = time.monotonic()
            if self.server.closed.wait(0.1):
                return


class Server(ThreadingHTTPServer):
    def __init__(self, directory, port=0, *, preview=False):
        if not 0 <= port <= 65535:
            raise ValueError("Invalid watch port")
        root = Path(directory).absolute()
        if root.is_symlink():
            raise ValueError("Linked run directory")
        self.root = root = root.resolve()
        self.preview = preview
        self.closed = Event()
        if preview:
            self.host, expected = preview_host()
            if port and port != expected:
                raise ValueError("Port does not match CODEX_PREVIEW_HOST")
            super().__init__(("0.0.0.0", expected), Handler)
            self.hosts = (self.host, self.host + ":443", f"{self.host}:{expected}")
            self.prefix = "/"
            self.url = "https://" + self.host + "/"
        else:
            super().__init__(("127.0.0.1", port), Handler)
            self.host = f"127.0.0.1:{self.server_port}"
            self.hosts = (self.host,)
            self.prefix = "/" + secrets.token_urlsafe(20) + "/"
            self.url = "http://" + self.host + self.prefix
        self.source = root / PRIVATE / "trace.jsonl"
        legacy = root / LEGACY_PRIVATE / "trace.jsonl"
        if not self.source.parent.exists() and legacy.is_file():
            self.source = legacy

    def server_close(self):
        self.closed.set()
        super().server_close()


def watch(directory, port=0, *, preview=False):
    with Server(directory, port, preview=preview) as server:
        print(server.url, flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
