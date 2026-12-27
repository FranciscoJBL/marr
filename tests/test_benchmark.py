"""Score independently from the runtime's own decision. Retain every failed case."""

from argparse import Namespace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from marr.benchmark import benchmark
from marr.campaign import Campaign
from marr.kernel import Invalid


SUITE = Path(__file__).resolve().parents[1] / "evaluation/v1"


class Benchmark(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.args = Namespace(study=SUITE, config=None, cases=sorted((SUITE / "cases").glob("*.json")),
                              out=self.base / "results", repeat=1, total_tokens=None)

    def test_four_arms_charge_preparation_and_include_missing_observations(self):
        report = benchmark(self.args)
        self.assertEqual(report["direct"]["verified_correct"], 0)
        self.assertEqual(report["direct"]["correct"], 3)
        self.assertEqual(report["reviewed"]["verified_correct"], 3)
        self.assertEqual(report["cold"]["verified_correct"], 4)
        self.assertEqual(report["warm"]["verified_correct"], 4)
        self.assertEqual(report["warm"]["unfinished"], 1)
        self.assertEqual(report["warm"]["decisions"], 5)
        self.assertGreater(report["warm"]["preparation_decisions"], 0)
        for arm in report.values():
            self.assertEqual(arm["attempts"], 5)
            self.assertEqual(arm["tokens"], 0)
        self.assertEqual(len((self.args.out / "rows.jsonl").read_text().splitlines()), 20)

    def test_disagreement_with_scoring_rule_is_visible(self):
        raw = json.loads((SUITE / "cases/sum.json").read_text())
        raw["oracle"]["predicate"] = "answer > 0"
        case = self.base / "adverse.json"
        case.write_text(json.dumps(raw))
        self.args.cases = [case]
        rows = benchmark(self.args)
        self.assertEqual(rows["direct"]["false_positives"], 0)
        self.assertEqual(rows["cold"]["false_positives"], 1)
        self.assertEqual(rows["cold"]["verified_correct"], 0)

    def test_batch_requires_total_authorization_and_stops_on_overrun(self):
        path = self.base / "provider.json"
        path.write_text(json.dumps(dict(backend="plan", models=["codex"], plan_budget={"tokens_only": True},
                                        limits={"max_tokens": 2000})))
        self.args.study, self.args.config = None, path
        self.args.total_tokens = 3999
        with self.assertRaisesRegex(Invalid, "total-tokens"):
            Campaign(self.args, 2)
        self.assertFalse(self.args.out.exists())
        self.args.total_tokens = 4000
        batch = Campaign(self.args, 2)
        batch.admit()
        with self.assertRaisesRegex(Invalid, "overrun"):
            batch.settle(dict(usage=dict(total_tokens=2001, unconfirmed_reservation=0, calls=[])))
