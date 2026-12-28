"""Publish a complete private generation before dispatch, then retire its predecessor."""

from contextlib import contextmanager
from copy import deepcopy
import errno
import os
from pathlib import Path
import shutil

from . import archive
from .coordination import fingerprint
from .kernel import require
from .observe import PRIVATE, atomic


def _lock(stream, *, writer):
    if os.name == "nt":
        import msvcrt
        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK if writer else msvcrt.LK_NBRLCK, 1)
    else:
        import fcntl
        mode = fcntl.LOCK_EX if writer else fcntl.LOCK_SH
        fcntl.flock(stream, mode | fcntl.LOCK_NB)


@contextmanager
def writing(directory):
    """The OS releases the lock on exit, including an abrupt process death."""
    if directory is None:
        yield
        return
    with (Path(directory) / PRIVATE / "writer.lock").open("xb") as stream:
        stream.write(b"1")
        stream.flush()
        _lock(stream, writer=True)
        yield


def active(directory):
    path = Path(directory)
    if (path / "report.json").exists():
        return False
    lock = path / PRIVATE / "writer.lock"
    require(not lock.parent.is_symlink() and not lock.is_symlink(), "Linked writer lock")
    if not lock.exists():
        return False
    require(lock.is_file(), "Invalid writer lock")
    with lock.open("rb") as stream:
        try:
            _lock(stream, writer=False)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN):
                return True
            raise
    return False


def source(directory):
    """Never fall back from a present but corrupt final report to an older generation."""
    path = Path(directory)
    final = path / "report.json"
    require(not final.is_symlink(), "Linked run report")
    if final.exists():
        return path
    require(not active(path), "Run is still active. Wait before resuming.")
    base = path / PRIVATE / "checkpoints"
    pointer = base / "latest"
    require(not any(p.is_symlink() for p in (base.parent, base, pointer)), "Linked checkpoint")
    name = pointer.read_text(encoding="utf-8")
    require(name in ("0", "1"), "Invalid checkpoint pointer")
    folder = base / name
    require(not folder.is_symlink() and not (folder / "report.json").is_symlink(), "Linked checkpoint")
    return folder


def link_or_copy(src, dest):
    try:
        os.link(src, dest)
    except OSError:
        shutil.copyfile(src, dest)


class Snapshots:
    def __init__(self, directory):
        self.base = directory / PRIVATE / "checkpoints"
        self.base.mkdir(mode=0o700)
        self.current = None

    def publish(self, engine, pending):
        # Only synchronous state transitions run on this loop. A task awaiting a
        # provider still has its pre-decision context and may need a fresh dispatch.
        record = deepcopy(archive.record(engine))
        for node in record["problems"].values():
            if node["status"] not in archive.TERMINAL:
                node.update(next=node["status"], status="paused")
        record.update(status="paused", interrupted=sorted(pending), stop_codes=["interrupted"])
        usage = record["usage"]
        if engine.round.remote:
            record["stop_codes"].append("unreconciled_usage")
            # The caller cannot know how much an interrupted dispatch ultimately cost.
            usage.update(total_tokens=None, cost_usd=None, blocked=True,
                         unconfirmed_reservation=usage["unconfirmed_reservation"] + engine.round.ledger.reserved,
                         subagents=len(usage["calls"]),
                         decision_bytes=sum(c["decision_bytes"] for c in usage["calls"]))
            if "subscription" in usage:
                usage["subscription"]["points"] = None
        del record["digest"]
        record["digest"] = fingerprint(record)

        target = self.base / ("1" if self.current == self.base / "0" else "0")
        target.mkdir(mode=0o700)
        for name in ("proofs", "tasks", "knowledge"):
            (target / name).mkdir()
        for node in record["problems"].values():
            for attempt in node["attempts"]:
                name = attempt["file"]
                link_or_copy(engine.out / name, target / name)
        for ref, data in engine.blobs.items():
            dest = target / "knowledge" / ref
            if self.current and (self.current / "knowledge" / ref).is_file():
                link_or_copy(self.current / "knowledge" / ref, dest)
            else:
                dest.write_bytes(data)
        archive.write(record, target, engine.blobs, linked=link_or_copy)
        atomic(self.base / "latest", target.name)
        if self.current:
            shutil.rmtree(self.current)
        self.current = target

    def close(self):
        # A complete final archive has replaced the temporary working set.
        shutil.rmtree(self.base)
