"""Exercise the trusted interpreter, standalone bytes and control gates without agents."""

import subprocess
import sys
import unittest
from unittest.mock import patch

from marr.assurance import assess_controls, calibration_scope
from marr.benchmark import grade
from marr.decisions import check_proposal, check_spec, lower, proof
from marr.kernel import Invalid, Machine, bounded
from marr.proof import Compiler, Verifier, digest, matches
from marr.schema import schema


def method(kind, **options):
    return dict(kind=kind, format="test", **options)


def rule(expr, **options):
    return method("python", predicate=expr, **options)


def run(payload):
    return Verifier().inspect(payload, Compiler().build(payload))


def judge(spec, answer, data=None):
    return run(proof(dict(goal=dict(data=data if data is not None else {}), level=0, contract=spec),
                     dict(answer=answer), {}))


def calibrate(spec, cases, target=0):
    return run(dict(level=1, data=target, contract=method("calibration", cases=cases), answer=spec))


class ExactValues(unittest.TestCase):
    def test_exact_quantities_and_missing_observations(self):
        spec = rule("isnull(answer[0]) and answer[1]['unit'] == data and answer[1]['value'][0] == -3",
                    answer_schema=["null", "quantity"])
        quantity = dict(value=[-3, 4], unit="m")
        self.assertTrue(judge(spec, [None, quantity], "m")["accepted"])
        self.assertEqual(judge(spec, [None, quantity], "cm")["code"], "rejected")
        for bad in ([1, 0], [1, -1], [2, 4], [True, 1], [0, 2], [1]):
            self.assertEqual(judge(spec, [None, dict(quantity, value=bad)], "m")["code"], "invalid_shape")
        self.assertEqual(judge(spec, [None, dict(quantity, unit=" ")], "m")["code"], "invalid_shape")
        for value in (0.125, 2**4096, "x"*16385):
            with self.assertRaises(Invalid):
                bounded(value)
        self.assertEqual(bounded(2**4096-1), 2**4096-1)

    def test_boolean_is_never_a_number(self):
        spec = rule("isbool(answer) and answer == data", answer_schema="bool")
        self.assertIs(check_spec(spec, 0), spec)
        self.assertEqual(judge(spec, False, False)["code"], "accepted")
        self.assertEqual(judge(spec, 0, False)["code"], "invalid_shape")
        self.assertEqual(grade(dict(data=True), spec, True), "correct")
        self.assertEqual(judge(rule("answer + 1 == 2"), True)["code"], "invalid_input")
        self.assertEqual(judge(rule("answer == data"), [{"a": True}], [{"a": 1}])["code"], "rejected")
        self.assertEqual(judge(rule("answer <= data"), [True], [1])["code"], "invalid_input")
        self.assertEqual(judge(rule("answer == data"), True, 1)["code"], "invalid_input")

    def test_list_length_optional_fields_and_discriminator(self):
        row = {"$type": "variant", "tag": "status", "cases": {"absent": {}, "read": {"flag": "bool"}}}
        items = {"$type": "list", "items": row, "min": 1, "max": 1}
        spec = rule("len(answer['rows']) == 1", answer_schema={
            "$type": "object", "required": {"rows": items}, "optional": {"note": "str"}})
        self.assertTrue(judge(spec, dict(rows=[dict(status="absent")]))["accepted"])
        self.assertTrue(judge(spec, dict(rows=[dict(status="read", flag=False)], note="OK"))["accepted"])
        for bad in ([], [dict(status="read")], [dict(status="absent", flag=True)],
                    [dict(status="other")], [dict(status="read", flag=0)], [dict(status="absent")]*2):
            self.assertEqual(judge(spec, dict(rows=bad))["code"], "invalid_shape")
        for malformed in (dict(items, min=2), dict(items, min=False), dict(items, n=1),
                          dict(row, cases={"read": {"status": "str"}}),
                          {"$type": "object", "required": {"k": "int"}, "optional": {"k": "str"}}):
            with self.assertRaises(Invalid):
                schema(malformed)
        # A legacy field literally named $type still has its ordinary meaning.
        self.assertTrue(judge(rule("answer['$type'] == 'x'", answer_schema={"$type": "str"}),
                              {"$type": "x"})["accepted"])


