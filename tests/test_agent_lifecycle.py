"""Offline protocol tests. No provider or model usage is inferred from these cases."""

import asyncio
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from marr.assurance import control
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

    def test_reviewed_experiment_changes_direction_before_the_parent_answers(self):
        proposal = dict(hypothesis="The prefix exceeds ten.", check="answer > 10",
                        test=dict(problem="Sum the prefix.", success="Return the integer sum.", data={"xs": [3, 5]}))
        smaller = dict(hypothesis="The first term is positive.", check="answer > 0",
                       test=dict(problem="Read the first term.", success="Return an integer.", data={"xs": [3]}))

        def finish(ctx):
            item = ctx["hypothesis"]
            self.assertEqual((item["outcome"], item["subject"]), ("test_failed", "P1"))
            prefix = ctx["dependencies"][0]["answer"]
            self.assertEqual(prefix, 8)
            return dict(compute(ctx), answer=prefix + ctx["goal"]["data"]["xs"][-1])

        result = self.fixture([proposal, smaller, compute, check, compute, check, finish, check])
        self.assertEqual([d["id"] for d in self.inputs], ["R", "P1", "P2", "P2", "P1", "P1", "R", "R"])
        self.assertEqual([d["stage"] for d in self.inputs if "stage" in d],
                         ["choose", "measure", "measure", "measure", "choose"])
        self.assertNotIn("hypothesis", self.inputs[1])
        self.assertEqual(self.inputs[4]["hypothesis"]["outcome"], "test_passed")
        self.assertEqual(result["root"]["hypotheses"][0]["outcome"], "test_failed")
        self.assertEqual(len(result["findings"]["witnesses"]), 3)
        self.assertEqual(audit(self.out)["answer"], 16)

        # Even a rehashed report and regenerated human-facing files must replay the observation.
        from marr import archive
        from marr.coordination import fingerprint
        blobs, _ = archive.inspect(result, self.out)
        result["root"]["hypotheses"][0]["outcome"] = "test_passed"
        result["digest"] = fingerprint({k: v for k, v in result.items() if k != "digest"})
        archive.write(result, self.out, blobs)
        with self.assertRaisesRegex(Invalid, "Changed hypothesis observation"):
            audit(self.out)

    def test_inconclusive_test_is_not_a_refutation_or_premise(self):
        proposal = dict(hypothesis="External adjustment needed.", check="answer > 0",
                        test=dict(problem="Measure external adjustment.", success="Exact adjustment."))
        r = self.fixture([proposal, BLOCK, compute, check])
        self.assertEqual(self.inputs[2]["hypothesis"]["outcome"], "inconclusive")
        self.assertEqual(r["root"]["attempts"][0]["dependencies"], [])
        self.assertEqual(audit(self.out)["status"], "solved")

    def test_test_repair_is_atomic_and_execution_errors_are_inconclusive(self):
        proposal = dict(hypothesis="The prefix is positive.", check="answer[0] > 0",
                        test=dict(problem="Sum the prefix.", success="Integer.", data={"xs": [3, 5]}))
        bad = [dict(proposal, test=QUESTION), dict(proposal, check="other > 0"), dict(proposal, **BLOCK)]
        r = self.fixture([*bad, proposal, compute, check, compute, check])
        self.assertEqual(r["usage"]["repairs"], len(bad))
        self.assertEqual(len(r["root"]["hypotheses"]), 1)
        self.assertEqual(r["root"]["hypotheses"][0]["outcome"], "inconclusive")
        self.assertEqual(audit(self.out)["answer"], 16)

    def test_observation_survives_a_pause_without_an_extra_paid_call(self):
        proposal = dict(hypothesis="Even subtotal.", check="answer % 2 == 0",
                        test=dict(problem="Sum the prefix.", success="Integer.", data={"xs": [3, 5]}))
        r = self.fixture([proposal, compute, (check, 10000)], limit=16000, output=10000)
        self.assertEqual(r["root"]["hypotheses"][0]["outcome"], "test_passed")
        self.assertEqual(audit(self.out)["pending"], "investigating")
        first, self.out = self.out, self.base / "next"
        self.fixture([compute, check], resume=first)
        self.assertEqual(self.inputs[0]["hypothesis"]["outcome"], "test_passed")
        self.assertEqual(audit(self.out)["all_round_tokens"], 10200)

    def test_exhausted_check_can_be_investigated_without_losing_the_candidate(self):
        answer = compute(dict(goal=QUESTION))
        expensive = dict(answer["contract"], predicate="all(answer == sum(data['xs']) for i in range(100000))")
        method = dict(answer=answer["contract"], evidence="Accumulate the terms once.",
                      contract=dict(kind="calibration", format="Check a sum", cases=[
                          dict(data=QUESTION["data"], answer=x, expected=x == 16) for x in [16, 15]]))
        request = dict(need=[dict(purpose="validation", why="Find a check that fits the interpreter.")])
        r = self.fixture([dict(answer, contract=expensive), request, method,
                          dict(accept=True, reason="Summing once checks every term."), check])
        self.assertIn("inconclusive", self.inputs[1]["recent"][-1]["reason"])
        self.assertNotIn("contract", self.inputs[1])
        self.assertEqual(self.inputs[2]["target_candidate"]["answer"], 16)
        self.assertEqual(r["root"]["method_source"], "P1")
        self.assertEqual(audit(self.out)["answer"], 16)

    def test_agent_cannot_certify_labels_even_if_a_matching_prediction_is_legitimate(self):
        proposed = dict(hypothesis="The total is sixteen.", check="answer == 16",
                        test=dict(problem="Measure the subtotal.", success="Return an integer.",
                                  data={"xs": [3, 5]}, contract=dict(kind="python", format="label",
                                                                predicate="answer == 8")))
        raw = dict(answer={"total": 16, "sign": 1}, evidence="Add the three values.",
                   contract=dict(kind="python", format="labels",
                                 predicate="answer['total'] == 16 and 1 == answer['sign']"))
        rule = dict(raw["contract"], predicate="answer['total'] == sum(data['xs']) and answer['sign'] == 1")
        accepted = dict(accept=True, reason="Sum is positive and equals sixteen.",
                        negative_control={"total": 15, "sign": 1}, no_alternative="Exact fields.")
        r = self.fixture([proposed, raw, dict(contract=rule), accepted])
        self.assertEqual(r["usage"]["repairs"], 2)
        self.assertEqual(r["root"]["dependencies"], {})
        self.assertEqual(self.inputs[2]["candidate"]["answer"], raw["answer"])
        self.assertIn("only repeats answer labels", self.inputs[2]["repair"])
        self.assertEqual(audit(self.out)["answer"], raw["answer"])

    def test_blocked_strategy_with_a_need_keeps_work_and_review_in_one_round(self):
        change = dict(problem="What is the subtotal without the last entry?",
                      success="Add the first two terms.", data={"xs": [3, 5]},
                      why="Recover the prefix from the input.")
        r = self.fixture([dict(**BLOCK, need=[change]), compute, check, compute, check])
        self.assertEqual([c["id"] for c in self.inputs], ["R", "P1", "P1", "R", "R"])
        why = self.inputs[1]["requests"][0]["why"]
        self.assertIn(BLOCK["dead_end"], why)
        self.assertIn(change["why"], why)
        self.assertEqual(self.inputs[3]["dependencies"][0]["why"], why)
        self.assertEqual(self.inputs[3]["dependencies"][0]["answer"], 8)
        self.assertNotIn("why", self.inputs[4]["dependencies"][0])
        self.assertNotIn("stop_reviews", r["root"])
        receipt = audit(self.out, QUESTION)
        self.assertEqual((receipt["round"], receipt["tokens_used"], receipt["answer"]), (1, 250, 16))
        self.assertEqual(receipt["certificates"], 2)

    def test_an_invalid_escape_route_does_not_close_or_weaken_the_problem(self):
        circular = dict(**QUESTION, why="Try the identical question again.")
        self.fixture([dict(**BLOCK, need=[circular]), compute, check])
        self.assertIn("Circular dependency", self.inputs[1]["repair"])
        self.assertEqual(audit(self.out, QUESTION)["answer"], 16)

    def test_local_obstacle_pauses_before_dispatch_and_can_resume(self):
        change = dict(problem="Compute the first subtotal.", success="Return its value.",
                      data={"xs": [3, 5]}, why="The prefix is missing.")
        r = self.fixture([(dict(**BLOCK, need=[change]), 10000)], limit=15000, output=10000)
        self.assertEqual(len(self.inputs), 1)
        self.assertEqual(r["problems"]["P1"]["status"], "paused")
        self.assertEqual(audit(self.out)["stop"], "token_admission")
        first, self.out = self.out, self.base / "next"
        self.fixture([compute, check, compute, check], resume=first)
        self.assertIn(BLOCK["dead_end"], self.inputs[0]["requests"][0]["why"])
        self.assertEqual(audit(self.out, QUESTION)["all_round_tokens"], 10200)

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

    def test_same_host_worker_cannot_self_review(self):
        receipt = asyncio.run(self.host(True))
        self.assertEqual(receipt["stop"], "host_interrupted")
        self.assertEqual(receipt["pending"], "verifying")
        self.assertIn("fresh isolated worker", receipt["reason"])
        self.assertFalse(receipt["replayed"])
