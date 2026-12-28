"""Use synchronization, not speed thresholds, to test overlap and budget settlement."""

import asyncio
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest

from marr.config import Exhausted
from marr.engine import Research
from marr.kernel import encode
from marr.onboarding import resource
from marr.replay import checked_findings, replay


DATA = json.loads((resource("census") / "problem.json").read_text())["data"]
RANGE = dict(problem="What is the population range?", success="Largest count minus smallest.", data=DATA)
EXTREMES = {"Largest count": "max", "Smallest count": "min"}


class Range:
    offline = True

    def __init__(self):
        self.reviewed = threading.Event()

    def ask(self, role, model, ctx):
        values = ctx["goal"]["data"]["n"]
        problem = ctx["goal"]["problem"]
        if role == "verifier":
            ordered = sorted(values)
            if problem == "Largest count":
                self.reviewed.set()
            expected = {"Largest count": ordered[-1], "Smallest count": ordered[0]}
            result = expected.get(problem, ordered[-1] - ordered[0])
            return dict(accept=result == ctx["candidate"]["answer"], reason="Compared with sorted endpoints.")
        if problem in EXTREMES:
            if problem == "Smallest count" and not self.reviewed.wait(5):
                raise RuntimeError("A batch barrier prevented review of a ready sibling")
            op = EXTREMES[problem]
            value = (min if op == "min" else max)(values)
            rule = dict(kind="python", format="Population", predicate=f"answer == {op}(data['n'])")
            return dict(answer=value, evidence={"region_index": values.index(value)}, contract=rule)
        if not ctx["dependencies"]:
            return dict(need=[dict(problem=k, success="Give the exact count.", why="Endpoint for range.")
                              for k in EXTREMES])
        hi, lo = [d["answer"] for d in ctx["dependencies"]]
        rule = dict(kind="python", format="Population difference",
                    predicate="answer == max(data['n']) - min(data['n'])")
        return dict(answer=hi-lo, evidence=[hi, lo], contract=rule)


def design(ctx):
    name = ctx["goal"]["problem"]
    expr = f"{EXTREMES[name]}(data['n'])" if name in EXTREMES else "max(data['n']) - min(data['n'])"
    return dict(hypothesis="The statistic agrees", falsifier="Incorrect count", scope="Supplied regions",
                contract=dict(kind="python", format="Population" if name in EXTREMES else "Population difference",
                              predicate="answer == " + expr))


class Dispatch(unittest.TestCase):
    def test_review_overlaps_slow_research_with_two_slots(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "overlap"
            engine = Research({"limits": {"max_agents": 3, "max_parallel": 2}}, agents=Range(), output=out)
            r = asyncio.run(engine.run(RANGE))
            self.assertEqual(r["status"], "solved")
            self.assertEqual(replay(RANGE, out)["answer"], max(DATA["n"]) - min(DATA["n"]))
            self.assertEqual(r["usage"]["agents"], 3)
            self.assertEqual(r["usage"]["peer_hints"], 0)
            self.assertEqual(Counter(t["role"] for t in r["usage"]["local_calls"]), Counter(researcher=4, verifier=3))

    def test_stop_drains_started_work_without_starting_review(self):
        started = threading.Barrier(2, timeout=5)

        class Stop(Range):
            def ask(self, role, model, ctx):
                if ctx["id"] != "R":
                    started.wait()
                    if ctx["goal"]["problem"] == "Smallest count":
                        raise Exhausted("Stop this round")
                return super().ask(role, model, ctx)

        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "partial"
            r = asyncio.run(Research(agents=Stop(), output=out).run(RANGE))
            self.assertEqual(r["status"], "paused")
            self.assertEqual(r["problems"]["P1"]["next"], "verifying")
            self.assertEqual(r["problems"]["P2"]["next"], "investigating")
            self.assertEqual(r["usage"]["subagents"], 3)
            checked_findings(out)
            resumed = asyncio.run(Research(agents=Range(), resume=out).run(RANGE))
            self.assertEqual(resumed["status"], "solved")
            self.assertEqual(resumed["usage"]["subagents"], 5)

    def test_shortage_from_a_live_reservation_retries_after_settlement(self):
        # Only the transport is local. Use the real chat prompt, envelope, meter and parser.
        agents = Range()
        agents.reviewed.set()
        engine = Research(dict(backend="chat", models=["local"], endpoint="http://localhost/",
                               limits={"max_tokens": 4600, "max_output_tokens": 1024, "max_parallel": 2}))
        def compute(body):
            ctx = json.loads(body["messages"][1]["content"])
            role = "verifier" if "phase" in ctx else "researcher"
            reply = design(ctx) if ctx.get("stage") == "design" else agents.ask(role, body["model"], ctx)
            if role == "verifier":
                reply["negative_control"] = ctx["candidate"]["answer"] + 1
            return {"usage": {"prompt_tokens": 41, "completion_tokens": 19},
                    "choices": [{"message": {"content": encode(reply)}}]}

        engine.round.agents.send = compute
        r = asyncio.run(engine.run(RANGE))
        self.assertEqual(r["status"], "solved", r["root"].get("reason"))
        u = r["usage"]
        self.assertEqual(u["api_calls"], 10)
        self.assertGreater(sum(c["reserved"] for c in u["calls"][1:3]), u["max_tokens"])
        self.assertEqual(u["total_tokens"], 600)
        self.assertEqual(engine.round.ledger.reserved, 0)

    def test_missing_usage_closes_admission_and_keeps_the_paid_result(self):
        agents = Range()
        agents.reviewed.set()
        engine = Research(dict(backend="chat", models=["local"], endpoint="http://localhost/",
                               limits={"max_tokens": 4600, "max_output_tokens": 1024, "max_parallel": 2}))
        sent = []

        def compute(body):
            ctx = json.loads(body["messages"][1]["content"])
            sent.append(ctx["id"])
            reply = design(ctx) if ctx.get("stage") == "design" else agents.ask("researcher", body["model"], ctx)
            usage = {"prompt_tokens": 41, "completion_tokens": 19} if ctx["id"] == "R" else None
            return {"usage": usage, "choices": [{"message": {"content": encode(reply)}}]}

        engine.round.agents.send = compute
        r = asyncio.run(engine.run(RANGE))
        self.assertEqual(sent, ["R", "R", "P1"])
        self.assertEqual(r["status"], "paused")
        self.assertEqual(r["problems"]["P1"]["next"], "investigating")
        self.assertIn("contract", r["problems"]["P1"])
        self.assertEqual(r["problems"]["P2"]["next"], "investigating")
        self.assertTrue(r["usage"]["blocked"])
        self.assertIsNone(r["usage"]["total_tokens"])
        self.assertEqual(engine.round.ledger.reserved, 0)
