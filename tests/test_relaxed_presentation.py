"""Readability is independent of certification and wording of the question."""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from marr.config import Exhausted
from marr.engine import Research
from marr.observe import snapshot
from marr.proof import digest
from marr.solution import describe, explanation
from test_relaxed_roles import Counter, GOAL


class Reading(unittest.TestCase):
    def test_unverified_answer_has_an_explicit_local_view_only(self):
        class Stop(Counter):
            def ask(self, role, model, ctx):
                if role == "verifier":
                    raise Exhausted("Awaiting independent review")
                return super().ask(role, model, ctx)

        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "result"
            record = asyncio.run(Research(agents=Stop(), output=out).run(GOAL))
            self.assertEqual(record["status"], "paused")
            root = snapshot(record)["nodes"]["R"]
            self.assertTrue(root["pending_candidate"])
            self.assertNotIn("answer", root)
            self.assertIn("Unverified candidate", (out / "report.html").read_text())
            self.assertFalse((out / "solution.pdf").exists())

    def test_explanatory_fields_are_optional_inert_and_hash_checked(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "knowledge"
            root.mkdir()
            raw = b'{"explanation":{"summary":"Two values","eli5":"Count pairs","analysis":"PRIVATE"}}'
            key = digest(raw)
            (root / key).write_bytes(raw)
            node = dict(candidate=dict(evidence=key))
            self.assertEqual(explanation(node, tmp), dict(summary="Two values", eli5="Count pairs"))
            (root / key).write_bytes(b'{"summary":"changed"}')
            self.assertEqual(explanation(node, tmp), {})

    def test_structural_charts_and_checked_attribution(self):
        jobs = [[[0, 1]] for _ in range(100)]
        goal = dict(problem="¿Hay un horario factible?", data=dict(jobs=jobs, deadline=103), success="Factible")
        brief = describe(goal, [[i] for i in range(100)], [], None)
        self.assertEqual(len(brief["chart"][2]), 100)
        self.assertNotIn("chart", describe(goal, [[0]] * 100, [], None))
        children = [dict(id="P1", status="solved", answer=9), dict(id="P2", status="solved", answer=5)]
        text = describe(goal, 5, children, None)["eli5"]
        self.assertIn("P2", text)
        self.assertNotIn("P1", text)
