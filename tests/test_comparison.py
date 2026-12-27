"""A comparison is a replayable study with negative controls, never a deployment decision."""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from marr.comparison import compare, measurement
from marr.comparison.researcher import decide
from marr.comparison.verifier import check
from marr.engine import Research
from marr.kernel import Invalid, verify
from marr.replay import replay
from test_memory import COUNT, Region
from test_peers import SPLIT, CensusSplit


class Comparisons(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "comparison"

    def run_case(self, name, policy, source=SPLIT, **options):
        out = self.root / name
        engine = Research({"limits": {"max_parallel": 1}}, agents=policy, output=out, **options)
        asyncio.run(engine.run(source))
        return out

    def test_same_researcher_both_arms_and_adverse_control(self):
        for link, label in [(True, "lower"), (False, "higher")]:
            with self.subTest(link=link):
                out = self.root / label
                a = self.run_case(f"{label}-off", CensusSplit(link), peer_hints=False)
                b = self.run_case(f"{label}-on", CensusSplit(link))
                result = compare(a, b, out)
                self.assertEqual(result["comparison"], label)
                self.assertEqual(result["before"]["hints"], 0)
                self.assertEqual(result["after"]["hints"], 1)
                self.assertEqual(result["after"]["links"], int(link))
                self.assertEqual(result["before"]["cost"][0], 10)
                self.assertEqual(result["after"]["cost"][0], 8 if link else 10)
                goal = json.loads((out / "problem.json").read_text())
                self.assertEqual(replay(goal, out)["answer"], label)
                self.assertFalse(verify(dict(level=0, contract=goal["contract"], data=goal["data"],
                                             answer="equal"))["accepted"])
                self.assertNotIn(SPLIT["problem"], str(result))

    def test_paused_is_inconclusive_and_resumption_charges_both_rounds(self):
        full = self.run_case("full", CensusSplit())
        partial = self.run_case("partial", CensusSplit(pause=True))
        resumed = self.run_case("next", CensusSplit(), resume=partial)
        self.assertEqual(compare(full, partial, self.out)["comparison"], "inconclusive")
        pair = compare(full, resumed, self.root / "rounds")
        self.assertEqual(pair["after"]["rounds"], 2)
        self.assertEqual(pair["after"]["cost"][0], 9)
        self.assertEqual(pair["comparison"], "higher")

    def test_alternate_valid_answers_and_mismatched_goals(self):
        a = self.run_case("a", Region(min), COUNT)
        b = self.run_case("b", Region(max), COUNT)
        result = compare(a, b, self.out)
        self.assertEqual(result["comparison"], "inconclusive")
        self.assertEqual(result["evidence"], ["The recorded answer changed."])
        c = self.run_case("c", Region(min), dict(COUNT, success="Give any regional count."))
        with self.assertRaisesRegex(Invalid, "same initial"):
            compare(a, c, self.root / "invalid")
        self.assertFalse((self.root / "invalid").exists())

    def test_unknown_is_never_free_and_count_is_checked(self):
        a = self.run_case("a", Region(min), COUNT)
        record = json.loads((a / "report.json").read_text())
        del record["usage"]["decision_bytes"]
        record["usage"]["total_tokens"] = None
        self.assertEqual(measurement(record)["cost"], [2, -1, -1, 0])
        record["usage"]["subagents"] -= 1
        with self.assertRaisesRegex(Invalid, "count"):
            measurement(record)

    def test_tradeoff_inconclusive_and_equal_survive_both_checks(self):
        a = self.run_case("a", Region(min), COUNT)
        b = self.run_case("b", Region(min), COUNT)
        self.assertEqual(compare(a, b, self.out)["comparison"], "equal")
        goal = json.loads((self.out / "problem.json").read_text())
        for change, expected in [([1, 999999, 0, 0], "mixed"), ([1, 1, -1, 0], "inconclusive")]:
            goal["data"]["after"]["cost"] = change
            claim = decide(goal["data"])
            self.assertEqual(claim["answer"], expected)
            self.assertTrue(check(dict(goal=goal, candidate=claim))[0])
            self.assertTrue(verify(dict(level=0, contract=goal["contract"], data=goal["data"],
                                        answer=expected))["accepted"])
            if expected == "mixed":
                claim["evidence"]["role calls"] += 1
                self.assertFalse(check(dict(goal=goal, candidate=claim))[0])

    def test_changed_source_proof_fails_before_comparison(self):
        a = self.run_case("a", Region(min), COUNT)
        b = self.run_case("b", Region(min), COUNT)
        next((a / "proofs").glob("*.py")).write_bytes(b"")
        with self.assertRaisesRegex(Invalid, "certificate"):
            compare(a, b, self.out)
        self.assertFalse(self.out.exists())
