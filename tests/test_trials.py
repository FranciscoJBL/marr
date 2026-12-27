"""An approved pair can produce a proposal, never an automatic policy edit."""

from argparse import Namespace
import asyncio
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from marr.engine import Research
from marr.kernel import Invalid
from marr.onboarding import resource
from marr.study import Researchers
from marr.trials import experiment


class Trials(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        study = resource("census")
        self.args = Namespace(runs=[base/"first", base/"second"], id=None, config=None, study=study,
                              out=base/"batch", total_tokens=None, pairs=2, history=base/"history.jsonl")
        problem = json.loads((study/"problem.json").read_text())
        for dest in self.args.runs:
            agents = Researchers(study)
            asyncio.run(Research(agents.settings(), agents=agents, output=dest).run(problem))

    def test_cli_pairs_are_fresh_and_no_policy_applied(self):
        a = self.args
        command = [sys.executable, "-m", "marr", "experiment", *a.runs, "--study", a.study,
                   "--out", a.out, "--history", a.history, "--pairs", "2"]
        result = json.loads(subprocess.check_output(command))
        self.assertEqual(result["history"]["supported"], 2)
        self.assertFalse(result["proposal"]["applied"])
        self.assertTrue(result["proposal"]["requires_independent_review"])
        self.assertEqual(result["design"]["factor"], "reuse")
        self.assertEqual(len({test["identity"] for row in result["outcomes"] for test in row["pair"]}), 4)
        a.out = a.out.parent / "unnecessary"
        with self.assertRaisesRegex(ValueError, "No fresh"):
            experiment(a)
        self.assertFalse(a.out.exists())

    def test_program_substitution_is_blocked_before_dispatch(self):
        self.args.study = Path(__file__).resolve().parents[1] / "evaluation/v1"
        with self.assertRaisesRegex(Invalid, "original study"):
            experiment(self.args)
        self.assertFalse((self.args.out / "1-control").exists())
