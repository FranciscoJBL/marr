"""An interrupted process must leave an independently inspectable research graph."""

import asyncio
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from marr.checkpoints import source
from marr.engine import Research
from marr.kernel import Invalid
from marr.replay import checked_findings, replay
from test_peers import CensusSplit, SPLIT
from test_v1 import Factorization, PRIME


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.path = self.base / "interrupted"

    def test_process_exit_during_review_preserves_candidate_and_attachment(self):
        script = """
import asyncio, os, sys
sys.path.insert(0, 'tests')
from test_v1 import Factorization, PRIME, Research
class Exit(Factorization):
    def ask(self, role, model, ctx):
        if role == 'verifier':
            os._exit(73)
        return super().ask(role, model, ctx)
asyncio.run(Research(agents=Exit(), output=sys.argv[1], checkpoints=True).run(PRIME))
"""
        exit_code = subprocess.run([sys.executable, "-c", script, self.path],
                                   cwd=Path(__file__).resolve().parents[1]).returncode
        self.assertEqual(exit_code, 73)
        checkpoint = source(self.path)
        r, _ = checked_findings(checkpoint)
        self.assertEqual(r["root"]["next"], "verifying")
        self.assertEqual(r["interrupted"], ["R"])
        out = self.base / "next"
        engine = Research(agents=Factorization(), resume=self.path, output=out, checkpoints=True)
        result = asyncio.run(engine.run(PRIME))
        self.assertEqual(result["usage"]["subagents"], 1)
        self.assertIs(replay(PRIME, out)["answer"], False)
        self.assertTrue(result["root"]["artifacts"])
        self.assertFalse((out / ".marr/checkpoints").exists())
        (self.path / "report.json").write_text("partial")
        with self.assertRaises(json.JSONDecodeError):
            asyncio.run(Research(agents=Factorization(), resume=self.path).run(PRIME))

    def test_partial_generation_is_never_the_latest(self):
        from marr.observe import atomic
        count = 0

        def interrupt(path, data):
            nonlocal count
            count += 1
            if count == 4:
                raise OSError("simulated interruption")
            atomic(path, data)
        with patch("marr.checkpoints.atomic", interrupt), self.assertRaisesRegex(OSError, "interruption"):
            engine = Research(agents=CensusSplit(), output=self.path, checkpoints=True)
            asyncio.run(engine.run(SPLIT))
        checkpoint = source(self.path)
        r, _ = checked_findings(checkpoint)
        self.assertEqual(r["status"], "paused")
        dest = self.base / "fresh"
        asyncio.run(Research(agents=CensusSplit(), resume=self.path, output=dest).run(SPLIT))
        self.assertEqual(replay(SPLIT, dest)["status"], "solved")
        (checkpoint.parent / "latest").write_text("../unexpected")
        with self.assertRaisesRegex(Invalid, "pointer"):
            source(self.path)

    def test_unknown_remote_charge_is_not_counted_as_free(self):
        class LostProvider(BaseException):
            pass

        def lost(body):
            raise LostProvider()

        settings = dict(backend="plan", models=["claude"], limits={"max_tokens": 32000},
                        plan_budget={"tokens_only": True})
        engine = Research(settings, output=self.path, checkpoints=True)
        engine.round.agents.admit = lambda model: None
        engine.round.agents.send = lost
        with self.assertRaises(LostProvider):
            asyncio.run(engine.run(PRIME))
        out = self.base / "replacement"
        r = asyncio.run(Research(agents=Factorization(), resume=self.path, output=out).run(PRIME))
        self.assertIsNone(r["previous"][0]["usage"]["total_tokens"])
        from marr.comparison import measurement
        self.assertEqual(measurement(r)["cost"][2], -1)
