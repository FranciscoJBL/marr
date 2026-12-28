"""A prediction may use an explicit scalar without changing the reviewed witness."""

import unittest

from marr.inquiry import evaluate, inspect, prediction
from marr.kernel import Invalid, verify
from marr.proof import Compiler, Verifier


ANSWER = dict(value=949, ends=[[1, 949]], machines=[[0, 1]])
GOAL = dict(problem="Measure the makespan.", data=dict(limit=967, record=ANSWER))


def outcome(expr, answer=ANSWER):
    return evaluate(prediction(expr), dict(answer=answer, goal=GOAL))["outcome"]


class Predictions(unittest.TestCase):
    def test_scalar_comparisons_preserve_the_rest_of_the_object(self):
        for expr in ["0 < answer <= data['limit'] and answer['ends'][0][1] == 949",
                     "answer == data['record'] and 949 == answer",
                     "answer == 949 and not isint(answer)",
                     "949 == answer == data['record']",
                     "answer['value'] <= 967", "(answer['value'] <= 967) == 1",
                     "0 == (answer > 967)", "(answer <= 967) != 0"]:
            with self.subTest(expr=expr):
                self.assertEqual(outcome(expr), "test_passed")
        self.assertEqual(outcome("answer == 'closed'", {"value": "closed"}), "test_passed")
        self.assertEqual(outcome("(answer <= 967) == 0", 949), "test_failed")
        self.assertEqual(outcome("(answer <= 967) == 0", 968), "test_passed")
        self.assertEqual(outcome("isint(answer) and answer <= 967"), "test_failed")
        self.assertEqual(outcome("answer == data['record']", dict(ANSWER, machines=[])), "test_failed")

    def test_errors_and_other_shapes_remain_inconclusive(self):
        for answer in [{"makespan": 949}, {"value": "949"}, {"value": [949]}, {"value": {"value": 949}}, [949]]:
            with self.subTest(answer=answer):
                self.assertEqual(outcome("answer <= 967", answer), "inconclusive")
        for expr in ["(answer <= 967) == 2", "(answer <= 967) < 1", "(answer <= 967) == '1'",
                     "answer <= 967 and answer['missing'] == 1", "answer <= 967 and 1 // 0 == 0",
                     "answer <= 967 and data['record'] == 949", "answer <= 967 and answer['ends'] == 1",
                     "answer <= 967 and all(i >= 0 for i in range(100000))"]:
            with self.subTest(expr=expr):
                self.assertEqual(outcome(expr), "inconclusive")

    def test_certificate_types_remain_strict_even_with_the_prediction_label(self):
        for expr in ["answer <= 967", "(answer['value'] <= 967) == 1"]:
            payload = dict(level=0, contract=prediction(expr), answer=ANSWER, data={})
            self.assertFalse(verify(payload)["accepted"])
            self.assertFalse(Verifier().check(payload, Compiler().build(payload))[0])

    def test_replay_distinguishes_old_and_new_comparisons(self):
        expr = "(answer <= 967) == 1"
        item = dict(test=GOAL["problem"], subject="P1", binding="review", outcome="inconclusive",
                    reason="Invalid: Cannot compare different types",
                    check=dict(kind="python", format="Prediction", predicate=expr))
        parent = dict(dependencies=["P1"], hypotheses=[item])
        child = dict(level=0, goal=GOAL, status="solved", answer=ANSWER, attempts=[dict(review=dict(binding="review"))])
        inspect(parent, {"P1": child})
        item["check"] = prediction(expr)
        with self.assertRaisesRegex(Invalid, "Changed hypothesis observation"):
            inspect(parent, {"P1": child})
