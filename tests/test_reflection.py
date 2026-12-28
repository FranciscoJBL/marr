"""Match fresh experiments to hypotheses without disclosing the source material."""

import asyncio
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from marr.coordination import fingerprint
from marr.engine import Research
from marr.kernel import Invalid, encode
from marr.onboarding import resource
from marr.reflection import reflect
from marr.study import Researchers
from test_v1 import Triangular


CENSUS = resource("census")
QUESTION = json.loads((CENSUS / "problem.json").read_text())
SERIES = dict(problem="A private summation question.", success="Compute the sum through n.", data={"n": 24})
SIZE = len(encode(list(range(1, SERIES["data"]["n"] + 1))))


class FixedPages(Triangular):
    """This reviewer chooses small pages even when the entire witness fits."""

    def ask(self, role, model, ctx):
        reply = super().ask(role, model, ctx)
        if "read" in reply:
            reply["length"] = 16
        return reply


class Reflection(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)

    def run_case(self, name, window=32, *, study=False, question=None, agents=None, slots=2, **kwargs):
        dest = self.base / name
        agents = agents or (Researchers(CENSUS) if study else Triangular())
        settings = agents.settings() if study else {}
        settings.setdefault("limits", {}).update(evidence_bytes=window, max_agents=slots)
        engine = Research(settings, agents=agents, output=dest, **kwargs)
        result = asyncio.run(engine.run(question or (QUESTION if study else SERIES)))
        if slots >= 2:
            self.assertEqual(result["status"], "solved")
        return dest

    def test_prediction_precedes_pair_and_only_counts_fresh_runs(self):
        source = self.run_case("discovery")
        observations = reflect([source])
        proposal, = observations["experiments"]
        self.assertEqual(proposal["status"], "untested")
        self.assertEqual(proposal["design"]["trial"], SIZE)
        self.assertEqual(proposal["design"]["control"], 32)
        self.assertEqual(proposal["evidence"][0]["pages"], 4)
        self.assertNotIn(SERIES["problem"], encode(observations))
        self.assertNotIn(str(self.base), encode(observations))
        control, trial = self.run_case("control"), self.run_case("trial", SIZE)
        result, = reflect([source], [control, trial])["experiments"]
        self.assertEqual(result["id"], proposal["id"])
        self.assertEqual(result["status"], "supported")
        self.assertEqual(result["result"]["decisions"], -3)
        repeated, = reflect([source], [source, trial])["experiments"]
        self.assertEqual(repeated["result"], "overlapping_runs")

    def test_contrast_learns_an_intermediate_window_and_holds_it_out(self):
        small, medium = self.run_case("s"), self.run_case("m", 48)
        # The intermediate setting still pages the witness. It comes from observations.
        plans = reflect([small, medium])["experiments"]
        learned, = [p for p in plans if p["design"]["trial"] == 48]
        self.assertEqual(learned["design"]["control"], 32)
        self.assertEqual(learned["status"], "untested")
        self.assertEqual(len(learned["evidence"]), 2)
        self.assertEqual(plans, reflect([medium, small])["experiments"])
        pair = [self.run_case("another"), self.run_case("another-m", 48)]
        verdicts = reflect([small, medium], pair)["experiments"]
        self.assertEqual([p["status"] for p in verdicts if p["id"] == learned["id"]], ["supported"])
        other = self.run_case("other", 48, slots=3)
        self.assertFalse([p for p in reflect([small, other])["experiments"] if p["design"]["trial"] == 48])

    def test_larger_window_does_not_help_a_fixed_page_reviewer(self):
        paths = [self.run_case(f"run{i}", w, agents=FixedPages()) for i, w in enumerate([32, 32, SIZE])]
        result, = reflect(paths[:1], paths[1:])["experiments"]
        self.assertEqual(result["status"], "not_supported")
        self.assertEqual(result["result"]["decisions"], 0)

    def test_changed_budget_criterion_input_and_incomplete_work_are_inconclusive(self):
        source = self.run_case("discovery")
        control = self.run_case("control")
        changes = [dict(slots=3), dict(question=dict(SERIES, success="Check the sum exactly.")),
                   dict(question=dict(SERIES, data={"n": 26})), dict(slots=1)]
        for i, options in enumerate(changes):
            trial = self.run_case(str(i), SIZE, **options)
            result, = reflect([source], [control, trial])["experiments"]
            self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(reflect([trial])["sources"][0]["excluded"], "unfinished")

    def test_copied_input_and_resume_are_not_new_observations(self):
        first = self.run_case("a", study=True)
        copy = self.base / "copy"
        shutil.copytree(first, copy)
        report = reflect([first, first, copy])
        self.assertEqual(len(report["sources"]), 1)
        self.assertEqual(report["experiments"], [])
        paused = self.run_case("paused", slots=1)
        resumed = self.run_case("next", resume=paused)
        summary = reflect([resumed])
        self.assertEqual(summary["sources"][0]["excluded"], "resumed")
        self.assertEqual(summary["experiments"], [])

    def test_prior_work_is_rechecked_and_the_specific_source_matters(self):
        a, b, control = [self.run_case(name, study=True) for name in ("first", "second", "control")]
        proposal, = reflect([a, b])["experiments"]
        self.assertEqual(reflect([b, a])["experiments"], [proposal])
        self.assertEqual(proposal["design"]["factor"], "reuse")
        donor = next(path for path in (a, b)
                     if fingerprint(json.loads((path / "report.json").read_text())) == proposal["design"]["trial"])
        trial = self.run_case("trial", study=True, reuse=[donor])
        result, = reflect([a, b], [control, trial])["experiments"]
        self.assertEqual(result["status"], "supported")
        self.assertEqual(result["result"]["decisions"], -1)
        wrong = self.run_case("wrong", study=True, reuse=[b if a == donor else a])
        result, = reflect([a, b], [control, wrong])["experiments"]
        self.assertEqual(result["status"], "inconclusive")
        self.assertFalse(reflect([a, trial])["experiments"])

    def test_altered_proof_blocks_analysis_and_cli_does_not_overwrite(self):
        first = self.run_case("first")
        output = self.base / "plan.json"
        command = [sys.executable, "-m", "marr", "reflect", first, "--out", output]
        run = subprocess.run(command, check=True, capture_output=True)
        self.assertEqual(json.loads(run.stdout), json.loads(output.read_text()))
        self.assertEqual(subprocess.run(command, capture_output=True).returncode, 6)
        next((first / "proofs").glob("*.py")).write_bytes(b"")
        with self.assertRaisesRegex(Invalid, "certificate"):
            reflect([first])

    def test_unreconciled_usage_is_visible_but_never_counts_as_a_gain(self):
        a, b, c = self.run_case("a"), self.run_case("b"), self.run_case("c", SIZE)
        record = json.loads((c / "report.json").read_text())
        record["usage"]["total_tokens"] = None
        record.pop("digest")
        record["digest"] = fingerprint(record)
        (c / "report.json").write_text(encode(record))
        result, = reflect([a], [b, c])["experiments"]
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["result"], "trial_uncertain_usage")

    def test_cli_offers_a_plan_at_completion_without_a_new_turn(self):
        study = self.base / "sum"
        study.mkdir()
        (study / "problem.json").write_text(encode(SERIES))
        (study / "researcher.py").write_text("""
import json, sys
n = json.load(sys.stdin)["goal"]["data"]["n"]
terms = list(range(1, n+1))
print(json.dumps(dict(answer=sum(terms), evidence=terms, contract=dict(
    kind="python", format="Sum", predicate="2 * answer == data['n'] * (data['n'] + 1)"))))
""")
        (study / "verifier.py").write_text("""
import json, sys
ctx = json.load(sys.stdin)
n = ctx["goal"]["data"]["n"]
data = ctx["candidate"]
page = ctx.get("resource")
expected = json.dumps(list(range(1, n+1)), separators=(",", ":"))
if not page:
    decision = dict(read=data["evidence_id"])
else:
    end = page["next_offset"]
    assert page["text"] == expected[page["offset"]:end]
    if end < len(expected):
        decision = dict(read=page["id"], offset=end)
    else:
        decision = dict(accept=data["answer"] == n*(n+1)//2, reason="Checked series and sum by pairing.")
print(json.dumps(decision))
""")
        out = self.base / "observations"
        cmd = [sys.executable, "-m", "marr", "study", study, "--evidence-bytes", "32", "--out", out, "--quiet"]
        summary = json.loads(subprocess.run(cmd, check=True, capture_output=True).stdout)
        self.assertEqual(summary["usage"]["subagents"], 4)
        self.assertEqual(summary["experiments"], reflect([out])["experiments"])
        self.assertEqual(summary["experiments"][0]["design"]["trial"], SIZE)
        self.assertEqual(summary["usage"]["api_calls"], 0)
        self.assertEqual(json.loads((out / "report.json").read_text())["settings"]["limits"]["evidence_bytes"], 32)
        result = subprocess.check_output([sys.executable, "-m", "marr", "experiment", out,
                                          "--study", study, "--history", self.base / "experiments.jsonl",
                                          "--out", self.base / "trial"])
        report = json.loads(result)
        self.assertEqual(report["history"]["action"], "replicate")
        self.assertEqual(report["outcomes"][0]["result"]["decisions"], -1)
