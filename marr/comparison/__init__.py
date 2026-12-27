"""Ask MARR a bounded question about its own recorded decisions, entirely offline."""

import asyncio
import json
from pathlib import Path

from ..coordination import fingerprint
from ..engine import Research
from ..kernel import encode, require
from ..replay import checked_findings, replay
from ..study import Researchers


CHECK = """
answer == (
    'inconclusive' if data['before']['status'] != 'solved' or data['after']['status'] != 'solved'
      or data['before']['scope'] != data['after']['scope']
      or min(data['before']['cost']) < 0 or min(data['after']['cost']) < 0
    else 'equal' if all(data['before']['cost'][i] == data['after']['cost'][i] for i in range(4))
    else 'lower' if all(data['after']['cost'][i] <= data['before']['cost'][i] for i in range(4))
    else 'higher' if all(data['after']['cost'][i] >= data['before']['cost'][i] for i in range(4))
    else 'mixed')
""".strip()


def measurement(record):
    """Charge every funding round. A missing measurement stays unknown."""
    rounds = [*record["previous"], record]
    require(len(rounds) == record["round"], "Incomplete round history")
    history = [r["usage"] for r in rounds]

    def total(field):
        values = [u.get(field) for u in history]
        return sum(values) if all(type(v) is int and v >= 0 for v in values) else -1

    for u in history:
        calls = u.get("local_calls", u["calls"])
        require(len(calls) == u["subagents"], "Inconsistent decision count")
        if "decision_bytes" in u:
            require(u["decision_bytes"] == sum(c["decision_bytes"] for c in calls), "Inconsistent input size")
        if u["total_tokens"] is not None:
            require(u["total_tokens"] == sum(c["total_tokens"] for c in u["calls"]), "Inconsistent token total")

    root = record["root"]
    assumptions = sorted({s for n in record["problems"].values() if n["status"] == "solved"
                          for s in n["candidate"]["assumptions"]})
    profiles = sorted({fingerprint({k: v for k, v in r["settings"].items() if k != "peer_hints"})
                       for r in rounds})
    scope = dict(contract=fingerprint(root.get("contract")), answer=fingerprint(root.get("answer")),
                 assumptions=fingerprint(assumptions), settings=fingerprint(profiles))
    cost = [total(k) for k in ("subagents", "decision_bytes", "total_tokens", "web_searches")]
    if any(u["unconfirmed_reservation"] or any(not c.get("total_tokens") for c in u["calls"]) for u in history):
        cost[2] = -1
    return dict(run=fingerprint(record), status=record["status"], scope=scope, rounds=len(rounds), cost=cost,
                hints=total("peer_hints"), links=total("peer_links"), imports=len(set(record["imports"])))


def compare(before, after, out):
    left, right = (checked_findings(p, current=True)[0] for p in (before, after))
    require(encode(left["root"]["goal"]) == encode(right["root"]["goal"]), "Compare the same initial question")
    data = dict(question=fingerprint(left["root"]["goal"]), before=measurement(left), after=measurement(right),
                units=["role calls", "decision input bytes", "reported tokens", "web searches"])
    goal = dict(problem="How did recorded resource use change for the same reviewed answer?",
                success="Compare after against before in all four units. Report lower or higher for a strict "
                        "change in at least one unit with none moving the other way, equal for a tie, mixed for "
                        "a tradeoff. Report inconclusive for unfinished work, different scope or missing costs (-1).",
                data=data, contract=dict(kind="python", format="One comparison label", predicate=CHECK))
    agents = Researchers(Path(__file__).parent)
    result = asyncio.run(Research(agents.settings(), agents=agents, output=out).run(goal))
    require(result["status"] == "solved", "Comparison failed. Inspect the study record.")
    verdict = replay(goal, out)["answer"]
    (out / "problem.json").write_text(encode(goal), encoding="utf-8")
    ref = result["root"]["candidate"]["evidence"]
    details = json.loads((out / "knowledge" / ref).read_bytes())
    return dict(comparison=verdict, evidence=details, **data, report=str(out / "report.html"))
