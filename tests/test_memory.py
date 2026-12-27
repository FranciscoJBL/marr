"""Use real census counts to exercise disagreements without manufacturing false reviews."""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from marr.coordination import fingerprint
from marr.engine import Research
from marr.kernel import Invalid, encode
from marr.memory import catalog, selection
from marr.replay import checked_findings, replay
from test_peers import DATA, MAX, SPLIT, CensusSplit


CHOICE = dict(problem="Choose a region. Is it above the mean?", data=DATA,
              success="Return a Boolean and identify the region by its zero-based index.",
              contract=dict(kind="claim", format="Boolean and index", predicate=(
                  "0 <= answer['evidence']['i'] < len(data['n']) and answer['value'] == "
                  "(1 if data['n'][answer['evidence']['i']] * len(data['n']) > sum(data['n']) else 0)")))
COUNT = dict(problem="Give the population of any region.", data=DATA,
             success="Return the count in persons.", contract=dict(kind="python", format="Persons",
             predicate="any(answer == n for n in data['n'])"))


class Region:
    offline = True

    def __init__(self, choose, assumptions=()):
        self.choose = choose
        self.assumptions = list(assumptions)

    def ask(self, role, model, ctx):
        ns = ctx["goal"]["data"]["n"]
        if role == "verifier":
            c = ctx["candidate"]
            count = ns[c["evidence"]["i"]]
            expected = count if ctx["contract"]["kind"] == "python" else count > sum(ns) / len(ns)
            return dict(accept=c["answer"] == expected, reason="Checked the identified region and the mean.")
        n = self.choose(ns)
        value = n if ctx["contract"]["kind"] == "python" else n * len(ns) > sum(ns)
        return dict(answer=value, evidence={"i": ns.index(n)}, assumptions=self.assumptions,
                    artifacts=[dict(name="working.txt", text="Unused region notes.")])


