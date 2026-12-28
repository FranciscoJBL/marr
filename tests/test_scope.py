"""Exercise the standalone certificates, independent controls and reuse gates offline."""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from marr import archive
from marr.assurance import assess_controls, calibration_scope
from marr.benchmark import grade
from marr.config import goal
from marr.coordination import Knowledge, fingerprint
from marr.decisions import proof
from marr.engine import Research
from marr.kernel import Invalid, encode
from marr.outcome import audit
from marr.proof import Compiler, Verifier
from marr.replay import pin, replay


SHAPE = {"rows": [["int", "str"]]}
RULE = dict(kind="python", format="Two labelled parts",
            predicate='len(answer["rows"]) == 2 and sum(row[0] for row in answer["rows"]) == data["total"]')
TASK = dict(problem="Split the total into two labelled parts.", data={"total": 13},
            success="Return just rows. Each row contains an integer and a label, in either order of rows.",
            answer_schema=SHAPE)
VALUE = {"rows": [[6, "first"], [7, "second"]]}
ALTERNATIVE = {"rows": list(reversed(VALUE["rows"]))}
INCORRECT = {"rows": [[6, "first"], [6, "second"]]}
CONTROLS = dict(positive_control=ALTERNATIVE, positive_reason="The order of summands is immaterial.",
                negative_control=INCORRECT)


def check(source, contract, answer):
    payload = proof(dict(level=0, goal=source, contract=contract),
                    dict(answer=answer, evidence="ref", refs=[]), {"ref": b'[1]'})
    return Verifier().check(payload, Compiler().build(payload))


class AnswerSchema(unittest.TestCase):
    def test_structure_before_semantics_in_standalone_certificate_and_oracle(self):
        self.assertTrue(check(TASK, RULE, VALUE)[0])
        self.assertEqual(grade(TASK, RULE, VALUE), "correct")
        for answer in (dict(VALUE, note="extra"), {}, {"rows": [[], []]}, {"rows": "rows"},
                       {"rows": [[6, 6], [7, "second"]]}, {"rows": [[6, "first", 0], [7, "second"]]}):
            with self.subTest(answer=answer):
                ok, reason = check(TASK, RULE, answer)
                self.assertFalse(ok)
                self.assertTrue(reason.startswith("Invalid answer shape:"), reason)
                self.assertEqual(grade(TASK, RULE, answer), "incorrect")
        self.assertTrue(check(TASK, RULE, INCORRECT)[1].startswith("Failed clause:"))

    def test_malformed_schema_and_override(self):
        for shape in ("number", [], {"rows": [None]}, 2, {"nested": "boolean"}):
            with self.subTest(shape=shape), self.assertRaises(Invalid):
                goal(dict(TASK, answer_schema=shape))
        with self.assertRaisesRegex(Invalid, "Cannot replace"):
            goal(dict(TASK, contract=dict(RULE, answer_schema={})))
        with self.assertRaisesRegex(Invalid, "Cannot replace"):
            check(TASK, dict(RULE, answer_schema={}), VALUE)

    def test_proposed_schema_closed_adapter_and_raw_claim_types(self):
        rule = dict(RULE, answer_schema=SHAPE)
        source = {"data": TASK["data"]}
        self.assertTrue(check(source, rule, VALUE)[0])
        self.assertFalse(check(source, rule, dict(VALUE, extra=42))[0])
        fold = dict(kind="natural_fold", format="integer")
        data = dict(data={"op": "sum", "terms": [6, 7]}, answer_schema="int")
        self.assertTrue(check(data, fold, 13)[0])
        self.assertIn("Invalid answer shape", check(data, fold, "13")[1])
        claim = dict(kind="claim", format="truth", predicate='answer["value"] == answer["evidence"][0]')
        source = dict(data={}, answer_schema="bool")
        self.assertTrue(check(source, claim, True)[0])
        self.assertIn("Invalid answer shape", check(source, claim, 1)[1])
        self.assertIn("Invalid answer shape", check(dict(source, answer_schema="int"), claim, True)[1])


class Parts:
    offline = True

    def __init__(self, rule, controls):
        self.rule, self.controls = rule, controls

    def ask(self, role, model, ctx):
        total = ctx["goal"]["data"]["total"]
        if role == "researcher":
            a = total // 2
            answer = {"rows": [[a, "first"], [total-a, "second"]]}
            return dict(answer=answer, evidence=[a, total-a], **({} if "contract" in ctx else {"contract": self.rule}))
        x, y = ctx["candidate"]["answer"]["rows"]
        return dict(accept=total-x[0] == y[0], reason="Subtract the first part and check the remainder.",
                    **self.controls)


