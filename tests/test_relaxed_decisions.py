"""Verify that optional detail never confers review authority or reveals a blind answer."""

import asyncio
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from marr import design
from marr.coordination import fingerprint
from marr.delivery import deliver, unpack
from marr.engine import Research
from marr.evidence import Discovery
from marr.kernel import Invalid, encode
from marr.replay import checked_findings
from marr.review import resolutions, validate, withdraw
from marr.wire import loads, packet
from test_dispatch import RANGE, Range
from test_relaxed_roles import DESIGN, NEED, RULE, fixture, send


class Commitments(unittest.TestCase):
    def test_measure_before_calculation_and_method_notes(self):
        engine, node = fixture(False)
        declared = dict(measure="data['n']", scope="One instrument", method_notes=dict(units="counts"))
        for forbidden in (dict(answer=5), dict(evidence=5), dict(method_notes=dict(answer="5"))):
            with self.assertRaises(Invalid):
                send(engine, node, dict(declared, **forbidden), "validator")
        self.assertNotIn("designs", node)
        send(engine, node, declared, "validator")
        record, = node["designs"]
        self.assertEqual((record["scope"], record["after"]), ("One instrument", 0))
        self.assertEqual(record["hypothesis"], node["goal"]["success"])
        self.assertEqual(node["candidate"]["answer"], 5)
        self.assertEqual(design.brief(node)["method_notes"], dict(units="counts"))
        validate(engine, node)
        self.assertEqual(node["status"], "verifying")
        self.assertEqual(node["attempts"][0]["design"], fingerprint(record))
        design.inspect(node)

    def test_structured_obstacle_does_not_pass_a_candidate(self):
        engine, node = fixture(False)
        request = dict(need=[NEED], obstacle=dict(category="units", reason="Check instrument units"))
        with self.assertRaises(Invalid):
            send(engine, node, dict(request, answer=5), "validator")
        self.assertEqual(node["dependencies"], {})
        send(engine, node, request, "validator")
        self.assertIn("Check instrument units", node["dependencies"]["P1"]["obstacle"])
        self.assertEqual(node["design_dependencies"], ["P1"])

    def test_exploration_cannot_certify_or_rewrite_the_criterion(self):
        engine, node = fixture(False)
        engine.web = Discovery({"provider": "crossref"})
        engine.web.fetch = Mock(side_effect=[{"items": ["original"]}, {"items": ["exploratory"]}])
        fields = dict(hypothesis="Data recorded", falsifier="Wrong source", scope="Domestic")
        send(engine, node, dict(fields, search="primary"), "validator")
        with self.assertRaises(Invalid):
            send(engine, node, dict(fields, scope="Abroad", search="second"), "validator")
        send(engine, node, dict(fields, scope="Abroad", exploratory=True, search="second"), "validator")
        self.assertEqual(node["retrieval_design"]["scope"], "Domestic")
        self.assertEqual(node["exploratory_design"]["scope"], "Abroad")
        self.assertEqual(engine.context(node, "validator")["exploratory_results"], [node["searches"][1]])
        engine.web.assess = Mock(return_value=dict(score=0, reason="Not matched"))
        with self.assertRaises(Invalid):
            send(engine, node, dict(known_solution={}), "validator")
        self.assertEqual(engine.web.assess.call_args.args[1], [node["searches"][0]])
        design.inspect(node)
        with self.assertRaises(Invalid):
            design.inspect(dict(node, exploratory_searches=[0]))

    def test_inconclusive_method_allows_new_check_and_preserves_the_original(self):
        for pinned in (False, True):
            engine, node = fixture(pinned)
            if not pinned:
                send(engine, node, DESIGN, "validator")
            node["author"] = "researcher-1"
            engine.candidate(node, dict(answer=5, evidence="Recorded independently"))
            retained = deepcopy(node["candidate"])
            outcome = dict(accepted=False, code="budget", reason="Localized diagnostic", steps=9, path=[])
            with patch("marr.review.Verifier.inspect", return_value=outcome):
                validate(engine, node)
            self.assertEqual(node["attempts"][0]["diagnostic"]["code"], "budget")
            self.assertEqual(node["candidate"], retained)
            if pinned:
                self.assertEqual(node["contract"], RULE)
            else:
                self.assertNotIn("contract", node)
                self.assertNotIn("candidate", engine.context(node, "validator"))
                send(engine, node, dict(DESIGN, contract=dict(RULE, predicate="data['n'] == answer")), "validator")
                engine.prepare(node)
                self.assertEqual(node["status"], "verifying")
                self.assertEqual(node["candidate"], retained)

    def test_rejected_dependency_is_identified_by_rule(self):
        engine, node = fixture(False)
        node.update(origin="dependency", method_source="P1", contract=RULE)
        withdraw(engine, node)
        self.assertEqual(node["failed_methods"], [fingerprint(RULE)])
        self.assertNotIn("method_failed", node)
        self.assertNotIn(fingerprint(dict(RULE, predicate="data['n'] == answer")), node["failed_methods"])

    def test_reviewer_can_identify_missing_check_but_cannot_dispatch_or_accept_it(self):
        engine, node = fixture()
        node["author"] = "researcher-1"
        engine.candidate(node, dict(answer=5, evidence="A reading"))
        validate(engine, node)
        reply = dict(reason="Check calibration", missing_check="Compare the calibration record")
        for extra in (dict(accept=True), dict(accept=False, need=[NEED])):
            with self.assertRaises(Invalid):
                engine.verdict(node, dict(reply, **extra))
        engine.verdict(node, dict(reply, accept=False))
        self.assertEqual(engine.context(node, "researcher")["missing_check"], reply["missing_check"])
        self.assertEqual(node["dependencies"], {})
        self.assertEqual(node["status"], "investigating")

    def test_disputes_are_a_set_with_reviewable_reasons(self):
        disputed = [dict(id="a"), dict(id="b")]
        for bad in (["a"], ["a", "a"], ["b", "a", "c"], {"a": "one", "b": ""}):
            with self.assertRaises(Invalid):
                resolutions(disputed, dict(resolve=bad), "shared")
        self.assertEqual(list(resolutions(disputed, dict(resolve=["b", "a"]), "shared")), ["a", "b"])
        self.assertEqual(resolutions(disputed, dict(resolve={"b": "two", "a": "one"}), "overall")["a"], "one")

    def test_counterexample_uses_real_deadline_and_timeout_is_inconclusive(self):
        for timeout in (1, 9):
            engine, node = fixture()
            engine.cfg["limits"]["verify_seconds"] = timeout
            node["author"] = "researcher-1"
            engine.candidate(node, dict(answer=5, evidence="Recorded"))
            validate(engine, node)
            with patch("marr.review.Verifier.inspect", return_value=dict(code="timeout", accepted=False)) as verify:
                with self.assertRaisesRegex(Invalid, "inconclusive"):
                    engine.verdict(node, dict(accept=False, counterexample=4, reason="Check"))
            self.assertEqual(verify.call_args.args[-1], timeout)
            self.assertNotIn("review", node["attempts"][-1])


