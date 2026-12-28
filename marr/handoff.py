"""Exchange one private request per decision with a host that manages its own workers."""

from pathlib import Path
import time
from uuid import uuid4

from .chat import BadResponse, decode_reply
from .config import Exhausted
from .decisions import guidance
from .kernel import encode, require
from .observe import PRIVATE, atomic


class Handoff:
    """No model client or executable commands. Worker labels are host assertions."""

    def __init__(self, directory, timeout):
        self.directory = Path(directory) / PRIVATE / "handoff"
        self.timeout = timeout
        self.workers = {}

    def settings(self):
        return dict(trace="metadata", limits=dict(max_tokens=0, max_parallel=1))

    def ask(self, role, model, ctx):
        self.directory.mkdir(mode=0o700, exist_ok=True)
        request = uuid4().hex
        path = self.directory / request
        path.mkdir(mode=0o700)
        packet = dict(request=request, role=role, instruction=guidance(role, ctx), context=ctx)
        atomic(path / "request.json", encode(packet))
        atomic(self.directory / "pending.json", encode(dict(role=role, request=request)))
        response = path / "response.json"
        deadline = None if self.timeout is None else time.monotonic() + self.timeout
        try:
            while not response.exists():
                if deadline is not None and time.monotonic() >= deadline:
                    raise Exhausted("Host decision timed out. No provider fallback.")
                time.sleep(0.2)
            require(not response.is_symlink() and response.stat().st_size <= 520000, "Invalid host response")
            envelope = decode_reply(response.read_text(encoding="utf-8"))
            require(envelope.get("request") == request, "Host response does not match request")
            worker = envelope.get("worker")
            require(type(worker) is str and worker.strip() and len(worker) <= 120, "Missing host worker ID")
            worker = worker.strip()
            require(worker not in self.workers, "Dispatch each decision to a fresh isolated worker")
            require("reply" in envelope, "Missing worker decision")
            self.workers[worker] = role
            return envelope["reply"]
        except (BadResponse, ValueError) as exc:
            raise Exhausted(f"Host handoff failed. {exc}") from exc
        finally:
            (self.directory / "pending.json").unlink(missing_ok=True)