class Scope(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.path = self.base / "results"
        self.destination = self.base / "pinned.json"

    def solve(self, rule=RULE, controls=CONTROLS, **options):
        return asyncio.run(Research(agents=Parts(rule, controls), output=self.path, **options).run(TASK))

    def test_equivalent_positive_and_semantic_negative_allow_targeted_reuse(self):
        result = self.solve()
        self.assertEqual(result["status"], "solved")
        self.assertEqual(audit(self.path)["validation_scope"], "validator")
        self.assertTrue(audit(self.path)["positive_control"])
        self.assertEqual(replay(TASK, self.path)["validation_scope"], "validator")
        pin(TASK, self.path, self.destination)
        self.assertEqual(json.loads(self.destination.read_text()), dict(TASK, contract=RULE))
        first, self.path = self.path, self.base / "other"
        again = self.solve(reuse_methods=[first])
        self.assertEqual(again["root"]["origin"], "import")
        self.assertEqual(replay(TASK, self.path)["answer"], VALUE)

    def test_representation_specific_predicate_keeps_witness_and_blocks_promotion(self):
        narrow = dict(RULE, predicate=RULE["predicate"] + ' and answer["rows"][0][0] <= answer["rows"][1][0]')
        result = self.solve(narrow)
        self.assertEqual(result["status"], "solved")
        self.assertIs(audit(self.path)["positive_control"], False)
        self.assertEqual(replay(TASK, self.path)["validation_scope"], "witness")
        self.assertEqual(result["findings"]["methods"], [])
        with self.assertRaisesRegex(Invalid, "Witness only"):
            pin(TASK, self.path, self.destination)
        self.assertFalse(self.destination.exists())
        with self.assertRaisesRegex(Invalid, "No reusable validator"):
            Research(agents=Parts(narrow, CONTROLS), reuse_methods=[self.path])

    def test_known_failure_overrides_another_archives_positive_for_the_same_rule(self):
        narrow = dict(RULE, predicate=RULE["predicate"] + ' and answer["rows"][0][0] <= answer["rows"][1][0]')
        self.solve(narrow)
        first, self.path = self.path, self.base / "next"
        other = {"rows": [[5, "first"], [8, "second"]]}
        self.solve(narrow, dict(CONTROLS, positive_control=other, positive_reason="Five plus eight is thirteen."))
        self.assertEqual(audit(self.path)["validation_scope"], "validator")
        knowledge = Knowledge()
        knowledge.load([first], [], [], [self.path])
        self.assertFalse(knowledge.methods)

    def test_absent_control_does_not_promote_but_preserves_exact_witness(self):
        fixed = dict(TASK, contract=RULE)
        result = asyncio.run(Research(agents=Parts(RULE, {}), output=self.path).run(fixed))
        self.assertEqual(result["status"], "solved")
        self.assertEqual(audit(self.path)["validation_scope"], "witness")
        other = Research(agents=Parts(RULE, {}), output=self.base / "again", reuse=[self.path])
        run = asyncio.run(other.run(fixed))
        self.assertEqual(run["usage"]["reused"], 1)
        self.assertEqual(run["root"]["attempts"][-1]["review"]["by"], "verifier")

    def test_no_alternative_and_invalid_controls_cannot_promote(self):
        node = dict(level=0, goal=TASK)
        attempt = dict(contract=RULE, candidate=dict(answer=VALUE))
        only = dict(negative_control=INCORRECT)
        note = dict(only, no_alternative="The representation was fixed externally.")
        self.assertEqual(assess_controls(node, attempt, note, {}, 5, True)["validation_scope"], "witness")
        for bad in (only, dict(CONTROLS, positive_reason=""), dict(CONTROLS, positive_control=VALUE),
                    dict(CONTROLS, positive_control=INCORRECT), dict(CONTROLS, negative_control=ALTERNATIVE),
                    dict(CONTROLS, positive_control={"rows": [[1]]}),
                    dict(CONTROLS, negative_control={"rows": [[6, 6], [6, 7]]}),
                    dict(CONTROLS, positive_control=dict(ALTERNATIVE, ignored="new"))):
            with self.subTest(bad=bad), self.assertRaises(Invalid):
                assess_controls(node, attempt, bad, {}, 5, True)

    def test_calibration_requires_two_distinct_target_positives_and_an_in_shape_negative(self):
        def case(answer, expected=True, total=13):
            return dict(answer=answer, expected=expected, data={"total": total})
        node = dict(target={"goal": TASK})
        def scope(*cases):
            return calibration_scope(node, dict(contract=dict(cases=cases), candidate=dict(answer=RULE)))
        positive, alternative, negative = case(VALUE), case(ALTERNATIVE), case(INCORRECT, False)
        self.assertEqual(scope(positive, alternative, negative), "validator")
        for extra in (positive, case(ALTERNATIVE, total=14), case(dict(VALUE, ignored=1))):
            self.assertEqual(scope(positive, extra, negative), "witness")
        self.assertEqual(scope(positive, alternative, case({}, False)), "witness")

    def test_replay_recomputes_control_even_after_rebinding_archive(self):
        self.solve()
        record = json.loads((self.path / "report.json").read_text())
        root = record["problems"]["R"]
        last = root["attempts"][-1]
        last["positive_control"]["rows"][0][0] += 1
        record["root"] = root
        def save():
            (self.path / "tasks/REPORT.md").write_text(archive.mini(root))
            record["digest"] = fingerprint({k: v for k, v in record.items() if k != "digest"})
            (self.path / "report.json").write_text(encode(record))
        save()
        with self.assertRaisesRegex(Invalid, "detached"):
            replay(TASK, self.path)
        last["review"]["binding"] = archive.binding(root, last)
        save()
        with self.assertRaisesRegex(Invalid, "scope or control changed"):
            replay(TASK, self.path)
