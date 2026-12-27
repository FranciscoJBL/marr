"""A shared regional maximum can release two calculations before a separate minimum."""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from marr.engine import Research
from marr.replay import replay
from test_peers import DATA, MAX, REST


LOW = dict(problem="Smallest count", success="Smallest count in persons.",
           contract=dict(kind="python", format="Persons", predicate="answer == min(data['n'])"))
DELTA = dict(problem="Regional range", success="Largest minus smallest.",
             contract=dict(kind="python", format="Persons", predicate="answer == max(data['n']) - min(data['n'])"))
DOUBLE = dict(problem="Twice the largest count", success="Report twice the maximum.",
              contract=dict(kind="python", format="Persons", predicate="answer == 2 * max(data['n'])"))
QUESTION = dict(problem="Compute three regional statistics.", success="Range, remainder and double maximum.",
                data=DATA, contract=dict(kind="python", format="Three counts", predicate=(
                    "len(answer) == 3 and answer[0] == max(data['n']) - min(data['n']) and "
                    "answer[1] == sum(data['n']) - max(data['n']) and answer[2] == 2 * max(data['n'])")))


class Statistics:
    offline = True

    def __init__(self, read_max=False):
        self.read_max = read_max

    def ask(self, role, model, ctx):
        ns = ctx["goal"]["data"]["n"]
        name = ctx["goal"]["problem"]
        deps = ctx["dependencies"]
        if role == "verifier":
            ordered = sorted(ns)
            a, b = ordered[0], ordered[-1]
            stats = [b-a, sum(ordered[:-1]), b+b]
            values = [*stats, a, b, stats]
            keys = [DELTA, REST, DOUBLE, LOW, MAX, QUESTION]
            expected = dict(zip((k["problem"] for k in keys), values))[name]
            return dict(accept=ctx["candidate"]["answer"] == expected, reason="Recomputed by sorting all counts.")
        if not deps:
            needed = {QUESTION["problem"]: [DELTA, REST, DOUBLE], DELTA["problem"]: [LOW, MAX],
                      DOUBLE["problem"]: [MAX], REST["problem"]: [MAX]}.get(name)
            if needed:
                return dict(need=[dict(node, why="Compute the requested statistic.") for node in needed])
            if self.read_max and name == MAX["problem"] and "resource" not in ctx:
                return dict(read="tree")
            value = (min if name == LOW["problem"] else max)(ns)
            return dict(answer=value, evidence={"index": ns.index(value)})
        parts = [d["answer"] for d in deps]
        if name == QUESTION["problem"]:
            result = parts
        elif name == DELTA["problem"]:
            result = parts[1] - parts[0]
        elif name == REST["problem"]:
            result = sum(ns) - parts[0]
        else:
            result = parts[0] * 2
        return dict(answer=result, evidence=parts)


class Priority(unittest.TestCase):
    def order(self, read=False):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            run = Research(dict(limits=dict(max_parallel=1)), agents=Statistics(read), output=out)
            result = asyncio.run(run.run(QUESTION))
            self.assertEqual(result["status"], "solved")
            self.assertEqual(result["root"]["answer"], replay(QUESTION, out)["answer"])
            return [result["problems"][c["task"]]["goal"]["problem"] for c in result["usage"]["local_calls"]]

    def test_last_blocker_goes_first_and_review_retains_priority(self):
        decisions = self.order()
        self.assertEqual(decisions[4:7], [MAX["problem"], MAX["problem"], LOW["problem"]])

    def test_waiting_leaf_overtakes_a_repeated_shared_request(self):
        decisions = self.order(read=True)
        self.assertEqual(decisions[4:7], [MAX["problem"], LOW["problem"], LOW["problem"]])
