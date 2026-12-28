"""Exchange one private request per decision with a host that manages its own workers."""

from pathlib import Path
import time
from uuid import uuid4

from .chat import BadResponse, decode_reply
from .config import Exhausted, Limits
from .decisions import guidance
from .kernel import encode, require
from .observe import PRIVATE, atomic
from .watch import regular


class Handoff:
    """No model client or executable commands. Worker labels are host assertions."""

    def __init__(self, directory, timeout, *, verify_worker=None):
        self.directory = Path(directory) / PRIVATE / "handoff"
        self.timeout = timeout
        self.workers = {}
        self.previous = {}
        self.verify_worker = verify_worker
        self.response_bytes = Limits.response_bytes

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
                    raise Exhausted("Host decision timed out. No provider fallback.", "host_interrupted")
                time.sleep(0.2)
            with regular(response.absolute()) as stream:
                raw = stream.read(self.response_bytes + 1)
            require(len(raw) <= self.response_bytes, "Host response exceeds the authorized response_bytes")
            envelope = decode_reply(raw.decode("utf-8"))
            require(envelope.get("request") == request, "Host response does not match request")
            worker = envelope.get("worker")
            require(type(worker) is str and worker.strip(), "Missing host worker ID")
            worker = worker.strip()
            if self.verify_worker is not None:
                require(self.verify_worker(worker, request, envelope) is True, "Unverified host worker")
            scope = (role, ctx.get("id"), ctx.get("stage"), ctx.get("phase"))
            continuing = "repair" in ctx or "resource" in ctx or "formats" in ctx
            require(worker not in self.workers or (
                    continuing and self.previous.get(scope) == worker and self.workers[worker] == scope),
                    "Dispatch each new responsibility to a fresh isolated worker")
            require("reply" in envelope, "Missing worker decision")
            self.workers[worker] = scope
            self.previous[scope] = worker
            return envelope["reply"]
        except OSError as exc:
            raise Exhausted("Unsafe or unreadable host response", "host_interrupted") from exc
        except (BadResponse, ValueError) as exc:
            raise Exhausted(f"Host handoff failed. {exc}", "host_interrupted") from exc
        finally:
            (self.directory / "pending.json").unlink(missing_ok=True)
