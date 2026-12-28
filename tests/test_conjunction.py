"""Wide predicates keep every clause and share the original interpreter limits."""

import unittest

from marr.decisions import check_proposal, check_spec, lower
from marr.kernel import Invalid
from marr.proof import Compiler, Verifier


def rule(last, prefix="answer == data['n']"):
    return dict(kind="python", format="integer", predicate=" and ".join([prefix] * 160 + [last]))


def verify(spec, answer, level=0):
    payload = dict(level=level, data={"n": 7}, answer=answer, contract=lower(spec, level))
    return Verifier().check(payload, Compiler().build(payload))


class WideCheck(unittest.TestCase):
    def test_final_clause_executes_and_short_circuits_in_order(self):
        self.assertTrue(verify(rule("answer < 8"), 7)[0])
        ok, reason = verify(rule("answer < 7"), 7)
        self.assertFalse(ok)
        self.assertIn("Failed clause: answer < 7", reason)
        self.assertIn("Failed clause:", verify(rule("answer // 0 == 1"), 6)[1])
        self.assertIn("ZeroDivisionError", verify(rule("answer // 0 == 1"), 7)[1])

    def test_no_grammar_or_label_bypass(self):
        for spec in (rule("answer ** 2 == 49"), rule("unknown(answer)"),
                     dict(rule("answer < 8"), predicate=" or ".join(["answer > 0"] * 250 + ["evil(answer)"]))):
            with self.assertRaises(Invalid):
                check_spec(spec, 0)

        with self.assertRaisesRegex(Invalid, "repeats answer labels"):
            check_proposal(lower(rule("answer == 7", "answer == 7"), 0))

    def test_shared_machine_and_calibration(self):
        spec = rule("answer > 0", "all(answer > i - i for i in range(500))")
        self.assertIn("Evaluation budget exhausted", verify(spec, 7)[1])
        calibration = dict(kind="calibration", format="test",
                           cases=[dict(data={"n": 7}, answer=x, expected=x == 7) for x in (7, 6)])
        self.assertTrue(verify(calibration, lower(rule("answer < 8"), 0), 1)[0])