TOURNAMENT = """
len(answer) == data['rounds'] and data['groups'] * data['size'] == data['players']
and all(len(r) == data['groups']
        and all(len(g) == data['size'] and all(isint(v) and 0 <= v < data['players'] for v in g) for g in r)
        and distinct(v for g in r for v in g) for r in answer)
and distinct(a*data['players']+b for r in answer for g in r for a in g for b in g if a < b)
"""


class Predicates(unittest.TestCase):
    def test_membership_has_exact_types_and_cost(self):
        spec = rule("'key' in data and answer not in data['key'] and answer in range(4)")
        self.assertTrue(judge(spec, 1, {"key": [True, 2]})["accepted"])
        self.assertEqual(judge(spec, 1, {"key": [1]})["code"], "rejected")
        self.assertTrue(judge(rule("answer in data"), "cd", "abcd")["accepted"])
        self.assertEqual(judge(rule("answer in data"), True, 1)["code"], "invalid_input")
        result = judge(rule("all(answer not in data for x in range(1000))"), -1, list(range(1000)))
        self.assertEqual((result["code"], result["steps"]), ("budget", Machine.budget))

    def test_unpacking_and_scope(self):
        spec = rule("sum(x*y for x,y in answer if x < y) == data")
        self.assertTrue(judge(spec, [[2, 4], [5, 3]], 8)["accepted"])
        self.assertEqual(judge(spec, [[2]], 8)["code"], "invalid_input")
        for name in ("answer,y", "data,y", "x,x", "x,*y", "sum,y", "x,(y,z)"):
            with self.assertRaises(Invalid):
                check_spec(rule(f"all(x < y for {name} in answer)"), 0)
        for expr in ("all(x < y for x,y in answer) and x == 1", "answer == (1, 2)",
                     "any(x for x in answer if 1) or __import__('os')"):
            with self.assertRaises(Invalid):
                check_spec(rule(expr), 0)

    def test_distinct_pairs_in_one_pass(self):
        # The circle method yields ten disjoint matchings on 32 participants.
        players = list(range(32))
        rounds = []
        for _ in range(10):
            rounds.append([[players[i], players[-i-1]] for i in range(16)])
            players[1:] = [players[-1], *players[1:-1]]
        data = dict(rounds=10, players=32, groups=16, size=2)
        result = judge(rule(TOURNAMENT), rounds, data)
        self.assertTrue(result["accepted"], result)
        self.assertLess(result["steps"], Machine.budget)
        rounds[-1] = [list(reversed(pair)) for pair in rounds[0]]
        self.assertEqual(judge(rule(TOURNAMENT), rounds, data)["code"], "rejected")
        self.assertEqual(judge(rule("distinct(answer)"), [[1]])["code"], "invalid_input")

    def test_wide_boolean_order_and_scope(self):
        for join, data in ((" and ", True), (" or ", False)):
            prefix = ["data"] * 700
            spec = rule(join.join(prefix + ["answer", "1 // 0 == 0"]))
            self.assertEqual(judge(spec, not data, data)["accepted"], not data)
            direct = run(dict(level=0, contract=spec, data=data, answer=not data))
            self.assertEqual(direct["code"], "rejected" if data else "accepted")
            error = judge(spec, data, data)
            self.assertEqual(error["path"], ["predicate", 701])
            self.assertEqual(error["code"], "invalid_input")
            with self.assertRaises(Invalid):
                check_spec(rule(join.join(prefix + ["answer", "bad(answer)"])), 0)
            with self.assertRaises(Invalid):
                check_spec(rule(join.join(prefix)), 0)
            with self.assertRaises(Invalid):
                check_proposal(lower(rule(join.join(["answer == 1"]*250)), 0))
        self.assertEqual(judge(rule(" and ".join(["data"]*700 + ["answer"])), False, True)["path"],
                         ["predicate", 700])