class Memory(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a, self.b, self.out = [self.root / d for d in ("a", "b", "out")]
        self.file = self.root / "selection.json"

    def run_case(self, out, policy, source=COUNT, **options):
        engine = Research({"limits": {"max_parallel": 1}}, agents=policy, output=out, **options)
        result = asyncio.run(engine.run(source))
        self.assertEqual(result["status"], "solved")
        self.assertEqual(replay(source, out)["answer"], result["root"]["answer"])
        return result

    def test_selected_exact_witness_rechecked_no_import_of_notes_or_local_paths(self):
        original = self.run_case(self.a, Region(min))
        view = catalog([self.a], self.file)
        self.assertEqual(view["eligible"], 1)
        self.assertNotIn(str(self.root), self.file.read_text())
        warm = self.run_case(self.out, Region(max), memory=self.file)
        self.assertEqual(warm["usage"]["subagents"], 1)
        self.assertEqual(warm["root"]["answer"], min(DATA["n"]))
        self.assertEqual(warm["imports"], [fingerprint(original)])
        self.assertEqual(warm["knowledge"], [original["root"]["candidate"]["evidence"]])
        self.assertNotIn(str(self.root), encode(warm))
        with self.assertRaises(FileExistsError):
            catalog([self.a], self.file)
        # Replacing even a valid archive cannot silently change the selection.
        self.a.rename(self.b)
        self.run_case(self.a, Region(max))
        with self.assertRaisesRegex(Invalid, "archive changed"):
            Research(agents=Region(max), memory=self.file)

    def test_warm_leaf_serves_a_different_root_but_changed_criterion_does_not_match(self):
        leaf = dict(MAX, data=DATA)
        self.run_case(self.a, CensusSplit(), leaf)
        catalog([self.a], self.file)
        warm = self.run_case(self.out, CensusSplit(), SPLIT, memory=self.file)
        self.assertEqual(warm["usage"]["reused"], 1)
        self.assertEqual(warm["usage"]["subagents"], 7)
        self.assertIn("reuse", warm["problems"]["P1"])
        fresh = self.run_case(self.b, CensusSplit(), dict(leaf, success="Give the maximum."), memory=self.file)
        self.assertEqual(fresh["usage"]["reused"], 0)

    def test_reusing_a_whole_graph_preserves_shared_assumptions_once(self):
        original = self.run_case(self.a, CensusSplit(), SPLIT)
        self.assertEqual(original["root"]["candidate"]["assumptions"], [])
        catalog([self.a], self.file)
        reviewer = CensusSplit()
        warm = self.run_case(self.b, reviewer, SPLIT, memory=self.file)
        expected = original["problems"]["P1"]["candidate"]["assumptions"]
        self.assertEqual(len(expected), 1)
        self.assertEqual(warm["usage"]["subagents"], 1)
        self.assertEqual(reviewer.calls[0][1]["candidate"]["assumptions"], expected)
        self.assertEqual(warm["root"]["reuse"]["assumptions"], expected)
        # A second generation must agree with the first and remain eligible.
        self.assertEqual(catalog([self.a, self.b])["questions"], [])

    def test_alternative_witnesses_do_not_turn_into_false_contradictions(self):
        self.run_case(self.a, Region(min))
        self.run_case(self.b, Region(max))
        expected = catalog([self.a, self.b], self.file)["questions"]
        self.assertEqual(expected, catalog([self.b, self.a])["questions"])
        self.assertIn("distinct valid witnesses", expected[0]["problem"])
        for name, options in [("manifest", dict(memory=self.file)), ("reverse", dict(reuse=[self.b, self.a]))]:
            run = self.run_case(self.root / name, Region(min), **options)
            self.assertEqual((run["usage"]["withheld"], run["usage"]["reused"]), (1, 0))
            self.assertEqual(run["usage"]["subagents"], 2)

    def test_opposite_claims_detect_under_specification_across_checks(self):
        self.run_case(self.a, Region(max), CHOICE)
        other = CHOICE["contract"]["predicate"].replace("sum(data['n'])", "data['total']")
        self.run_case(self.b, Region(min), dict(CHOICE, contract=dict(CHOICE["contract"], predicate=other)))
        view = catalog([self.a, self.b], self.file)
        self.assertEqual(view["eligible"], 0)
        self.assertEqual(len(view["questions"]), 1)
        self.assertIn("opposing answers", view["questions"][0]["problem"])
        self.assertEqual(len(view["questions"][0]["sources"]), 2)
        run = self.run_case(self.out, Region(max), CHOICE, memory=self.file)
        self.assertEqual(run["usage"]["withheld"], 1)

    def test_assumptions_are_part_of_agreement(self):
        self.run_case(self.a, Region(min))
        self.run_case(self.b, Region(min, ["Only counts in the supplied table."]))
        self.assertIn("assumptions", catalog([self.a, self.b])["questions"][0]["problem"])

    def test_refuse_paths_outside_selection_and_changed_proof(self):
        self.run_case(self.a, Region(max))
        catalog([self.a], self.file)
        (self.root / "alias").symlink_to(self.a, target_is_directory=True)
        for name in ("../a", str(self.a), "alias", "."):
            other = self.root / "other"
            other.write_text(encode(dict(version=1, archives={name: "0"*64})))
            with self.assertRaisesRegex(Invalid, "memory"):
                selection(other)
        next((self.a / "proofs").glob("*.py")).write_bytes(b"")
        with self.assertRaisesRegex(Invalid, "certificate"):
            Research(agents=Region(min), memory=self.file)

    def test_relabelled_source_cannot_inherit_a_review(self):
        self.run_case(self.a, Region(min))
        warm = self.run_case(self.out, Region(min), reuse=[self.a])
        warm["root"]["reuse"]["node"] = "P99"
        warm.pop("digest")
        warm["digest"] = fingerprint(warm)
        (self.out / "report.json").write_text(encode(warm))
        with self.assertRaisesRegex(Invalid, "Review detached"):
            checked_findings(self.out)
