"""Offline protocol checks for access, repair, scheduling and provenance."""

import asyncio
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from marr import inquiry
from marr.config import Exhausted
from marr.coordination import fingerprint, target_id
from marr.decisions import guidance
from marr.engine import Research
from marr.handoff import Handoff
from marr.kernel import Invalid, encode
from marr.observe import atomic
from marr.replay import checked_findings, replay


RULE = dict(kind="python", format="integer", predicate="answer == data['n']")
GOAL = dict(problem="Read the counter", success="Return the integer in units", data={"n": 5})
FIXED = dict(GOAL, contract=RULE)
NEED = dict(problem="Repeat reading", success="Report the integer", why="Check units")
DESIGN = dict(scope="Counter units", hypothesis="Exact", falsifier="Wrong count", contract=RULE)
CALIBRATION = dict(kind="calibration", format="integer", cases=[
    dict(data=GOAL["data"], answer=v, expected=(v == 5)) for v in [5, 4]])
TEST = dict(hypothesis="Larger than four", check="answer > 4", test=NEED)


def fixture(fixed=True):
    host = Handoff(".", None)
    engine = Research(host.settings(), agents=host)
    engine.started = time.monotonic()
    node = engine.add(dict(level=0, goal=FIXED if fixed else GOAL))
    return engine, node


def send(engine, node, value, role="researcher"):
    ctx = engine.context(node, role)
    asyncio.run(engine.process(node, role, value, role + "-1", ctx))


class Counter:
    offline = True

    def ask(self, role, model, ctx):
        n = ctx["goal"]["data"]["n"]
        if role == "verifier":
            return dict(accept=n == ctx["candidate"]["answer"], reason="Compared with the original reading.")
        return dict(answer=n, evidence="From the counter", contract=RULE)