class Adapters(unittest.TestCase):
    def test_closed_set_for_unreachable_vertices_is_opt_in(self):
        graph = dict(vertices=5, starts=[0, 3], ends=[4], edges=[[0, 1, 0], [1, 2, 1], [2, 0, 0]])
        cert = dict(unreachable=[0, 1, 2, 3])
        spec = method("shortest_path", allow_unreachable=True)
        self.assertTrue(judge(spec, cert, graph)["accepted"])
        self.assertEqual(judge(method("shortest_path"), cert, graph)["code"], "invalid_shape")
        for vertices in ([0, 1, 2], [0, 3], [0, 1, 2, 3, 4]):
            self.assertEqual(judge(spec, dict(unreachable=vertices), graph)["code"], "rejected")
        self.assertEqual(judge(spec, cert, dict(graph, edges=graph["edges"]+[[2, 4, 0]]))["code"], "rejected")
        with self.assertRaises(Invalid):
            check_spec(dict(spec, allow_unreachable=1), 0)

    def test_signed_integer_expressions_charge_intermediates(self):
        spec = method("integer_expression")
        data = dict(expression=dict(op="sum", terms=[dict(op="product", terms=[-3, 4]),
                                                       dict(op="sum", terms=[]), dict(op="product", terms=[])]))
        self.assertTrue(judge(spec, -11, data)["accepted"])
        self.assertEqual(judge(spec, -12, data)["code"], "rejected")
        self.assertEqual(judge(spec, 0, dict(expression=dict(op="product", terms=[2**4095, 2, 0])))["code"],
                         "invalid_input")
        self.assertEqual(judge(spec, 0, dict(expression=dict(op="exec", terms=[])))["code"], "invalid_input")
        self.assertTrue(judge(spec, 100, dict(expression=dict(op="sum", terms=[1]*100)))["accepted"])
        self.assertEqual(judge(method("natural_fold"), 0, dict(op="sum", terms=[]))["code"], "invalid_input")

    def test_final_vector_keeps_the_full_recalculation(self):
        spec = method("linear_trace", output="final")
        data = dict(initial=[1, 0], matrix=[[0, 1], [1, 0]], steps=10001)
        result = judge(spec, [0, 1], data)
        self.assertTrue(result["accepted"])
        self.assertEqual(result["steps"], 40004)
        self.assertEqual(judge(spec, [1, 0], data)["code"], "rejected")
        self.assertEqual(judge(method("linear_trace"), [0, 1], data)["code"], "invalid_shape")
        self.assertEqual(judge(spec, [0, 1], dict(data, steps=10**20))["code"], "budget")
        self.assertTrue(judge(spec, [1, 0], dict(data, steps=0))["accepted"])
        self.assertEqual(judge(spec, [0], dict(initial=[2**4095], matrix=[[2]], steps=2))["code"], "invalid_input")

    def test_format_failures_never_count_as_negative_controls(self):
        graph = dict(vertices=2, starts=[0], ends=[1], edges=[[0, 1, 1]])
        path = dict(distance=1, path=[0, 1], potential=[0, 1])
        sign = dict(positive=1, negative=0, p=[1, 1])
        for kind, data, valid, malformed, false in (
                ("shortest_path", graph, path, dict(path, distance="1"), dict(path, distance=2)),
                ("natural_fold", dict(op="sum", terms=[1, 2]), 3, -1, 2),
                ("paired_sign", dict(differences=[1]), sign, dict(sign, p=[1, True]), dict(sign, p=[1, 2])),
                ("linear_trace", dict(initial=[1], matrix=[[2]], steps=1), [[1], [2]], [[1], ["2"]], [[1], [1]]),
                ("evidence_table", dict(sources=[dict(id="a", group="g", stance="support")]),
                 dict(g=["support"]), dict(g=[0]), dict(g=["oppose"]))):
            with self.subTest(kind=kind):
                spec = method(kind)
                node = dict(level=0, goal=dict(data=data), contract=spec)
                attempt = dict(contract=spec, candidate=dict(answer=valid), design="before")
                with self.assertRaisesRegex(Invalid, "not a rejected"):
                    assess_controls(node, attempt, dict(negative_control=malformed), {}, 5, True)
                self.assertIn("negative_control", assess_controls(node, attempt, dict(negative_control=false), {}, 5, True))
                result = calibrate(spec, [dict(data=data, answer=valid, expected=True),
                                          dict(data=data, answer=malformed, expected=False)])
                self.assertEqual(result["code"], "invalid_shape")
                self.assertEqual(result["path"][:2], ["cases", 1])


