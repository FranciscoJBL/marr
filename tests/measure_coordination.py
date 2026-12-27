"""Compare deterministic decision inputs on census tasks. Run with PYTHONPATH=<checkout>."""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from test_dispatch import RANGE, Range
from test_peers import SPLIT, CensusSplit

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


if __name__ == "__main__":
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