class Delivery(unittest.TestCase):
    def test_consulted_is_not_necessarily_a_premise(self):
        class OnePremise(Range):
            def ask(self, role, model, ctx):
                reply = super().ask(role, model, ctx)
                if ctx["id"] == "R" and role == "researcher" and "answer" in reply:
                    # Recompute the minimum directly. Only the maximum is a premise.
                    hi = ctx["dependencies"][0]["answer"]
                    reply.update(premises=["P1"], evidence=[hi], answer=hi - min(ctx["goal"]["data"]["n"]))
                return reply

        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "run"
            record = asyncio.run(Research(agents=OnePremise(), output=out).run(RANGE))
            self.assertEqual(record["status"], "solved")
            attempt = record["root"]["attempts"][-1]
            self.assertEqual(attempt["consulted"], ["P1", "P2"])
            self.assertEqual(attempt["dependencies"], ["P1"])
            self.assertEqual(list(attempt["premises"]), ["P1"])
            checked_findings(out)

    def test_essential_fields_survive_and_context_is_scoped(self):
        engine, node = fixture()
        recent = ["reading" * 1000]
        ctx = dict(id="R", dependencies=[], contract=RULE, goal=node["goal"], recent=recent)
        fits = lambda: len(packet(ctx).encode()) < 700
        deliver(ctx, {}, {}, 90, fits, lambda raw: engine.round.reference("R", "researcher", raw))
        self.assertTrue(fits())
        self.assertEqual(ctx["contract"], RULE)
        key = ctx["recent"]["read"]
        for target, role in (("P1", "researcher"), ("R", "validator")):
            with self.assertRaises(Invalid):
                engine.round.context_page(target, role, key)
        engine.read(node, "researcher", dict(read=key, priority="requests"), ctx)
        self.assertEqual(loads(unpack(node["extra"]["resource"])), recent)
        self.assertNotIn(key, engine.blobs)

    def test_explicit_priority_changes_what_fits(self):
        data = {"v": [1, 2, 3]}
        raw = encode(data).encode()
        nodes = {"P1": dict(answer=99)}
        for preferred in ("answers", "evidence"):
            ctx = dict(priority=preferred, candidate=dict(evidence_id="K", evidence={"read": "K"}),
                       dependencies=[dict(id="P1", answer={"read": "P1"})])
            deliver(ctx, {"K": raw}, nodes, len(raw), lambda: True)
            self.assertEqual(ctx["dependencies"][0]["answer"] == 99, preferred == "answers")
            self.assertEqual(ctx["candidate"]["evidence"] == data, preferred == "evidence")

    def test_shared_dependency_does_not_forward_prior_motives_to_blind_redesign(self):
        engine, node = fixture(False)
        send(engine, node, DESIGN, "validator")
        send(engine, node, dict(need=[dict(NEED, why="PRIVATE_MOTIVE")]))
        send(engine, node, dict(invalid_method="Check units"))
        send(engine, node, dict(need=[NEED]), "validator")
        ctx = engine.context(node, "validator")
        deliver(ctx, engine.blobs, engine.nodes, 16384, lambda: True)
        self.assertNotIn("PRIVATE_MOTIVE", encode(ctx))

    def test_complete_utf8_character_can_be_cheaper_than_one_byte(self):
        from marr.delivery import page
        raw = "€a".encode()
        ctx = dict(id="R", dependencies=[], resource=page("x", 0, 4, raw))
        limit = len(packet(dict(ctx, resource=page("x", 0, 4, raw[:3]))).encode())
        deliver(ctx, {}, {}, 4, lambda: len(packet(ctx).encode()) <= limit)
        self.assertEqual(ctx["resource"]["text"], "€")
        self.assertEqual(ctx["resource"]["next_offset"], 3)

    def test_previous_method_cannot_waive_the_new_assumptions(self):
        from marr.proof import digest
        engine, node = fixture(False)
        node.update(contract=RULE, origin="import", imported_method=dict(assumptions=["New terms"]))
        raw = b'"Original evidence"'
        key = digest(raw)
        old = dict(answer=5, assumptions=["Previous terms"], evidence=key, refs=[],
                   method_assessment=dict(source={"assumptions": ["Previous terms"]}, applies=["Previous terms"]))
        engine.import_witness(node, (dict(run="old", node="R"), 5), (old, {key: raw}))
        engine.prepare(node)
        self.assertEqual(node["candidate"]["assumptions"], ["Previous terms", "New terms"])
        self.assertEqual(node["candidate"]["method_assessment"]["source"], node["imported_method"])
