"""Rebuild the worklist from a checked archive under fresh authorization."""

from .replay import read_report
from . import archive
from .checkpoints import source as resume_source
from .decisions import signature
from .kernel import encode, require
from .regressions import check_accepted


def restore(engine, source):
    path = resume_source(engine.resume)
    old = read_report(path)
    require(old["version"] == 5 and old["status"] in ("paused", "dead_end")
            and encode(old["root"]["goal"]) == encode(source), "Resume needs the same unfinished problem")
    engine.blobs, proofs = archive.inspect(old, path, attachment_bytes=engine.attachments.limit)
    engine.nodes = old["problems"]
    engine.serial = old["serial"]
    engine.web.offset = sum(r["usage"].get("web_searches", 0) for r in [*old["previous"], old])
    engine.web.round = len(old["previous"]) + 2
    engine.knowledge.imports.extend(old.get("imports", []))
    engine.previous = [*old["previous"], {"digest": old["digest"], "usage": old["usage"],
                                         "status": old["status"], "settings": old["settings"]}]
    if "interrupted" in old:
        engine.previous[-1]["interrupted"] = old["interrupted"]
    if "stop_codes" in old:
        engine.previous[-1]["stop_codes"] = old["stop_codes"]
    for case in old["regressions"]:
        engine.knowledge.negatives.setdefault(case["id"], case)
    for key, n in sorted(engine.nodes.items(), key=lambda kv: kv[1]["depth"]):
        if "dependency_order" in n:
            n["dependencies"] = {k: n["dependencies"][k] for k in n["dependency_order"]}
        engine.ids[signature(n)] = key
        engine.peers.add(n)
        if n["status"] == "paused":
            n["status"] = n.pop("next")
        elif n["status"] == "dead_end" and key == "R":
            n.update(status="investigating", needs_revision=True)
        cases = engine.knowledge.cases(n)
        if cases and n["status"] == "solved":
            check_accepted(n, cases, engine.blobs, engine.cfg["limits"]["verify_seconds"])
        if n["status"] == "verifying" and (cases or n.get("disputes")):
            # A review in flight cannot carry an earlier funding round's waivers.
            n.pop("extra", None)
            n.update(status="investigating", disputes=[])
        if key == "R":
            engine.remember(n, "resume", "New round authorized. Previous findings retained.")
        engine.attachments.total += sum(a["size"] for a in n["artifacts"])
        engine.publish(n)
    if engine.out:
        for name in proofs:
            (engine.out / name).write_bytes((path / name).read_bytes())
