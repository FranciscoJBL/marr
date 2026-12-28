"""Regression checks at the boundaries between rounds, adapters and archives."""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from marr.config import Exhausted
from marr.coordination import Knowledge, fingerprint
from marr.engine import Research
from marr.evidence import sources
from marr.kernel import Invalid, encode
from marr.reflection import reflect, costs
from marr.replay import replay
from test_v1 import Factorization, PRIME, DIVISOR


FLOOR = dict(problem="What is the integer square root?", success="Find the greatest integer whose square is at most n.",
             data={"n": 20}, contract=dict(kind="python", format="Integer",
                                         predicate="0 <= answer and answer*answer <= data['n']"))


class Floor:
    offline = True

    def __init__(self, pause=False):
        self.pause = pause

    def ask(self, role, model, ctx):
        if role == "verifier":
            if self.pause:
                raise Exhausted("Review deferred")
            n = ctx["goal"]["data"]["n"]
            a = ctx["candidate"]["answer"]
            return dict(accept=a*a <= n < (a+1)**2, reason="Check consecutive squares.")
        if "repair" in ctx:
            raise Exhausted(ctx["repair"])
        return dict(answer=4, evidence="16 <= 20 < 25")


class Search:
    offline = True

    def ask(self, role, model, ctx):
        if not ctx["web"]["remaining"]:
            raise Exhausted("Stop after one search")
        return dict(search="new" if ctx["web"]["results"] else "old")


class Integrity(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        k = Knowledge()
        k.record(dict(id="R", level=0, goal=FLOOR), 3, "3 is too small")
        self.rows = list(k.negatives.values())
        self.cases = self.base / "cases.json"
        self.cases.write_text(encode(self.rows))

    def test_resume_checks_new_regressions_before_review(self):
        first = self.base / "first"
        a = asyncio.run(Research(agents=Floor(True), output=first).run(FLOOR))
        self.assertEqual(a["root"]["next"], "verifying")
        for path in (first, None):
            r = asyncio.run(Research(agents=Floor(), resume=path, regressions=[self.cases]).run(FLOOR))
            self.assertEqual(r["status"], "paused")
            self.assertIn("counterexample", r["root"]["reason"])

    def test_replay_does_not_accept_unresolved_counterexample(self):
        dest = self.base / "study"
        r = asyncio.run(Research(agents=Floor(), output=dest).run(FLOOR))
        r["regressions"] = self.rows
        r.pop("digest")
        r["digest"] = fingerprint(r)
        (dest / "report.json").write_text(encode(r))
        (dest / "regressions.json").write_text(encode(self.rows))
        with self.assertRaisesRegex(Invalid, "counterexample"):
            replay(FLOOR, dest)

    def test_subscription_calls_are_measured_exactly_once(self):
        def send(body):
            ctx = json.loads(body["messages"][1]["content"])
            role = "verifier" if "phase" in ctx else "researcher"
            reply = Factorization().ask(role, body["model"], ctx)
            if ctx.get("stage") == "design":
                reply = dict(hypothesis="A proper divisor exists", falsifier="No divisor", scope="Integers", contract=DIVISOR)
            if role == "verifier":
                reply["negative_control"] = not ctx["candidate"]["answer"]
            return dict(text=encode(reply), usage=dict(prompt_tokens=50, completion_tokens=25))

        for provider in ("codex", "claude"):
            dest = self.base / provider
            engine = Research(dict(backend="plan", models=[provider], limits={"max_tokens": 32000},
                                   plan_budget={"tokens_only": True}), output=dest)
            engine.round.agents.admit = lambda model: None
            engine.round.agents.send = send
            r = asyncio.run(engine.run(PRIME))
            self.assertIsNone(reflect([dest])["sources"][0]["excluded"])
            self.assertEqual(costs(r)["tokens"], 225)
            r["usage"]["api_calls"] = 2
            self.assertIsNone(costs(r))

    def test_clock_is_not_run_identity(self):
        with patch("marr.engine.time", SimpleNamespace(monotonic=lambda: 1.0)):
            paths = [self.base / str(i) for i in range(2)]
            for path in paths:
                asyncio.run(Research(agents=Floor(), output=path).run(FLOOR))
        self.assertEqual(len(reflect(paths + paths)["sources"]), 2)

    def test_search_ids_survive_a_new_allowance(self):
        def fetch(query, number):
            row = {"DOI": "10.5555/" + query, "title": [query], "publisher": "Publisher"}
            return {"items": sources("crossref", {"message": {"items": [row]}}, number)}

        for name, source in (("a", None), ("b", self.base / "a")):
            engine = Research({"web": {"provider": "crossref", "max_searches": 1}},
                              agents=Search(), output=self.base / name, resume=source)
            engine.web.fetch = fetch
            r = asyncio.run(engine.run(PRIME))
            self.assertEqual(r["usage"]["web_searches"], 1)
        ids = [i["id"] for group in r["root"]["searches"] for i in group["items"]]
        self.assertEqual(len(set(ids)), 2)

    def test_claim_and_prediction_use_the_same_boolean_encoding(self):
        class Predict(Factorization):
            def ask(self, role, model, ctx):
                reply = super().ask(role, model, ctx)
                if role == "researcher":
                    reply.update(hypothesis="Composite", check="answer == 0")
                return reply
        r = asyncio.run(Research(agents=Predict()).run(PRIME))
        self.assertIs(r["root"]["answer"], False)
        self.assertEqual(r["root"]["hypotheses"][0]["outcome"], "test_passed")
