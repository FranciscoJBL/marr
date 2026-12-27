"""Compare deterministic decision inputs on census tasks. Run with PYTHONPATH=<checkout>."""

import asyncio
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from test_dispatch import RANGE, Range
from test_peers import DATA, MAX, SPLIT, CensusSplit

from marr.decisions import guidance
from marr.engine import Research
from marr.kernel import encode
from marr.onboarding import resource
from marr.replay import replay
from marr.study import Researchers


class Count:
    offline = True

    def __init__(self, policy):
        self.policy = policy
        self.size = 0

    def ask(self, role, model, ctx):
        self.size += len(encode(ctx)) + len(guidance(role, ctx).encode())
        return self.policy.ask(role, model, ctx)


def measure(policy, source):
    agents = Count(policy)
    with TemporaryDirectory() as tmp:
        out = Path(tmp) / "run"
        engine = Research({"limits": {"max_parallel": 1}}, agents=agents, output=out)
        result = asyncio.run(engine.run(source))
        usage = result["usage"]
        checked = replay(source, out)
        return dict(calls=usage["subagents"], certificates=len(checked["certificates"]),
                    input_bytes=agents.size, hints=usage.get("peer_hints", 0),
                    links=usage.get("peer_links", 0), answer=checked["answer"])


def pairs(base):
    """Keep the original control usable against the baseline checkout."""
    from marr.comparison import compare
    from marr.memory import catalog

    def run(name, question=SPLIT, link=True, **options):
        engine = Research({"limits": {"max_parallel": 1}}, agents=CensusSplit(link), output=base / name, **options)
        result = asyncio.run(engine.run(question))
        replay(question, base / name)
        return result["usage"]

    setup = run("maximum", dict(MAX, data=DATA))
    print(encode(dict(case="prepare maximum", calls=setup["subagents"], input_bytes=setup["decision_bytes"])))
    run("off", peer_hints=False)
    run("on")
    run("ignored", link=False)
    for prior, case in [("maximum", "part"), ("on", "whole")]:
        manifest = base / (prior + ".json")
        catalog([base / prior], manifest)
        run(case, memory=manifest)
    for left, right in [("off", "on"), ("off", "ignored"), ("on", "part"), ("on", "whole")]:
        report = compare(base / left, base / right, base / ("compare-" + right))
        print(encode(dict(before=left, after=right, comparison=report["comparison"],
                          costs=[report[k]["cost"] for k in ("before", "after")])))


if __name__ == "__main__":
    if sys.argv[1:] == ["--pairs"]:
        with TemporaryDirectory() as directory:
            pairs(Path(directory))
        raise SystemExit(0)
    independent = Range()
    independent.reviewed.set()  # Disable the concurrency probe for serial input accounting.
    path = resource("census")
    for name, policy, source in [
        ("direct", Researchers(path), json.loads((path / "problem.json").read_text(encoding="utf-8"))),
        ("independent", independent, RANGE),
        ("reworded", CensusSplit(), SPLIT),
        ("ignore", CensusSplit(link=False), SPLIT),
    ]:
        print(encode(dict(case=name, **measure(policy, source))))
