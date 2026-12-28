"""The readable solution is a view over public evidence, never an input to replay."""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from marr.engine import Research
from marr.kernel import Invalid
from marr.onboarding import resource
from marr.proof import digest
from marr.replay import checked_findings
from marr.solution import answer_text, render, schedule
from marr.study import Census


class Sum:
    offline = True

    def ask(self, role, model, ctx):
        values = ctx["goal"]["data"]["values"]
        if role == "researcher":
            return dict(answer=sum(values), evidence={
                "summary": "Daily totals combined </p><script>alert(1)</script>",
                "method": "Add the daily counts. (A + B) \\ total",
                "eli5": "Put the piles together and count them. Bogotá 東京 Ελληνικά Київ π ≥ 3",
                "thinking": "PRIVATE", "api_key": "PRIVATE",
            }, assumptions=["No double counting."])
        first, second = values
        return dict(accept=ctx["candidate"]["answer"] - first == second, reason="Checked by subtraction.")


class Solution(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name) / "study"

    def total(self):
        agents = Sum()
        settings = dict(roles={"researcher": "add", "verifier": "subtract"},
                        models=["add", "subtract"], limits={"max_tokens": 0})
        goal = dict(problem="How many units were produced over both days?", success="Give the total.",
                    data={"values": [3, 5]}, contract=dict(kind="python", format="Integer total",
                                                          predicate="answer == sum(data['values'])"))
        result = asyncio.run(Research(settings, agents=agents, output=self.out).run(goal))
        self.assertEqual(result["status"], "solved")
        return result

    def test_static_and_served_views_match_and_preserve_the_answer(self):
        agents = Census(resource("census"))
        problem = json.loads((resource("census") / "problem.json").read_text(encoding="utf-8"))
        asyncio.run(Research(agents.settings(), agents=agents, output=self.out).run(problem))
        record = json.loads((self.out / "report.json").read_text(encoding="utf-8"))
        report = (self.out / "report.html").read_text(encoding="utf-8")
        for name in ("solution.html", "solution.pdf"):
            self.assertIn(f'href="{name}"', report)
            body = (self.out / name).read_bytes()
            self.assertEqual(body, render(record, name, self.out))
            self.assertIn(b"56,578", body)
            self.assertIn(b"65,536", body)
            self.assertIn(b"ELI5", body)
            self.assertIn(b"test passed", body)
            self.assertIn(record["digest"].encode(), body)
        html = (self.out / "solution.html").read_text(encoding="utf-8")
        for key in ("executive", "eli5", "method", "answer"):
            self.assertIn(f'id="{key}"', html)
        self.assertIn("Metropolitana de Santiago and Valparaíso", html)
        self.assertEqual(json.loads(answer_text(record["root"]["answer"])), record["root"]["answer"])
        checked_findings(self.out)

    def test_public_explanations_are_inert_and_optional(self):
        result = self.total()
        html = render(result, "solution.html", self.out).decode()
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>", html)
        self.assertNotIn("PRIVATE", html)
        self.assertIn("Put the piles together", html)
        self.assertIn("No double counting.", html)
        self.assertIn("Checked by subtraction.", html)
        evidence = self.out / "knowledge" / result["root"]["candidate"]["evidence"]
        original = evidence.with_suffix(".old")
        evidence.rename(original)
        evidence.symlink_to(original)
        self.assertNotIn(b"Put the piles", render(result, "solution.html", self.out))
        evidence.unlink()
        evidence.write_text('{"summary":"TAMPERED"}', encoding="utf-8")
        self.assertNotIn(b"TAMPERED", render(result, "solution.html", self.out))
        self.assertIn(b"The answer is 8.", render(result, "solution.html", self.out))

    def test_pdf_cross_references_and_literal_escaping(self):
        result = self.total()
        data = render(result, "solution.pdf", self.out)
        self.assertTrue(data.startswith(b"%PDF-1.4"))
        self.assertTrue(data.endswith(b"%%EOF\n"))
        self.assertIn(rb"\(A + B\) \\ total", data)
        self.assertNotIn(b"PRIVATE", data)
        self.assertIn("Bogotá".encode("cp1252"), data)
        self.assertIn(b"/BaseFont /DejaVuSans", data)
        self.assertIn(b"/ToUnicode", data)
        self.assertNotIn(rb"\\u03c0", data)
        self.assertIn(rb"\\u6771\\u4eac", data)
        start = int(data.splitlines()[-2])
        table = data[start:].splitlines()
        self.assertEqual(table[0], b"xref")
        count = int(table[1].split()[1])
        for number, line in enumerate(table[3:2+count], 1):
            offset = int(line.split()[0])
            self.assertTrue(data[offset:].startswith(f"{number} 0 obj\n".encode()))

    def test_schedule_chart_requires_disjoint_intervals(self):
        data = {"jobs": [[[0, 4]], [[0, 3]]], "deadline": 8}
        times = [[0], [4]]
        brief = schedule(data, times, [], None)
        self.assertEqual(brief["metrics"], [("Last finish", 7), ("Deadline", 8), ("Time left", 1)])
        self.assertEqual(json.loads(answer_text(times)), times)
        self.assertIsNone(schedule(data, [[0], [3]], [], None))
        self.assertIsNone(schedule(data, [[0], [6]], [], None))
        self.assertIsNone(schedule(data, [[0], ["4"]], [], None))

    def test_schedule_only_attributes_a_search_that_matches_every_finish(self):
        data = {"jobs": [[[0, 4]], [[0, 3]]], "deadline": 8}
        raw = b'{"algorithm":"Order enumeration"}'
        path = self.out / "knowledge" / digest(raw)
        path.parent.mkdir(parents=True)
        path.write_bytes(raw)
        child = dict(id="P2", status="solved", candidate={"evidence": digest(raw)},
                     answer={"ends": [[0, 4], [0, 7]]})
        brief = schedule(data, [[0], [4]], [child], self.out)
        self.assertIn("Order enumeration", brief["method"])
        child["answer"]["ends"][0][1] = 3
        self.assertNotIn("Order enumeration", schedule(data, [[0], [4]], [child], self.out)["method"])

    def test_paused_runs_have_no_solution(self):
        settings = dict(backend="chat", endpoint="https://localhost/v1/chat/completions",
                        models=["local"], limits={"max_tokens": 0})
        engine = Research(settings, output=self.out)
        record = asyncio.run(engine.run(dict(problem="Inspect the limit", success="Stop before dispatch")))
        self.assertEqual(record["status"], "paused")
        self.assertFalse(list(self.out.glob("solution.*")))
        self.assertNotIn(b"solution.pdf", (self.out / "report.html").read_bytes())
        with self.assertRaises(Invalid):
            render(record, "solution.pdf", self.out)