class RoleProtocol(unittest.TestCase):
    def test_public_spec_and_cited_clarification_exclude_private_work(self):
        e, root = fixture()
        send(e, root, dict(answer=5, evidence="private evidence", hypothesis="private prediction",
                           need=[dict(NEED, why="private intention")]))
        child = e.nodes["P1"]
        for role in ("validator", "researcher"):
            key = e.context(child, role)["specifications"]["R"]["read"]
            send(e, child, dict(read=key, priority="scope"), role)
            extra = child.pop("extra")
            self.assertEqual(extra["priority"], "scope")
            self.assertEqual(json.loads(extra["resource"]["text"]),
                             {k: FIXED[k] for k in ("problem", "success", "contract")})
        self.assertNotIn("private", encode(e.context(child, "validator")))
        send(e, child, dict(clarify=dict(parent="R", question="What units?")), "validator")
        self.assertEqual(e.context(root, "researcher")["question"]["child"], "P1")
        with self.assertRaisesRegex(Invalid, "Quote"):
            send(e, root, dict(definition="private evidence"))
        send(e, root, dict(definition="integer in units"))
        self.assertEqual(len(e.nodes), 2)
        self.assertEqual(e.context(child, "validator")["definitions"][0]["definition"], "integer in units")
        self.assertNotIn("awaiting_definition", child)

    def test_distinct_reasons_and_unbounded_obstacle_remain_separate(self):
        e, root = fixture()
        why = "a" * 13000
        obstacle = "b" * 14000
        send(e, root, dict(need=[dict(NEED, why=why), NEED, NEED], dead_end=obstacle))
        e.attach(root, [dict(NEED, why="Additional check")], obstacle=obstacle)
        request, = e.context(e.nodes["P1"], "researcher")["requests"]
        self.assertEqual(request, dict(parent="R", why=why, obstacle=obstacle,
                                       reasons=[NEED["why"], "Additional check"]))
        with self.assertRaises(Invalid):
            e.attach(root, [dict(NEED, why=" ")])
        self.assertEqual(len(e.nodes), 2)

    def test_action_combinations_reject_before_any_effect(self):
        e, root = fixture()
        before = deepcopy(root)
        for reply in [dict(search="query", answer=5), dict(known_solution={}, artifacts=[]),
                      dict(test="No hypothesis"), dict(check="answer > 0"), dict(answer=5, dead_end="missing"),
                      dict(read="formats", answer=5), dict(answer=5, evidence="x", explanation="y"),
                      dict(artifacts=[], unused=True), dict(need=[dict(NEED, optional=1)])]:
            with self.subTest(reply=reply), self.assertRaises(Invalid):
                send(e, root, reply)
        self.assertEqual(root, before)
        self.assertEqual(e.web.used, 0)
        send(e, root, dict(answer=5, evidence="Counter", hypothesis="Integer", note="Carry", need=[NEED]))
        self.assertEqual(root["candidate"]["answer"], 5)
        self.assertTrue(root["needs_revision"])

    def test_invalid_batch_does_not_consume_candidate_or_files(self):
        e, root = fixture()
        before = deepcopy(root)
        packet = dict(answer=5, evidence="Original reading", hypothesis="Positive",
                      artifacts=[dict(name="x.txt", text="yes")])
        for bad in [dict(need=[NEED, dict(id="P999", why="Missing task")]), dict(refs=["missing"]),
                    dict(need=[NEED], check="unknown < 4"), dict(premises=["P1"])]:
            with self.assertRaises(Invalid):
                send(e, root, dict(packet, **bad))
            self.assertEqual(root, before)
            self.assertFalse(e.blobs or e.attachments.files or e.attachments.total)
        send(e, root, dict(packet, need=[NEED]))
        self.assertEqual(e.attachments.total, 3)
        self.assertEqual(len(root["artifacts"]), 1)

    def test_role_guidance_includes_repairs_and_fixed_input_objections(self):
        e, root = fixture()
        ctx = e.context(root, "researcher")
        self.assertEqual(ctx["origin"], "input")
        self.assertIn("stays fixed", guidance("researcher", ctx))
        send(e, root, dict(invalid_method="Counter may be stale"))
        self.assertEqual(root["objections"][0]["reason"], "Counter may be stale")
        self.assertEqual(root["contract"], RULE)
        self.assertEqual(root["status"], "investigating")
        with self.assertRaises(Invalid):
            send(e, root, dict(contract=dict(RULE, predicate="True")))
        ctx.update(repair="Unknown evidence reference")
        guide = guidance("researcher", ctx)
        for option in ("artifacts", "premises", "optional", "readable evidence", "formats"):
            self.assertIn(option, guide)
        self.assertNotIn('"need"', guidance("verifier", dict(phase="validation")))

    def test_redesign_sees_only_checked_field_names(self):
        e, root = fixture(False)
        rule = dict(RULE, predicate="answer['count'] == data['n']", answer_schema={"count": "int"})
        send(e, root, dict(DESIGN, contract=rule), "validator")
        report = dict(reason="private value", property="units", fields=["count"])
        with self.assertRaises(Invalid):
            send(e, root, dict(invalid_method=dict(report, fields=["undeclared"])))
        self.assertEqual(root["contract"], rule)
        send(e, root, dict(invalid_method=report))
        ctx = e.context(root, "validator")
        self.assertEqual(ctx["missing_property"], dict(property="units", fields=["count"]))
        self.assertNotIn("private value", encode(ctx))
        self.assertIn("private value", encode(root["history"]))

    def test_partial_alias_refs_and_assumptions_revalidate(self):
        e, root = fixture()
        root["author"] = "researcher-1"
        send(e, root, dict(answer=5, evidence="Original reading", assumptions=["No rounding"]))
        e.prepare(root)
        send(e, root, dict(accept=False, reason="Check supports"), "verifier")
        original = root["candidate"]["evidence"]
        send(e, root, dict(explanation="Rechecked"))
        send(e, root, dict(refs=[original]))
        send(e, root, dict(assumptions=["Integer scale"]))
        with self.assertRaises(Invalid):
            send(e, root, dict(answer=6))
        self.assertIn("explanation", guidance("researcher", e.context(root, "researcher")))
        e.prepare(root)
        self.assertEqual(root["status"], "verifying")
        self.assertEqual(len(root["attempts"]), 2)
        self.assertEqual(root["candidate"], dict(answer=5, evidence=fingerprint("Rechecked"),
                                               refs=[original], assumptions=["Integer scale"]))
        self.assertNotIn("review", root["attempts"][-1])

    def test_selected_history_and_continuity_stay_with_investigator(self):
        e, root = fixture()
        for i in range(5):
            e.remember(root, "event", f"Choice {i}")
        send(e, root, TEST)
        send(e, root, dict(note="Check units", observations=["P1"]))
        ctx = e.context(root, "researcher")
        self.assertEqual(ctx["continuity"], "Check units")
        self.assertEqual(ctx["observations"], root["hypotheses"])
        send(e, root, dict(read="history"))
        self.assertIn("Choice 0", root.pop("extra")["resource"]["text"])
        with self.assertRaises(Invalid):
            send(e, root, dict(read="history"), "validator")
        with self.assertRaises(Invalid):
            send(e, root, dict(observations=["P2"]))

    def test_level_preflight_leaves_ordinary_depth_free(self):
        e, current = fixture(False)
        method = dict(purpose="validation", why="Calibrate")
        for _ in range(12):
            key, = e.attach(current, [method])
            current = e.nodes[key]
        with self.assertRaisesRegex(Invalid, "ordinary prerequisite"):
            e.attach(current, [NEED, method])
        self.assertFalse(current["dependencies"])
        for i in range(15):
            key, = e.attach(current, [dict(NEED, problem=f"Ordinary task {i}")])
            current = e.nodes[key]
        self.assertEqual((current["depth"], current["level"]), (27, 0))

    def test_failed_method_requires_changed_revision(self):
        e, root = fixture(False)
        method = dict(purpose="validation", why="Calibrate")
        key, = e.attach(root, [method])
        e.nodes[key].update(status="solved", answer=RULE)
        root["failed_methods"] = [fingerprint(RULE)]
        e.prepare(root)
        self.assertNotIn("contract", root)
        with self.assertRaisesRegex(Invalid, "revision"):
            e.attach(root, [method])
        second, = e.attach(root, [dict(method, revision="Test a change of scale")])
        self.assertNotEqual(key, second)
        updated = dict(RULE, predicate="answer * 10 == data['n']")
        e.nodes[second].update(status="solved", answer=updated)
        e.prepare(root)
        self.assertEqual(root["contract"], updated)
        self.assertEqual(root["method_source"], second)

    def test_prediction_batch_and_late_id_link_preserve_timing(self):
        e, root = fixture()
        next_test = dict(TEST, test=dict(NEED, problem="Third reading"))
        with self.assertRaises(Invalid):
            send(e, root, dict(predictions=[TEST, dict(next_test, check="unknown > 0")]))
        self.assertFalse(root["dependencies"] or root["hypotheses"])
        send(e, root, dict(predictions=[TEST, next_test]))
        self.assertEqual([h["subject"] for h in root["hypotheses"]], ["P1", "P2"])
        child = e.nodes["P1"]
        send(e, child, DESIGN, "validator")
        send(e, child, dict(answer=5, evidence="Counter"))
        send(e, root, dict(TEST, test=dict(id="P1")))
        self.assertEqual([h["timing"] for h in root["hypotheses"]], ["prior", "prior", "exploratory"])
        self.assertEqual(len(e.nodes), 3)
        inquiry.inspect(root, e.nodes)
        root["hypotheses"][-1]["timing"] = "prior"
        with self.assertRaisesRegex(Invalid, "timing"):
            inquiry.inspect(root, e.nodes)

    def test_blind_tree_and_open_measurement_are_distinct(self):
        e, root = fixture()
        send(e, root, dict(TEST, test=dict(NEED, why="Expect five")))
        child = e.nodes["P1"]
        self.assertEqual(root["hypotheses"][0]["mode"], "blind")
        send(e, child, DESIGN, "validator")
        self.assertNotIn("Expect five", encode(e.context(child, "researcher")))
        send(e, child, dict(read="tree"))
        tree = json.loads(child.pop("extra")["resource"]["text"])
        self.assertNotIn("R", tree)
        self.assertNotIn(TEST["check"], encode(tree))
        with self.assertRaisesRegex(Invalid, "Read only"):
            send(e, child, dict(read="R"))
        send(e, root, dict(TEST, test=dict(NEED, problem="Open", mode="open")))
        open_child = e.nodes["P2"]
        self.assertEqual(root["hypotheses"][-1]["mode"], "open")
        send(e, open_child, DESIGN, "validator")
        send(e, open_child, dict(read="tree"))
        self.assertIn(TEST["check"], open_child["extra"]["resource"]["text"])

    def test_unauthorized_blob_cannot_be_laundered_via_refs(self):
        e, root = fixture(False)
        ref = e.store(root, b"private sample")
        key, = e.attach(root, [dict(purpose="validation", why="Select a rule")])
        child = e.nodes[key]
        send(e, child, dict(DESIGN, contract=CALIBRATION), "validator")
        for packet in (dict(read=ref), dict(answer=RULE, refs=[ref]), dict(read=ref)):
            with self.assertRaisesRegex(Invalid, "only"):
                send(e, child, packet)
        self.assertNotIn(ref, child["references"])
        own = e.store(child, b"own proof")
        send(e, child, dict(answer=RULE, refs=[own]))
        self.assertEqual(child["candidate"]["refs"], [own])

    def test_private_pages_and_diagnostics_cannot_cross_roles(self):
        e, root = fixture()
        secret = "draft_marker"
        e.correction(root, Invalid("Free variable: " + secret), {"unknown": secret})
        key = root["extra"]["rejected_id"]
        with self.assertRaises(Invalid):
            send(e, root, dict(read=key), "validator")
        send(e, root, dict(read=key))
        self.assertIn(secret, e.context(root, "researcher")["resource"]["text"])
        self.assertNotIn("resource", e.context(root, "validator"))
        self.assertNotIn(secret, encode(root))
        self.assertNotIn(secret, encode(e.events))

    def test_blind_requester_cannot_receive_a_solution_in_a_question(self):
        e, root = fixture(False)
        send(e, root, dict(need=[NEED]), "validator")
        child = e.nodes["P1"]
        send(e, child, DESIGN, "validator")
        with self.assertRaisesRegex(Invalid, "public field"):
            send(e, child, dict(clarify=dict(parent="R", question="Is 5 the answer?")))
        self.assertNotIn("questions", root)
        send(e, child, dict(clarify=dict(parent="R", question="success")))
        self.assertEqual(e.context(root, "validator")["question"]["question"], "success")

    def test_imported_assumptions_are_in_scope_and_bound_to_attempt(self):
        e, root = fixture()
        target = dict(level=0, goal=dict(problem=NEED["problem"], success=NEED["success"], data=GOAL["data"]))
        link = dict(run="example", node="P2", assumptions=["Use meters", "Exact scale"])
        e.knowledge.offer_method(target_id(target), link, RULE)
        key, = e.attach(root, [NEED])
        child = e.nodes[key]
        child["author"] = "researcher-1"
        self.assertEqual(e.context(child, "researcher")["imported_method"], link)
        choice = dict(answer=5, evidence="Counter", method_assumptions=["Exact scale"])
        with self.assertRaisesRegex(Invalid, "method_reason"):
            send(e, child, choice)
        send(e, child, dict(choice, method_reason="This counter has no length unit."))
        e.prepare(child)
        self.assertEqual(e.context(child, "verifier")["imported_method"], link)
        self.assertEqual(child["attempts"][0]["candidate"]["assumptions"], ["Exact scale"])
        self.assertEqual(child["attempts"][0]["candidate"]["method_assessment"]["source"], link)


