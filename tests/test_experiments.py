"""Persistence must not turn copies, changed evidence or uncertainty into votes."""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from marr.engine import Research
from marr.experiments import annotate, history, record
from marr.kernel import Invalid
from marr.reflection import reflect
from test_reflection import FixedPages, SERIES, SIZE, Triangular


class Journal(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.log = self.base / "history.jsonl"
        self.source = [self.study("source")]

    def study(self, name, size=32, policy=Triangular):
        out = self.base / name
        asyncio.run(Research({"limits": {"evidence_bytes": size}}, agents=policy(), output=out).run(SERIES))
        return out

    def action(self):
        return annotate(reflect(self.source), history(self.log))["experiments"][0]["history"]["action"]

    def test_separate_support_conflicts_and_uncertainty(self):
        self.assertEqual(self.action(), "test")
        for i, (size, policy, action) in enumerate([(48, Triangular, "check_controls"),
                (SIZE, Triangular, "replicate"), (SIZE, Triangular, "review_change"),
                (SIZE, FixedPages, "investigate_conflict")]):
            pair = [self.study(f"control{i}", 32, policy), self.study(f"trial{i}", size, policy)]
            record(self.log, self.source, pair)
            self.assertEqual(self.action(), action)
        self.assertNotIn(SERIES["problem"], self.log.read_text())

    def test_adverse_result_cannot_be_erased_or_counted_twice(self):
        pair = [self.study("c", 32, FixedPages), self.study("t", SIZE, FixedPages)]
        record(self.log, self.source, pair)
        self.assertEqual(self.action(), "deprioritize")
        with self.assertRaisesRegex(Invalid, "Repeated"):
            record(self.log, self.source, pair)
        row = json.loads(self.log.read_text())
        row["observation"]["status"] = "supported"
        self.log.write_text(json.dumps(row))
        with self.assertRaisesRegex(Invalid, "Changed experiment"):
            history(self.log)