class ScopeAndDiagnostics(unittest.TestCase):
    def test_calibration_coverage_and_shared_budget(self):
        cases = [dict(data=0, answer=i, expected=i%2 == 0) for i in range(40)]
        spec = rule("answer % 2 == data")
        result = calibrate(spec, cases + [cases[0]])
        self.assertTrue(result["accepted"])
        self.assertIn("duplicate", result["reason"])
        self.assertEqual(result["calibration"], dict(total=41, distinct=40, duplicates=1, positive=20, negative=20,
                                                      target_positive=20, target_negative=20))
        with self.assertRaisesRegex(Invalid, "Contradictory"):
            calibrate(spec, cases + [dict(cases[0], expected=False)])
        costly = rule("all(i >= 0 for i in range(5000)) and answer % 2 == data")
        self.assertEqual(calibrate(costly, cases)["code"], "budget")

    def test_claim_examples_must_be_presentable_and_relevant(self):
        ref = digest(b"evidence")
        blobs = {ref: b"evidence"}
        for goal in (dict(data=1), dict(data=1, answer_schema="bool")):
            def scope(refs, negative=0, second="b", evidence="a", available=blobs):
                cases = [dict(data=1, expected=flag, answer=dict(value=v, evidence=e, refs=refs))
                         for flag, v, e in [(True, 1, evidence), (True, 1, second), (False, negative, "bad")]]
                spec = method("claim", predicate="answer['value'] == data and answer['evidence'] != 'bad'")
                attempt = dict(candidate=dict(answer=spec), contract=method("calibration", cases=cases))
                return calibration_scope(dict(target=dict(goal=goal)), attempt, available)
            for refs in (0, "ref", [1], ["unknown"]):
                self.assertEqual(scope(refs, negative=1), "witness")
            self.assertEqual(scope([], negative=1, second=" "), "witness")
            self.assertEqual(scope([ref], negative=1, available={}), "witness")
            self.assertEqual(scope([ref], negative=1, evidence=None), "witness")
            self.assertEqual(scope([], negative=0), "witness")
            self.assertEqual(scope([ref], negative=1), "validator")

    def test_structured_paths_and_invalid_process_output(self):
        key = "x"*400
        result = judge(rule("answer == data", answer_schema={key: ["int"]}), {key: ["wrong"]})
        self.assertEqual(result["path"], ["answer", key, 0])
        self.assertEqual(result["code"], "invalid_shape")
        self.assertLess(len(result["reason"]), len(key))
        payload = dict(level=0, data=0, answer=0, contract=rule("answer == data"))
        for stdout in (b"bad", b'{"accepted":true}', b'{"accepted":false,"reason":"Failed clause:"}'):
            with patch("marr.proof.subprocess.run", return_value=subprocess.CompletedProcess([], 0, stdout)):
                self.assertEqual(run(payload)["code"], "invalid_result")
        with patch("marr.proof.subprocess.run", side_effect=subprocess.TimeoutExpired(sys.executable, 1)):
            self.assertEqual(run(payload)["code"], "timeout")

    def test_frozen_certificates_require_exact_bytes(self):
        for spec, answer, data in ((rule("answer == data"), 2, 2),
                                   (method("natural_fold"), 2, dict(op="sum", terms=[2])),
                                   (lower(rule(" and ".join(["answer == data"]*250)), 0), 2, 2)):
            payload = dict(level=0, data=data, answer=answer, contract=spec, answer_schema="int")
            frozen = Compiler().build(payload, legacy=True)
            self.assertNotEqual(frozen, Compiler().build(payload))
            self.assertTrue(matches(payload, frozen))
            self.assertTrue(Verifier().inspect(payload, frozen)["accepted"])
            with patch("marr.proof.subprocess.run") as proc:
                self.assertEqual(Verifier().inspect(payload, frozen+b"\n")["code"], "code_mismatch")
                self.assertEqual(Verifier().inspect(dict(payload, answer=3), frozen)["code"], "code_mismatch")
                proc.assert_not_called()
