"""Untrusted attachments are data. Never use an agent-supplied path or execute a file."""

import base64
from pathlib import Path
import re

from .config import Limits
from .kernel import require
from .proof import digest

# Old task reports still refer to attachments by their original producer.
OWNERS = {"researcher", "verifier", "hypothesizer", "director", "planner", "builder", "adversary", "reviewer"}
# These constants describe the historical format, including early format 5.
MAX_FILE = 256 * 1024
MAX_RUN = 16 * 1024 * 1024
MAX_FILES = 16
DEVICE = re.compile(r"(con|prn|aux|nul|com[1-9]|lpt[1-9])", re.I)


def filename(name):
    require(type(name) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}", name)
            and not name.endswith(".") and not DEVICE.fullmatch(name.split(".")[0]),
            "Expected a portable artifact filename without directories")
    return name


def relative(record):
    agent = record["agent"]
    require(type(agent) is str and re.fullmatch(r"[a-z]+-[1-9][0-9]*", agent)
            and agent.split("-")[0] in OWNERS, "Invalid attachment owner")
    return "artifacts/" + agent + "/" + filename(record["name"])


def inventory(nodes, limits, allowance):
    """Check names and authorized byte totals before reading any attachment or knowledge file."""
    if allowance is None:
        allowance = Limits.attachment_bytes
    require(type(allowance) is int and allowance >= 0, "Invalid local attachment allowance")
    historical = "attachment_bytes" not in limits
    limit = min(allowance, limits.get("attachment_bytes", MAX_RUN))
    sizes = {}
    total = 0
    for node in nodes.values():
        paths, counts = set(), {}
        for record in node["artifacts"]:
            path = relative(record).lower()
            require(path not in paths, "Duplicate artifact path")
            paths.add(path)
            owner = record["agent"]
            counts[owner] = counts.get(owner, 0) + 1
            size, key = record["size"], record["sha256"]
            require(type(size) is int and size >= 0 and type(key) is str
                    and re.fullmatch("[0-9a-f]{64}", key) and key in node["references"]
                    and sizes.setdefault(key, size) == size, "Invalid artifact record")
            if historical:
                require(size <= MAX_FILE and counts[owner] <= MAX_FILES, "Historical artifact quota exceeded")
            total += size
            require(total <= limit, "Artifact byte allowance exceeded")
    return sizes


class Attachments:
    """Stage a complete reply atomically. The task hierarchy is known after retries finish."""

    def __init__(self, limit=Limits.attachment_bytes, directory=None):
        require(type(limit) is int and limit >= 0, "Invalid attachment byte limit")
        self.limit = limit
        self.directory = None
        if directory is not None:
            require(isinstance(directory, (str, Path)) and str(directory).strip(), "Invalid attachment directory")
            path = Path(directory).absolute()
            require(path.resolve() == path and path.is_dir(), "Expected an authorized, unlinked attachment directory")
            self.directory = path
        self.files = {}
        self.total = 0

    def budget(self):
        return dict(remaining_bytes=self.limit - self.total, local_by_sha256=self.directory is not None)

    def local(self, key, remaining):
        from .watch import regular
        require(self.directory and type(key) is str and re.fullmatch("[0-9a-f]{64}", key),
                "Local attachments need an authorized directory and SHA-256")
        try:
            with regular(self.directory / key) as stream:
                size = stream.seek(0, 2)
                require(size <= remaining, "Artifact byte allowance exceeded")
                stream.seek(0)
                raw = stream.read(size + 1)
        except OSError as exc:
            raise ValueError("Missing or unsafe authorized attachment") from exc
        require(len(raw) == size and digest(raw) == key, "Local attachment digest mismatch")
        return raw

    def capture(self, node, agent, items):
        self.commit(node, self.stage(agent, items))

    def stage(self, agent, items):
        require(type(items) is list, "Invalid artifact list")
        staged, seen, records = {}, set(), []
        total = self.total
        for item in items:
            require(type(item) is dict and set(item) in ({"name", "text"}, {"name", "base64"}, {"name", "sha256"}),
                    "Supply a name and either text, base64 or an authorized SHA-256")
            name = filename(item["name"])
            require(name.lower() not in seen, "Duplicate artifact in one reply")
            seen.add(name.lower())
            remaining = self.limit - total
            if "sha256" in item:
                raw = self.local(item["sha256"], remaining)
            elif "text" in item:
                require(type(item["text"]) is str and len(item["text"]) <= remaining,
                        "Invalid or oversized text artifact")
                raw = item["text"].encode("utf-8")
            else:
                require(type(item["base64"]) is str and len(item["base64"]) <= 4 * ((remaining + 2) // 3),
                        "Invalid or oversized binary artifact")
                raw = base64.b64decode(item["base64"], validate=True)
            total += len(raw)
            require(total <= self.limit, f"Artifacts need {total} bytes of {self.limit} authorized")
            record = {"agent": agent, "name": name, "size": len(raw), "sha256": digest(raw)}
            staged[relative(record)] = raw
            records.append(record)
        return staged, records, total

    def commit(self, node, batch):
        staged, records, total = batch
        paths = {relative(a).lower() for a in node["artifacts"]}
        require(all(name.lower() not in paths for name in staged), "Duplicate artifact path")
        self.files.update(staged)
        self.total = total
        node["artifacts"].extend(records)
