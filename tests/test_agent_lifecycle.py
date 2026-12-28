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
SUM = dict(kind="python", format="integer", predicate='answer == sum(data["xs"])')
DESIGN = dict(hypothesis="The reported total matches the sum.", scope="Exact integer sum",
              falsifier="A nonzero residual", contract=SUM)
SUM_METHOD = dict(answer=SUM, evidence="Accumulate the terms once.",
                  contract=dict(kind="calibration", format="Check a sum", cases=[
                      dict(data=QUESTION["data"], answer=x, expected=x == 16) for x in [16, 15]]))
BLOCK = dict(dead_end="No running total was supplied.")
ROUTE = dict(accept=False, reason="All terms are present.", next_step="Sum the supplied terms.")


def compute(ctx):
    terms = ctx["goal"]["data"]["xs"]
    return dict(answer=sum(terms), evidence=terms)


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

    def fixture(self, decisions, limit=1000000, resume=None, output=1024, problem=QUESTION, web=None):
        """Exercise metered admission and real certificates with a controlled transport."""
        cfg = dict(backend="chat", models=["local"], endpoint="http://localhost/",
                   limits=dict(max_tokens=limit, max_output_tokens=output))
        if web:
            cfg["web"] = dict(provider="crossref", trusted={"one": "A", "two": "B"})
        engine = Research(cfg, output=self.out, resume=resume)
        if web:
            engine.web.fetch = web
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
        return asyncio.run(engine.run(problem))

    def test_redirect_keeps_the_original_million_token_round(self):
        r = self.fixture([(BLOCK, 400000), ROUTE, DESIGN, compute, check], output=400000)
        self.assertEqual(r["status"], "solved")
        self.assertEqual(self.inputs[1]["remaining_tokens"], 600000)
        self.assertEqual(self.inputs[1]["phase"], "obstacle")
        self.assertEqual(self.inputs[2]["next_step"], ROUTE["next_step"])
        receipt = audit(self.out, QUESTION)
        self.assertEqual(receipt["role_decisions"], dict(validator=2, researcher=1, verifier=2))
        self.assertEqual((receipt["round"], receipt["redirects"], receipt["tokens_remaining"]), (1, 1, 599800))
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

        result = self.fixture([DESIGN, proposal, DESIGN, smaller, DESIGN, compute, check, compute, check, finish, check])
        self.assertEqual([d["id"] for d in self.inputs], ["R", "R", "P1", "P1", "P2", "P2", "P2", "P1", "P1", "R", "R"])
        self.assertEqual([d["stage"] for d in self.inputs if "stage" in d],
                         ["design", "choose", "design", "measure", "design", "measure", "measure", "choose"])
        self.assertNotIn("hypothesis", self.inputs[1])
        self.assertEqual(self.inputs[7]["hypothesis"]["outcome"], "test_passed")
        self.assertEqual(result["root"]["hypotheses"][0]["outcome"], "test_failed")
        self.assertEqual(len(result["findings"]["witnesses"]), 3)
        self.assertEqual(audit(self.out)["answer"], 16)

        self.assert_changed_prediction_rejected(result, "outcome", "test_passed")

    def assert_changed_prediction_rejected(self, result, field, value):
        from marr import archive
        from marr.coordination import fingerprint
        from marr.replay import replay
        from marr.solution import render

        # Rebuild the derived files by hand. The solution renderer itself checks predictions.
        result["root"]["hypotheses"][0][field] = value
        result["digest"] = fingerprint({k: v for k, v in result.items() if k != "digest"})
        (self.out / "report.json").write_text(encode(result), encoding="utf-8")
        (self.out / "tasks/REPORT.md").write_text(archive.mini(result["root"]), encoding="utf-8")
        (self.out / "graph.json").write_text(encode(archive.graph(result["problems"])), encoding="utf-8")
        with self.assertRaisesRegex(Invalid, "Changed hypothesis observation"):
            audit(self.out)
        with self.assertRaisesRegex(Invalid, "Changed hypothesis observation"):
            replay(QUESTION, self.out)
        for name in ("solution.html", "solution.pdf"):
            with self.assertRaisesRegex(Invalid, "Changed hypothesis observation"):
                render(result, name, self.out)

    def test_direct_prediction_is_verified_and_explained_after_resume(self):
        def predict(ctx):
            return dict(compute(ctx), hypothesis="The sum is even.", test="Check parity.",
                        check="(answer % 2 == 0) == 1")

        first = self.out
        pending = self.fixture([DESIGN, (predict, 10000)], limit=10100, output=10000)
        self.assertEqual(pending["root"]["next"], "verifying")
        self.assertNotIn("outcome", pending["root"]["hypotheses"][0])
        self.out = self.base / "next"
        result = self.fixture([check], resume=first)
        item = result["root"]["hypotheses"][0]
        self.assertEqual(item["outcome"], "test_passed")
        self.assertIn("compared boolean as 1/0", item["reason"])
        self.assertEqual(audit(self.out)["answer"], 16)
        for name in ("solution.html", "solution.pdf", "tasks/REPORT.md"):
            self.assertIn(b"compared boolean as 1/0", (self.out / name).read_bytes())
        self.assert_changed_prediction_rejected(result, "outcome", "test_failed")
        item["outcome"] = "test_passed"
        self.assert_changed_prediction_rejected(result, "reason", "Different observation")

    def test_inconclusive_test_is_not_a_refutation_or_premise(self):
        proposal = dict(hypothesis="External adjustment needed.", check="answer > 0",
                        test=dict(problem="Measure external adjustment.", success="Exact adjustment."))
        r = self.fixture([DESIGN, proposal, BLOCK, compute, check])
        self.assertEqual(self.inputs[3]["hypothesis"]["outcome"], "inconclusive")
        self.assertEqual(r["root"]["attempts"][0]["dependencies"], [])
        self.assertEqual(audit(self.out)["status"], "solved")

    def test_test_repair_is_atomic_and_execution_errors_are_inconclusive(self):
        proposal = dict(hypothesis="The prefix is positive.", check="answer[0] > 0",
                        test=dict(problem="Sum the prefix.", success="Integer.", data={"xs": [3, 5]}))
        bad = [dict(proposal, test=QUESTION), dict(proposal, check="other > 0"), dict(proposal, **BLOCK)]
        r = self.fixture([DESIGN, *bad, proposal, DESIGN, compute, check, compute, check])
        self.assertEqual(r["usage"]["repairs"], len(bad))
        self.assertEqual(len(r["root"]["hypotheses"]), 1)
        self.assertEqual(r["root"]["hypotheses"][0]["outcome"], "inconclusive")
        self.assertEqual(audit(self.out)["answer"], 16)

    def test_observation_survives_a_pause_without_an_extra_paid_call(self):
        proposal = dict(hypothesis="Even subtotal.", check="answer % 2 == 0",
                        test=dict(problem="Sum the prefix.", success="Integer.", data={"xs": [3, 5]}))
        r = self.fixture([DESIGN, proposal, DESIGN, compute, (check, 10000)], limit=10200, output=10000)
        self.assertEqual(r["root"]["hypotheses"][0]["outcome"], "test_passed")
        self.assertEqual(audit(self.out)["pending"], "investigating")
        first, self.out = self.out, self.base / "next"
        self.fixture([compute, check], resume=first)
        self.assertEqual(self.inputs[0]["hypothesis"]["outcome"], "test_passed")
        self.assertEqual(audit(self.out)["all_round_tokens"], 10300)

    def test_measurement_on_either_side_of_an_inherited_deadline(self):
        from marr.replay import replay

        proposal = dict(hypothesis="The schedule meets the deadline.", check="(answer <= 967) == 1",
                        test=dict(problem="Measure the makespan.", success="Return the latest end time with the rows."))
        design = dict(hypothesis="The maximum end time is the makespan.", scope="Given rows",
                      falsifier="Any later end time or no matching operation.",
                      contract=dict(kind="python", format="Maximum and rows",
                                    predicate="answer['ends'] == data['ends'] and "
                                              "answer['value'] == max(max(row) for row in answer['ends'])"))

        def measure(ctx):
            ends = ctx["goal"]["data"]["ends"]
            return dict(answer=dict(value=max(max(row) for row in ends), ends=ends), evidence="Row maxima.")

        def review(ctx):
            ends = ctx["goal"]["data"]["ends"]
            last = sorted(v for row in ends for v in row)[-1]
            return dict(accept=ctx["candidate"]["answer"] == dict(value=last, ends=ends), reason="Sorted all ends.")

        for value, expected in [(949, "test_passed"), (968, "test_failed")]:
            with self.subTest(value=value):
                self.out = self.base / str(value)
                problem = dict(QUESTION, data=dict(QUESTION["data"], deadline=967, ends=[[10, value], [6, 52]]))
                r = self.fixture([DESIGN, proposal, design, measure, (review, 10000)],
                                 limit=10200, output=10000, problem=problem)
                item = r["root"]["hypotheses"][0]
                self.assertEqual(item["outcome"], expected)
                self.assertEqual(item["check"]["predicate"], proposal["check"])
                self.assertEqual(item["binding"], r["problems"]["P1"]["attempts"][-1]["review"]["binding"])
                self.assertIn("answer['value']", item["reason"])
                self.assertIn("boolean", item["reason"])
                self.assertEqual(audit(self.out)["pending"], "investigating")
                first, self.out = self.out, self.base / f"next-{value}"
                self.fixture([compute, check], resume=first, problem=problem)
                self.assertEqual(self.inputs[0]["hypothesis"], item)
                self.assertEqual(self.inputs[0]["dependencies"][0]["answer"]["value"], value)
                self.assertEqual(replay(problem, self.out)["answer"], 16)

    def test_exhausted_check_can_be_investigated_without_losing_the_candidate(self):
        answer = compute(dict(goal=QUESTION))
        expensive = dict(SUM, predicate="all(answer == sum(data['xs']) for i in range(100000))")
        request = dict(need=[dict(purpose="validation", why="Find a check that fits the interpreter.")])
        r = self.fixture([dict(DESIGN, contract=expensive), answer, request,
                          dict(DESIGN, contract=SUM_METHOD["contract"]), SUM_METHOD,
                          dict(accept=True, reason="Summing once checks every term."), check])
        self.assertIn("inconclusive", r["root"]["history"][3]["reason"])
        self.assertNotIn("contract", self.inputs[2])
        self.assertNotIn("candidate", self.inputs[2])
        self.assertNotIn("target_candidate", self.inputs[4])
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
        r = self.fixture([dict(DESIGN, contract=raw["contract"]), dict(DESIGN, contract=rule),
                          proposed, dict(answer=raw["answer"], evidence=raw["evidence"]), accepted])
        self.assertEqual(r["usage"]["repairs"], 2)
        self.assertEqual(r["root"]["dependencies"], {})
        self.assertNotIn("candidate", self.inputs[2])
        self.assertIn("only repeats answer labels", self.inputs[1]["repair"])
        self.assertEqual(audit(self.out)["answer"], raw["answer"])

    def test_blocked_strategy_with_a_need_keeps_work_and_review_in_one_round(self):
        change = dict(problem="What is the subtotal without the last entry?",
                      success="Add the first two terms.", data={"xs": [3, 5]},
                      why="Recover the prefix from the input.")
        r = self.fixture([DESIGN, dict(**BLOCK, need=[change]), DESIGN, compute, check, compute, check])
        self.assertEqual([c["id"] for c in self.inputs], ["R", "R", "P1", "P1", "P1", "R", "R"])
        why = self.inputs[3]["requests"][0]["why"]
        self.assertEqual(self.inputs[3]["requests"][0]["obstacle"], BLOCK["dead_end"])
        self.assertEqual(change["why"], why)
        self.assertEqual(self.inputs[5]["dependencies"][0]["why"], why)
        self.assertEqual(self.inputs[5]["dependencies"][0]["answer"], 8)
        self.assertNotIn("why", self.inputs[6]["dependencies"][0])
        self.assertNotIn("stop_reviews", r["root"])
        receipt = audit(self.out, QUESTION)
        self.assertEqual((receipt["round"], receipt["tokens_used"], receipt["answer"]), (1, 350, 16))
        self.assertEqual(receipt["certificates"], 2)

    def test_an_invalid_escape_route_does_not_close_or_weaken_the_problem(self):
        circular = dict(**QUESTION, why="Try the identical question again.")
        self.fixture([DESIGN, dict(**BLOCK, need=[circular]), compute, check])
        self.assertIn("Circular dependency", self.inputs[2]["repair"])
        self.assertEqual(audit(self.out, QUESTION)["answer"], 16)

    def test_local_obstacle_pauses_before_dispatch_and_can_resume(self):
        change = dict(problem="Compute the first subtotal.", success="Return its value.",
                      data={"xs": [3, 5]}, why="The prefix is missing.")
        r = self.fixture([DESIGN, (dict(**BLOCK, need=[change]), 10000)], limit=10050, output=10000)
        self.assertEqual(len(self.inputs), 2)
        self.assertEqual(r["problems"]["P1"]["status"], "paused")
        self.assertEqual(audit(self.out)["stop"], "token_admission")
        first, self.out = self.out, self.base / "next"
        self.fixture([DESIGN, compute, check, compute, check], resume=first)
        self.assertEqual(BLOCK["dead_end"], self.inputs[1]["requests"][0]["obstacle"])
        self.assertEqual(change["why"], self.inputs[1]["requests"][0]["why"])
        self.assertEqual(audit(self.out, QUESTION)["all_round_tokens"], 10300)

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
        self.fixture([(BLOCK, 10000)], limit=10000, output=10000)
        receipt = audit(self.out)
        self.assertEqual(receipt["stop"], "token_admission")
        self.assertEqual(receipt["pending"], "assessing")
        self.assertEqual(receipt["tokens_remaining"], 0)
        first = self.out
        self.out = self.base / "next"
        self.fixture([ROUTE, DESIGN, compute, check], resume=first)
        self.assertEqual(self.inputs[0]["obstacle"], BLOCK["dead_end"])
        self.assertEqual(audit(self.out)["all_round_tokens"], 10200)

    def test_missing_or_unchanged_control_must_be_repaired(self):
        weak = dict(accept=True, reason="Looks good.")
        self.fixture([DESIGN, compute, weak, lambda c: dict(weak, negative_control=c["candidate"]["answer"]), check])
        receipt = audit(self.out)
        self.assertEqual(receipt["repairs"], 2)
        self.assertEqual(receipt["status"], "solved")
        self.assertTrue(all("require_control" in c for c in self.inputs[2:]))

    def test_exception_and_false_positive_are_not_rejections(self):
        for predicate, error in [('answer >= 0', 'accepts this negative_control'),
                                 ('10 // answer >= 0', 'An error')]:
            attempt = dict(candidate=dict(answer=1),
                           contract=dict(kind="python", format="integer", predicate=predicate))
            with self.subTest(predicate=predicate), self.assertRaisesRegex(Invalid, error):
                control(dict(level=0, goal=QUESTION), attempt, dict(negative_control=0), {}, 5)


    def test_measurement_commits_before_computing_and_skips_search(self):
        direct = dict(DESIGN, measure="sum(data['xs'])")
        direct.pop("contract")
        r = self.fixture([direct, check])
        self.assertEqual(audit(self.out)["role_decisions"], {"validator": 1, "verifier": 1})
        self.assertEqual([e["phase"] for e in r["root"]["history"]], ["design", "candidate", "validate", "review"])
        self.assertEqual(audit(self.out)["answer"], 16)
        self.assertNotIn("candidate", self.inputs[0])
        for name in ("solution.pdf", "solution.html"):
            with self.subTest(name=name):
                body = (self.out / name).read_bytes()
                self.assertIn(b"MARR evaluated the validator", body)
                self.assertIn(direct["scope"].encode(), body)

    def test_solution_uses_the_dependency_instead_of_an_inconclusive_measurement(self):
        bad = dict(hypothesis="The total is available.", falsifier="No such column",
                   scope="Only precomputed totals", measure="data['missing_total']")
        request = dict(need=[dict(purpose="validation", why="Find a check for the available columns.")])
        result = self.fixture([bad, request, dict(DESIGN, contract=SUM_METHOD["contract"]), SUM_METHOD,
                               dict(accept=True, reason="Summing once checks every term."), compute, check])
        self.assertEqual(result["root"]["method_source"], "P1")
        self.assertEqual(audit(self.out)["answer"], 16)
        for name in ("solution.pdf", "solution.html"):
            with self.subTest(name=name):
                body = (self.out / name).read_bytes()
                self.assertNotIn(b"missing_total", body)
                self.assertNotIn(bad["scope"].encode(), body)
                self.assertIn(b"supporting task established the check", body)

    def test_design_correction_preserves_the_rule_without_a_proposed_solution(self):
        bad = dict(DESIGN, answer=16, evidence="Do not forward this")
        result = self.fixture([bad, dict(DESIGN, refs=["input xs"]), compute, check])
        self.assertEqual(self.inputs[1]["rejected"], DESIGN)
        self.assertNotIn("Do not forward", encode(self.inputs[1]))
        self.assertEqual(result["root"]["designs"][0]["refs"], ["input xs"])
        self.assertEqual(audit(self.out)["answer"], 16)

    def test_boolean_measurement_can_refute_the_hypothesis_directly(self):
        task = dict(QUESTION, problem="Is the sum odd?", success="Return a boolean.", answer_schema="bool")
        design = dict(hypothesis="Odd total", falsifier="Zero remainder", scope="Exact parity",
                      measure="sum(data['xs']) % 2 == 1")
        review = dict(accept=True, reason="Two odd terms cancel modulo two.", negative_control=True)
        self.fixture([design, review], problem=task)
        self.assertIs(audit(self.out)["answer"], False)
        self.assertEqual(len(self.inputs), 2)

    def test_retrieval_criterion_precedes_fetch_and_can_skip_solution_search(self):
        claim = "The entries of the supplied table sum to sixteen."
        records = [dict(id=key, warning=False, title=title, summary=claim * 2, authority=key,
                        url="https://" + key + ".invalid") for key, title in
                   [("one", "Systematic review of the table"), ("two", "An independent calculation")]]
        def fetch(query, number):
            self.assertEqual(number, 1)
            self.assertEqual(query, "table")
            return dict(items=records)
        first = dict(hypothesis="The total is documented.", scope="Only this table",
                     falsifier="Different table or conflicting sources", search="table")
        known = dict(known_solution=dict(claim=claim, consensus="one", support="two"))
        review = dict(accept=True, scope_matches=True, consensus=True, independent_support=True,
                      no_conflict=True, reason="Both sources cover this table.",
                      consensus_excerpt=claim, support_excerpt=claim)
        self.fixture([{"search": "too early"}, first, known, review], web=fetch)
        self.assertIn("hypothesis", self.inputs[1]["repair"])
        self.assertEqual(self.inputs[2]["retrieval_design"], self.inputs[3]["retrieval_design"])
        self.assertEqual(audit(self.out)["status"], "known")
        self.assertNotIn("researcher", audit(self.out)["role_decisions"])

    def test_post_hoc_controls_cannot_promote_a_partial_method(self):
        rule = dict(SUM, answer_schema={"sum": "int", "audit": "str"},
                    predicate="answer['sum'] == sum(data['xs']) and len(answer['audit']) > 0")
        answer = dict(sum=16, audit="Exact")
        approval = dict(accept=True, reason="Recalculated every term.", negative_control=dict(answer, sum=15),
                        positive_control=dict(answer, audit="Verified"), positive_reason="A different wording.")
        result = self.fixture([dict(DESIGN, contract=rule), dict(answer=answer, evidence=[3, 5, 8]), approval])
        self.assertTrue(audit(self.out)["positive_control"])
        self.assertEqual(audit(self.out)["validation_scope"], "witness")
        self.assertEqual(result["findings"]["methods"], [])

    def test_regression_reopens_design_without_disclosing_the_witness(self):
        rule = dict(SUM, answer_schema={"sum": "int", "audit": "str"},
                    predicate="answer['sum'] == sum(data['xs']) and len(answer['audit']) > 0")
        weak = dict(DESIGN, contract=rule)
        answer = dict(sum=16, audit="Sensitive verdict")
        offer = dict(answer=answer, evidence="Private derivation")
        first = dict(accept=False, reason="Opposite statement passes.", counterexample=dict(answer, audit="False"))
        result = self.fixture([weak, offer, first, weak, offer, dict(DESIGN, contract=dict(SUM, answer_schema="int")),
                               compute, check])
        self.assertIn("answer.audit", self.inputs[3]["gap"])
        self.assertIn("recorded negative", self.inputs[5]["gap"])
        self.assertNotIn("Sensitive verdict", encode(self.inputs[5]))
        self.assertEqual(audit(self.out)["design_count"], 3)
        self.assertEqual(len(result["root"]["attempts"]), 2)

    def test_design_must_precede_answer_and_survive_a_pause(self):
        r = self.fixture([compute, dict(DESIGN, answer=16), (DESIGN, 10000)], limit=10100, output=10000)
        self.assertEqual(r["status"], "paused")
        self.assertEqual(r["usage"]["repairs"], 2)
        self.assertNotIn("candidate", r["root"])
        self.assertEqual(len(r["root"]["designs"]), 1)
        first, self.out = self.out, self.base / "next"
        changed = dict(SUM, predicate="answer > 0")
        self.fixture([dict(compute(dict(goal=QUESTION)), contract=changed), compute, check], resume=first)
        self.assertEqual(self.inputs[0]["contract"], SUM)
        self.assertIn("committed", self.inputs[1]["repair"])
        self.assertNotIn("candidate", self.inputs[1])
        self.assertEqual(audit(self.out)["answer"], 16)

    def test_bad_method_reopens_blind_design_before_new_search(self):
        weak = dict(DESIGN, contract=dict(SUM, predicate="answer > 0"))
        rejection = dict(accept=False, reason="Off by one still passes.", counterexample=17)
        r = self.fixture([weak, compute, rejection, {"read": "R"}, DESIGN, compute, check])
        for packet in self.inputs[3:5]:
            self.assertEqual(packet["stage"], "design")
            self.assertFalse({"candidate", "recent", "references", "rejected", "resource"} & packet.keys())
        self.assertIn("only", self.inputs[4]["repair"])
        self.assertEqual(audit(self.out)["design_count"], 2)
        self.assertEqual(len(r["regressions"]), 1)
        self.assertEqual(r["regressions"][0]["answer"], 17)

    def test_correct_answer_with_bad_support_does_not_poison_regressions(self):
        wrong = dict(answer=16, evidence="3 + 5 + 9")
        rejection = dict(accept=False, reason="Last term copied incorrectly.", counterexample=16)
        r = self.fixture([DESIGN, wrong, rejection, compute, check])
        self.assertEqual(r["regressions"], [])
        self.assertEqual(len(r["root"]["attempts"]), 2)
        self.assertEqual(audit(self.out)["answer"], 16)

    def test_validation_prerequisite_uses_the_same_cycle(self):
        sub = dict(problem="Read the first term", success="Integer", data={"xs": [3]}, why="Check units")
        result = self.fixture([dict(need=[sub]), DESIGN, compute, check, DESIGN, compute, check])
        self.assertEqual(self.inputs[1]["stage"], "design")
        self.assertNotIn("candidate", self.inputs[1])
        self.assertEqual(self.inputs[4]["dependencies"][0]["answer"], 3)
        self.assertEqual(result["usage"]["subdivisions"], 1)
        self.assertEqual(audit(self.out)["answer"], 16)

    def test_remaining_tokens_fund_a_shorter_completion(self):
        r = self.fixture([DESIGN, compute, check], limit=10000, output=1000000)
        self.assertEqual(r["status"], "solved")
        self.assertEqual(audit(self.out)["tokens_remaining"], 9850)
        self.assertTrue(all(c["reserved"] <= 10000 for c in r["usage"]["calls"]))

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
            reply = DESIGN if role == "validator" else (compute if role == "researcher" else check)(packet["context"])
            atomic(workers.directory / key / "response.json",
                   encode(dict(request=key, worker="same" if repeated and role != "validator" else role, reply=reply)))
        await task
        return audit(self.out)

    def test_host_keeps_unmeasured_usage_unknown(self):
        receipt = asyncio.run(self.host(False))
        self.assertEqual(receipt["status"], "solved")
        self.assertEqual(receipt["host_decisions"], 3)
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
        self.assertEqual(receipt["role_requests"], {"validator": 1})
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
        self.assertEqual(receipt["role_requests"], {"validator": 1})
        self.assertEqual(receipt["role_decisions"], {})
        self.assertIsNone(receipt["tokens_used"])

    def test_same_host_worker_cannot_self_review(self):
        receipt = asyncio.run(self.host(True))
        self.assertEqual(receipt["stop"], "host_interrupted")
        self.assertEqual(receipt["pending"], "verifying")
        self.assertIn("fresh isolated worker", receipt["reason"])
        self.assertEqual(receipt["role_requests"], {"validator": 1, "researcher": 1, "verifier": 1})
        self.assertEqual(receipt["role_decisions"], {"validator": 1, "researcher": 1})
        # A legacy serial handoff stops at the first envelope failure.
        path = self.out / "report.json"
        record = json.loads(path.read_text())
        for row in record["usage"]["local_calls"]:
            del row["replied"]
        del record["digest"]
        record["digest"] = fingerprint(record)
        path.write_text(encode(record))
        self.assertEqual(audit(self.out)["role_decisions"], {"validator": 1, "researcher": 1})
        self.assertFalse(receipt["replayed"])
