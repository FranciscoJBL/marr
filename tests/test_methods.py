"""Exercise the certificate process, explicit failures, calibration and the CLI exporter."""

import asyncio
import json
from math import prod
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from marr.engine import Research
from marr.kernel import encode
from marr.proof import Compiler, Verifier


def check(kind, data, answer, *, calibrate=False):
    method = dict(kind=kind, format="witness")
    payload = dict(level=0, data=data, contract=method, answer=answer)
    if calibrate:
        cases = [dict(data=data, answer=a, expected=flag) for a, flag in [(answer, True), (dict(answer, p=[1, 2]), False)]]
        payload.update(level=1, contract=dict(kind="calibration", format="cases", cases=cases), answer=method)
    code = Compiler().build(payload)
    return Verifier().check(payload, code)


class Folding:
    offline = True

    def ask(self, role, model, ctx):
        data = ctx["goal"]["data"]
        terms = data["terms"]
        if role == "researcher":
            answer = (sum if data["op"] == "sum" else prod)(terms)
            return dict(answer=answer, evidence=terms)
        result = terms[-1]
        for x in reversed(terms[:-1]):
            result = result+x if data["op"] == "sum" else result*x
        return dict(accept=result == ctx["candidate"]["answer"], reason="Checked reverse grouping.")


def export_sample(root, op):
    q = dict(problem="Compute the " + op, success="Exact natural result.",
             data=dict(terms=[2, 3, 5, 7, 11], op=op), contract=dict(kind="natural_fold", format="natural"))
    path = root / op
    asyncio.run(Research(agents=Folding(), output=path).run(q))
    (path / "problem.json").write_text(encode(q))
    output = root / (op + ".lean")
    result = json.loads(subprocess.check_output([sys.executable, "-m", "marr", "lean",
                        path / "problem.json", path, "--out", output]))
    return output, result


class Methods(unittest.TestCase):
    def test_exact_sign_ties_and_small_tail(self):
        d = dict(differences=[1, 0, 3, 8, 1, 1])
        a = dict(positive=5, negative=0, p=[1, 16])
        self.assertTrue(check("paired_sign", d, a)[0])
        self.assertTrue(check("paired_sign", d, a, calibrate=True)[0])
        self.assertFalse(check("paired_sign", d, dict(a, p=[1, 32]))[0])
        self.assertIn("No nonzero", check("paired_sign", dict(differences=[0]), a)[1])
        self.assertTrue(check("paired_sign", dict(differences=[-1, 1]),
                              dict(positive=1, negative=1, p=[1, 1]))[0])

    def test_simulation_requires_each_transition(self):
        d = dict(matrix=[[1, 1], [1, 0]], initial=[1, 0], steps=3)
        trace = [[1, 0], [1, 1], [2, 1], [3, 2]]
        self.assertTrue(check("linear_trace", d, trace)[0])
        trace[1][0] += 1
        self.assertFalse(check("linear_trace", d, trace)[0])

    def test_literature_keeps_conflict_and_rejects_duplicate_sources(self):
        d = dict(sources=[dict(id=str(i), group="A", stance=v)
                          for i, v in enumerate(["support", "support", "oppose"])])
        self.assertTrue(check("evidence_table", d, {"A": ["oppose", "support"]})[0])
        self.assertFalse(check("evidence_table", d, {"A": ["support"]})[0])
        d["sources"].append(d["sources"][0])
        self.assertIn("Duplicate", check("evidence_table", d, {})[1])

    def test_lean_export_is_distinct_from_a_lean_verdict(self):
        with TemporaryDirectory() as tmp:
            for op, expected in (("sum", 28), ("product", 2310)):
                output, result = export_sample(Path(tmp), op)
                self.assertFalse(result["lean_checked"])
                self.assertIn(f" = {expected} := by decide", output.read_text())
        self.assertFalse(check("natural_fold", dict(terms=[2, 3], op="sum"), 6)[0])
