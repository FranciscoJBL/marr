"""Offline protocol tests. No provider or model usage is inferred from these cases."""

import asyncio
import json
from pathlib import Path
import subprocess
import sys
import time
from tempfile import TemporaryDirectory
import unittest

from marr.assurance import control
from marr.checkpoints import source
from marr.coordination import fingerprint
from marr.engine import Research
from marr.handoff import Handoff
from marr.kernel import encode, Invalid
from marr.observe import atomic
from marr.outcome import audit
from marr.plans import command


QUESTION = dict(problem="What is the sum?", success="Give the exact integer total.", data={"xs": [3, 5, 8]})
BLOCK = dict(dead_end="No running total was supplied.")
ROUTE = dict(accept=False, reason="All terms are present.", next_step="Sum the supplied terms.")


def compute(ctx):
    terms = ctx["goal"]["data"]["xs"]
    return dict(answer=sum(terms), evidence=terms,
                contract=dict(kind="python", format="integer", predicate='answer == sum(data["xs"])'))


def check(ctx):
    total = 0
    for x in ctx["goal"]["data"]["xs"]:
        total += x
    return dict(accept=total == ctx["candidate"]["answer"], reason="Accumulated each term.",
                negative_control=total - 1)


class Lifecycle(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.out = self.base / "run"

    def fixture(self, decisions, limit=1000000, resume=None, output=1024):
        """Exercise metered admission and real certificates with a controlled transport."""
        cfg = dict(backend="chat", models=["local"], endpoint="http://localhost/",
                   limits=dict(max_tokens=limit, max_output_tokens=output))
        engine = Research(cfg, output=self.out, resume=resume)
        calls = iter(decisions)
        self.inputs = []

        def send(body):
            ctx = json.loads(body["messages"][1]["content"])
            self.inputs.append(ctx)
            item = next(calls, None)
            self.assertIsNotNone(item, str(ctx.get("repair")))
            decision, charged = item if isinstance(item, tuple) else (item, 50)
            value = decision(ctx) if callable(decision) else decision
            return dict(usage=dict(prompt_tokens=30, completion_tokens=charged-30),
                        choices=[dict(message=dict(content=encode(value)))])

        engine.round.agents.send = send
        return asyncio.run(engine.run(QUESTION))

    def test_redirect_keeps_the_original_million_token_round(self):
        r = self.fixture([(BLOCK, 400000), ROUTE, compute, check], output=400000)
        self.assertEqual(r["status"], "solved")
        self.assertEqual(self.inputs[1]["remaining_tokens"], 600000)
        self.assertEqual(self.inputs[1]["phase"], "obstacle")
        self.assertEqual(self.inputs[2]["next_step"], ROUTE["next_step"])
        receipt = audit(self.out, QUESTION)
        self.assertEqual(receipt["role_decisions"], dict(researcher=2, verifier=2))
        self.assertEqual((receipt["round"], receipt["redirects"], receipt["tokens_remaining"]), (1, 1, 599850))
        self.assertTrue(receipt["negative_control"] and receipt["replayed"])
        with self.assertRaisesRegex(Invalid, "Changed question"):
            audit(self.out, dict(QUESTION, problem="Different question"))

    def test_stop_needs_a_missing_resource_and_is_never_a_negative_answer(self):
        reason = dict(accept=True, reason="A necessary observation is absent.")
        self.fixture([BLOCK, reason, dict(reason, missing="An additional measurement.")])
        receipt = audit(self.out)
        self.assertEqual(receipt["repairs"], 1)
        self.assertEqual(receipt["stop"], "reviewed_blocker")
        self.assertEqual(receipt["missing"], "An additional measurement.")
        self.assertNotIn("answer", receipt)
        self.assertFalse(receipt["replayed"])

    def test_stop_review_survives_budget_pause(self):
        self.fixture([(BLOCK, 10000)], limit=15000, output=10000)
        receipt = audit(self.out)
        self.assertEqual(receipt["stop"], "token_admission")
        self.assertEqual(receipt["pending"], "assessing")
        self.assertEqual(receipt["tokens_remaining"], 5000)
        first = self.out
        self.out = self.base / "next"
        self.fixture([ROUTE, compute, check], resume=first)
        self.assertEqual(self.inputs[0]["obstacle"], BLOCK["dead_end"])
        self.assertEqual(audit(self.out)["all_round_tokens"], 10150)

    def test_missing_or_unchanged_control_must_be_repaired(self):
        weak = dict(accept=True, reason="Looks good.")
        self.fixture([compute, weak, lambda c: dict(weak, negative_control=c["candidate"]["answer"]), check])
        receipt = audit(self.out)
        self.assertEqual(receipt["repairs"], 2)
        self.assertEqual(receipt["status"], "solved")
        self.assertTrue(all("require_control" in c for c in self.inputs[1:]))

    def test_exception_and_false_positive_are_not_rejections(self):
        for predicate, error in [('answer >= 0', 'accepts this negative_control'),
                                 ('10 // answer >= 0', 'An error')]:
            attempt = dict(candidate=dict(answer=1),
                           contract=dict(kind="python", format="integer", predicate=predicate))
            with self.subTest(predicate=predicate), self.assertRaisesRegex(Invalid, error):
                control(dict(level=0, goal=QUESTION), attempt, dict(negative_control=0), {}, 5)

    def test_codex_workers_are_ephemeral(self):
        args = command("codex")
        self.assertIn("--ephemeral", args)
        self.assertIn("--ignore-user-config", args)
        disabled = {args[i+1] for i, x in enumerate(args) if x == "--disable"}
        self.assertTrue({"memories", "apps", "plugins", "multi_agent"} <= disabled)

    def test_no_implicit_demo(self):
        run = subprocess.run([sys.executable, "-m", "marr"], capture_output=True, text=True, check=True)
        self.assertIn("usage:", run.stdout)

    async def host(self, repeated):
        workers = Handoff(self.out, 5)
        engine = Research(workers.settings(), agents=workers, output=self.out)
        task = asyncio.create_task(engine.run(QUESTION))
        seen = set()
        while not task.done():
            await asyncio.sleep(0.01)
            try:
                key = json.loads((workers.directory / "pending.json").read_text())["request"]
            except FileNotFoundError:
                continue
            if key in seen:
                continue
            seen.add(key)
            packet = json.loads((workers.directory / key / "request.json").read_text())
            role = packet["role"]
            reply = (compute if role == "researcher" else check)(packet["context"])
            atomic(workers.directory / key / "response.json",
                   encode(dict(request=key, worker="same" if repeated else role, reply=reply)))
        await task
        return audit(self.out)

    def test_host_keeps_unmeasured_usage_unknown(self):
        receipt = asyncio.run(self.host(False))
        self.assertEqual(receipt["status"], "solved")
        self.assertEqual(receipt["host_decisions"], 2)
        for field in ("tokens_used", "tokens_remaining", "token_limit", "cost_usd", "all_round_tokens"):
            self.assertIsNone(receipt[field])

    def test_live_writer_then_abrupt_exit(self):
        problem = self.base / "question.json"
        problem.write_text(encode(QUESTION))
        cmd = [sys.executable, "-m", "marr", "handoff", problem, "--brief", "--quiet", "--out", self.out]
        with subprocess.Popen(cmd) as worker:
            try:
                pending = self.out / ".marr/handoff/pending.json"
                deadline = time.monotonic() + 15
                while not pending.exists():
                    self.assertIsNone(worker.poll())
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.01)
                live = audit(self.out)
                self.assertEqual(live["status"], "running")
                self.assertIsNone(live["stop"])
                self.assertFalse(live["replayed"])
                with self.assertRaisesRegex(Invalid, "still active"):
                    source(self.out)
            finally:
                if worker.poll() is None:
                    worker.kill()
        self.assertTrue(pending.exists())
        receipt = audit(self.out)
        self.assertEqual((receipt["status"], receipt["stop"]), ("paused", "interrupted"))

    def test_timeout_is_a_request_without_a_decision(self):
        workers = Handoff(self.out, 0.01)
        engine = Research(workers.settings(), agents=workers, output=self.out, checkpoints=True)
        asyncio.run(engine.run(QUESTION))
        receipt = audit(self.out)
        self.assertEqual(receipt["stop"], "host_interrupted")
        self.assertEqual(receipt["role_requests"], {"researcher": 1})
        self.assertEqual(receipt["role_decisions"], {})
        self.assertEqual(receipt["host_decisions"], 0)

    def test_failing_provider_still_records_the_charge(self):
        engine = Research(dict(backend="chat", models=["local"], endpoint="http://localhost/",
                               limits={"max_tokens": 10000}), output=self.out)
        def fail(body):
            raise RuntimeError("Transport interrupted")
        engine.round.agents.send = fail
        asyncio.run(engine.run(QUESTION))
        receipt = audit(self.out)
        self.assertEqual(receipt["provider_calls"], 1)
        self.assertEqual(receipt["role_requests"], {"researcher": 1})
        self.assertEqual(receipt["role_decisions"], {})
        self.assertIsNone(receipt["tokens_used"])

    def test_same_host_worker_cannot_self_review(self):
        receipt = asyncio.run(self.host(True))
        self.assertEqual(receipt["stop"], "host_interrupted")
        self.assertEqual(receipt["pending"], "verifying")
        self.assertIn("fresh isolated worker", receipt["reason"])
        self.assertEqual(receipt["role_requests"], {"researcher": 1, "verifier": 1})
        self.assertEqual(receipt["role_decisions"], {"researcher": 1})
        # A legacy serial handoff stops at the first envelope failure.
        path = self.out / "report.json"
        record = json.loads(path.read_text())
        for row in record["usage"]["local_calls"]:
            del row["replied"]
        del record["digest"]
        record["digest"] = fingerprint(record)
        path.write_text(encode(record))
        self.assertEqual(audit(self.out)["role_decisions"], {"researcher": 1})
        self.assertFalse(receipt["replayed"])