class DispatchAndRecovery(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.out = self.base / "run"

    def run_study(self, program, settings=None, **kwargs):
        return asyncio.run(Research(settings, agents=program, output=self.out, **kwargs).run(FIXED))

    def test_reopen_retires_prior_approval_until_another_review(self):
        class Blocked(Counter):
            def ask(self, role, model, ctx):
                if role == "researcher":
                    if ctx["id"] == "R":
                        if not ctx["dependencies"]:
                            return dict(need=[NEED])
                        return dict(dead_end="Await another reading")
                    if ctx["id"] == "P1" and not ctx["dependencies"]:
                        return dict(need=[dict(NEED, problem="Auxiliary reading")])
                    if ctx["id"] == "P2":
                        return dict(dead_end="Counter offline")
                return super().ask(role, model, ctx)

        first = self.run_study(Blocked())
        self.assertEqual(first["status"], "dead_end")
        self.assertEqual(first["problems"]["P1"]["status"], "solved")
        before, self.out = self.out, self.base / "retry"
        result = self.run_study(Counter(), resume=before, reopen=["P2"])
        self.assertEqual(replay(FIXED, self.out)["answer"], 5)
        attempts = result["problems"]["P1"]["attempts"]
        self.assertEqual(attempts[0]["superseded"], 2)
        self.assertEqual(attempts[1]["dependencies"], ["P2"])
        self.assertNotEqual(attempts[0]["review"]["binding"], attempts[1]["review"]["binding"])
        self.assertNotIn("superseded", checked_findings(before)[0]["problems"]["P1"]["attempts"][0])
        with self.assertRaisesRegex(Invalid, "blocked dependencies"):
            asyncio.run(Research(agents=Counter(), resume=before, reopen=["P1"]).run(FIXED))

    def test_optional_branch_can_remain_unfinished_without_becoming_a_premise(self):
        reviewed = threading.Event()

        class Independent(Counter):
            def ask(self, role, model, ctx):
                if ctx["id"] == "P1":
                    if not reviewed.wait(5):
                        raise RuntimeError("Optional work held the root")
                    return dict(note="Await another observation")
                if role == "researcher" and not ctx["dependencies"]:
                    return dict(need=[dict(NEED, optional=True)])
                if role == "verifier":
                    reviewed.set()
                return super().ask(role, model, ctx)

        result = self.run_study(Independent())
        self.assertTrue(reviewed.is_set())
        self.assertEqual(result["problems"]["P1"]["status"], "paused")
        self.assertEqual(result["root"]["attempts"][0]["dependencies"], [])
        self.assertEqual(replay(FIXED, self.out)["answer"], 5)

    def test_review_slots_overlap_and_verify_only_declared_premises(self):
        concurrent = threading.Barrier(2, timeout=5)
        shown = []

        class Independent(Counter):
            def ask(self, role, model, ctx):
                if ctx["id"] == "R":
                    if role == "verifier":
                        shown.append(ctx["premises"])
                    elif not ctx["dependencies"]:
                        return dict(need=[NEED, dict(NEED, problem="Check independently")])
                    else:
                        return dict(super().ask(role, model, ctx), premises=["P1"])
                elif role == "verifier":
                    concurrent.wait()
                return super().ask(role, model, ctx)

        result = self.run_study(Independent(), {"limits": {"max_agents": 4, "max_parallel": 2}})
        self.assertEqual(shown, [["P1"]])
        self.assertEqual(set(result["root"]["attempts"][0]["premises"]), {"P1"})
        self.assertEqual(replay(FIXED, self.out)["answer"], 5)
        calls = result["usage"]["local_calls"]
        self.assertEqual(len({c["agent_id"] for c in calls if c["role"] == "verifier"}), 2)
        self.assertLessEqual(result["usage"]["agents"], 4)

    def test_clarification_releases_the_parent_without_an_extra_node(self):
        class Clarification(Counter):
            def ask(self, role, model, ctx):
                if role == "researcher":
                    if "question" in ctx:
                        return dict(definition="integer in units")
                    if ctx["id"] == "R" and not ctx["dependencies"]:
                        return dict(need=[NEED])
                    if ctx["id"] == "P1" and "definitions" not in ctx:
                        return dict(clarify=dict(parent="R", question="Which unit?"))
                return super().ask(role, model, ctx)

        result = self.run_study(Clarification())
        self.assertEqual(len(result["problems"]), 2)
        self.assertEqual(result["problems"]["P1"]["definitions"][0]["definition"], "integer in units")
        self.assertEqual(replay(FIXED, self.out)["answer"], 5)

    def test_private_repair_survives_resume_but_is_absent_from_exports(self):
        marker = "DRAFT-MARKER-ONLY"

        class InvalidDraft(Counter):
            def ask(self, role, model, ctx):
                if "repair" in ctx:
                    raise Exhausted("Pause on correction")
                return dict(unknown=marker)

        result = self.run_study(InvalidDraft(), {"trace": "metadata"})
        key = result["root"]["extra"]["rejected_id"]
        self.assertNotIn(key, result["knowledge"])
        self.assertNotIn(key, result["root"]["references"])
        self.assertIn(marker, (self.out / ".marr" / "repairs" / key).read_text())
        for path in self.out.rglob("*"):
            if path.is_file() and ".marr" not in path.parts:
                self.assertNotIn(marker.encode(), path.read_bytes(), path)
        seen = []

        class Retry(Counter):
            def ask(self, role, model, ctx):
                if role == "researcher":
                    seen.append(ctx.get("rejected"))
                return super().ask(role, model, ctx)

        before, self.out = self.out, self.base / "retry"
        self.run_study(Retry(), resume=before)
        self.assertEqual(seen, [dict(unknown=marker)])
        self.assertEqual(replay(FIXED, self.out)["answer"], 5)

    def test_input_type_repairs_are_not_transport_or_engine_failures(self):
        class Repair(Counter):
            def ask(self, role, model, ctx):
                if role == "researcher" and not ctx.get("repair"):
                    return dict(read=[])
                return super().ask(role, model, ctx)

        result = self.run_study(Repair())
        self.assertEqual(result["status"], "solved")
        self.assertEqual(result["usage"]["repairs"], 1)
        self.out = self.base / "internal"
        with patch.object(Research, "process", side_effect=TypeError("internal detail")):
            result = self.run_study(Counter())
        self.assertEqual(result["stop_codes"], ["engine_error"])
        self.assertNotIn("internal detail", encode(result))
        self.assertNotIn("Provider", result["root"]["reason"])

    def test_same_worker_can_continue_reads_but_never_change_role_or_node(self):
        seen = []
        (self.out / ".marr").mkdir(mode=0o700, parents=True)
        host = Handoff(self.out, 1, verify_worker=lambda worker, request, body: worker == "reader")

        def answer(path, data):
            atomic(path, data)
            if path.name == "pending.json":
                key = json.loads(data)["request"]
                atomic(path.parent / key / "response.json",
                       encode(dict(request=key, worker="reader", reply={"read": "formats"})))
                seen.append(key)

        with patch("marr.handoff.atomic", side_effect=answer):
            host.ask("researcher", "", dict(id="P1"))
            host.ask("researcher", "", dict(id="P1", formats=True))
            host.ask("researcher", "", dict(id="P1", repair="Check"))
            for role, node in (("verifier", "P1"), ("validator", "P1"), ("researcher", "P2")):
                with self.assertRaisesRegex(Exhausted, "fresh isolated"):
                    host.ask(role, "", dict(id=node, formats=True))
            host.verify_worker = lambda *args: False
            with self.assertRaisesRegex(Exhausted, "Unverified"):
                host.ask("researcher", "", dict(id="P1", formats=True))
        self.assertEqual(len(set(seen)), 7)
