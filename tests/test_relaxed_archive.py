"""Offline controls for archive privacy, discretionary reuse and reproducible export."""

import asyncio
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from marr import archive
from marr.artifacts import Attachments, MAX_FILE
from marr.config import Exhausted
from marr.coordination import fingerprint
from marr.engine import Research
from marr.evidence import Discovery, assess_review, sources
from marr.kernel import Invalid, encode
from marr.observe import PRIVATE, clean
from marr.outcome import audit
from marr.paper import manuscript, review_package, sections
from marr.proof import digest, failure
from marr.replay import checked_findings
from marr.submission import committed_study
from test_memory import COUNT, DATA, Region


NOTES = """## Abstract ##
One regional count.
Method
------
Read the table.
## Results
One matching observation.
## Limitations
Only this table.
## Sources
The supplied counts.
"""


class CheckedRegion(Region):
    def ask(self, role, model, ctx):
        reply = super().ask(role, model, ctx)
        if role == "verifier":
            reply["negative_control"] = min(ctx["goal"]["data"]["n"]) - 1
        return reply


def refreshed(record):
    record.pop("digest")
    record["digest"] = fingerprint(record)
    return record


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.study = Path(tmp.name) / "region"
        self.out = self.study / "results"

    def run_case(self, agents, *, dest=None, config=None, task=COUNT, **options):
        run = Research(config, agents, output=dest or self.out, **options)
        return asyncio.run(run.run(task))

    def draft(self):
        (self.study / "problem.json").write_text(encode(COUNT))
        (self.study / "analysis.md").write_text(NOTES)
        body = manuscript(self.study)
        (self.study / "REPORT.md").write_text(body)
        return body

    def test_metadata_tree_and_manifest_exclude_body_text(self):
        marker = "PRIVATE_TASK_MARKER"
        task = dict(COUNT, problem=marker)
        self.run_case(Region(max), config={"trace": "metadata"}, task=task)
        for name in ("tree.json", "export.json", ".marr/trace.jsonl", ".marr/monitor.html"):
            self.assertNotIn(marker, (self.out / name).read_text())
        self.assertIn(marker, (self.out / "report.json").read_text())
        listing = json.loads((self.out / "export.json").read_text())
        self.assertIn("report.json", listing["core"])
        self.assertIn("tree.json", listing["views"])
        self.assertNotIn(PRIVATE, encode(listing))

    def test_private_metadata_is_removed_before_review_and_recording(self):
        marker = "HIDDEN_MARKER"

        class WithPrivateFields(CheckedRegion):
            def ask(self, role, model, ctx):
                reply = super().ask(role, model, ctx)
                if role == "researcher":
                    reply["evidence"].update(api_key=marker, thinking=marker,
                                             nested=' { "privateReasoning": "' + marker + '" }')
                return reply

        result = self.run_case(WithPrivateFields(max))
        self.assertEqual(result["status"], "solved")
        for path in self.out.rglob("*"):
            if path.is_file():
                self.assertNotIn(marker.encode(), path.read_bytes(), path.name)
        self.assertNotIn("abc", encode(clean({"summary": "Bearer abc", "text": "api_key=abc",
                                              "explanation": ' { "chain-of-thought": "abc" }'})))

    def test_alternatives_are_selected_by_provenance_and_reviewed_again(self):
        a, b = (self.study.parent / d for d in ("a", "b"))
        self.run_case(Region(min, ["Only these rows."]), dest=a)
        self.run_case(Region(max), dest=b)
        seen = []

        class Select(Region):
            def ask(self, role, model, ctx):
                seen.append((role, ctx))
                if role == "verifier":
                    return super().ask(role, model, ctx)
                option = min(ctx["alternatives"], key=lambda row: row["answer"])
                return {"reuse": {k: option[k] for k in ("run", "node")}}

        result = self.run_case(Select(max), reuse=[b, a])
        self.assertEqual([role for role, _ in seen], ["researcher", "verifier"])
        self.assertEqual(len(seen[0][1]["alternatives"]), 2)
        self.assertEqual(seen[1][1]["candidate"]["assumptions"], ["Only these rows."])
        self.assertEqual(result["root"]["answer"], min(DATA["n"]))
        self.assertEqual(result["usage"]["reused"], 1)
        checked_findings(self.out)
        engine = Research(agents=Region(min), reuse=[a, b])
        with self.assertRaisesRegex(Invalid, "Unknown witness"):
            engine.knowledge.choose(result["root"], dict(run="0"*64, node="R"))

    def test_authorized_local_digest_and_decoded_allowance_replace_file_limits(self):
        folder = self.study.parent / "approved"
        folder.mkdir()
        raw = b"x" * (MAX_FILE + 1)
        key = digest(raw)
        (folder / key).write_bytes(raw)
        budget = []
        allowance = len(raw) * 3

        class Large(CheckedRegion):
            def ask(self, role, model, ctx):
                decision = super().ask(role, model, ctx)
                if role == "researcher":
                    budget.append(ctx["artifact_budget"])
                    decision["artifacts"] = [dict(name="raw.bin", sha256=key),
                                             dict(name="inline", text=raw.decode() * 2)]
                    decision["artifacts"].extend(dict(name=f"file{i}", text="") for i in range(17))
                return decision

        result = self.run_case(Large(min), config=dict(attachment_directory=str(folder),
                               limits=dict(attachment_bytes=allowance)))
        self.assertEqual(result["status"], "solved")
        self.assertEqual(budget, [dict(remaining_bytes=allowance, local_by_sha256=True)])
        self.assertNotIn(str(folder), encode(result))
        checked_findings(self.out, attachment_bytes=allowance)
        with self.assertRaisesRegex(Invalid, "allowance"):
            checked_findings(self.out, attachment_bytes=allowance-1)
        with self.assertRaises(Invalid):
            Attachments().stage("researcher-1", [dict(name="a", sha256=key)])
        (folder / key).write_bytes(b"changed")
        with self.assertRaisesRegex(Invalid, "digest"):
            Attachments(directory=folder).stage("researcher-1", [dict(name="a", sha256=key)])

    def test_import_preflights_paths_totals_historical_rules_and_file_lengths(self):
        result = self.run_case(CheckedRegion(max))
        duplicate = deepcopy(result)
        items = duplicate["root"]["artifacts"]
        items.append(dict(items[0], name=items[0]["name"].upper()))
        with self.assertRaisesRegex(Invalid, "Duplicate artifact"):
            archive.inspect(refreshed(duplicate), self.out)
        over = deepcopy(result)
        over["settings"]["limits"]["attachment_bytes"] = 1
        with self.assertRaisesRegex(Invalid, "allowance"):
            archive.inspect(refreshed(over), self.out)
        del over["settings"]["limits"]["attachment_bytes"]
        over["root"]["artifacts"][0]["size"] = MAX_FILE + 1
        with self.assertRaisesRegex(Invalid, "Historical artifact"):
            archive.inspect(refreshed(over), self.out)
        blob = self.out / "knowledge" / items[0]["sha256"]
        with blob.open("ab") as stream:
            stream.truncate(MAX_FILE * 10)
        with self.assertRaisesRegex(Invalid, "artifact size"):
            archive.inspect(result, self.out)

    def test_repair_is_private_and_public_secret_blocks_export(self):
        marker = "DRAFT_MARKER"

        class Draft(CheckedRegion):
            def ask(self, role, model, ctx):
                if role == "researcher" and "repair" not in ctx:
                    return dict(answer=0, unexpected=marker)
                return super().ask(role, model, ctx)

        result = self.run_case(Draft(min), config={"trace": "metadata"})
        self.assertEqual(result["status"], "solved")
        self.assertTrue(result["usage"]["repairs"])
        self.draft()
        review_package(self.study)
        for path in self.study.rglob("*"):
            if path.is_file() and PRIVATE not in path.parts:
                self.assertNotIn(marker.encode(), path.read_bytes())
        (self.study / "supplement.bin").write_bytes(b"\xffBearer abc")
        with self.assertRaisesRegex(Invalid, "confidential"):
            review_package(self.study)

    def test_export_rebuilds_views_while_replay_remains_independent(self):
        result = self.run_case(CheckedRegion(max))
        self.draft()
        review_package(self.study)
        for name in ("report.html", "tree.json", "events.jsonl", "solution.html", "solution.pdf", "export.json"):
            path = self.out / name
            raw = path.read_bytes()
            path.write_bytes(raw + b"changed")
            with self.subTest(name=name):
                with self.assertRaisesRegex(Invalid, "presentation|manifest"):
                    archive.check_views(result, self.out)
            checked_findings(self.out)
            path.write_bytes(raw)

    def test_stop_code_disambiguates_human_text_and_concurrent_causes(self):
        class Deferred(Region):
            def ask(self, *args):
                raise Exhausted("Provider error in a historical dataset", "pending")

        self.run_case(Deferred(max))
        self.assertEqual(audit(self.out)["stop"], "pending")
        dest = self.study.parent / "broken"
        engine = Research(dict(backend="chat", models=["local"], endpoint="http://localhost/",
                               limits=dict(max_tokens=100000)), output=dest)
        with patch.object(engine.round.agents, "send", side_effect=RuntimeError("Transport interrupted")):
            asyncio.run(engine.run(COUNT))
        self.assertEqual(set(audit(dest)["stop_codes"]), {"provider_error", "unreconciled_usage"})

    def test_an_inconclusive_trial_cannot_support_an_acceptance(self):
        class WaitForReview(Region):
            def ask(self, role, model, ctx):
                if "candidate" in ctx:
                    raise Exhausted("Review pending")
                return super().ask(role, model, ctx)

        with patch("marr.review.Verifier.inspect", return_value=failure("timeout", "Timed out")):
            result = self.run_case(WaitForReview(max))
        self.assertEqual(result["status"], "paused")
        checked_findings(self.out)
        trial = result["root"]["attempts"][-1]
        trial["passed"] = True
        with self.assertRaisesRegex(Invalid, "Inconclusive"):
            archive.inspect(refreshed(result), self.out)

    def test_editorial_headings_respect_markdown_fences_and_empty_sections(self):
        self.assertEqual(sections(NOTES)["Method"], "Read the table.")
        with self.assertWarnsRegex(UserWarning, "Duplicate"):
            self.assertIn("Other notes", sections(NOTES + "## Abstract\nOther notes")["Abstract"])
        with self.assertWarnsRegex(UserWarning, "Empty"):
            self.assertEqual(sections(NOTES.replace("The supplied counts.", ""))["Sources"], "")
        with self.assertRaisesRegex(Invalid, "Missing editorial section"):
            sections(NOTES.replace("## Sources", "~~~\n## Sources\n~~~"))

    def test_drafting_is_possible_without_a_control_but_submission_is_not(self):
        self.run_case(Region(max))
        self.assertIn("Verification record", self.draft())
        with self.assertRaisesRegex(Invalid, "negative_control"):
            review_package(self.study)

    def test_submission_uses_committed_blobs_and_requires_all_editorial_inputs(self):
        self.run_case(CheckedRegion(max))
        self.draft()
        files = {p: p.read_bytes() for p in self.study.rglob("*") if p.is_file() and PRIVATE not in p.parts}
        committed = {digest(body): body for body in files.values()}
        entries = {p: f"100644 blob {digest(body)}\t{p}\0" for p, body in files.items()}

        def blob(args, stdout, check):
            self.assertEqual(args[:3], ["git", "cat-file", "blob"])
            stdout.write(committed[args[-1]])

        (self.study / "analysis.md").write_text("Ignored local replacement")
        for i, omission in enumerate([None, "analysis.md", "REPORT.md", "problem.json"]):
            target = self.study.parent / str(i) / "region"
            tracked = "".join(row for path, row in entries.items() if path.name != omission)
            with patch("marr.submission.git", return_value=tracked), patch("marr.submission.subprocess.run", blob):
                if omission:
                    with self.assertRaisesRegex(Invalid, "committed|Untracked"):
                        committed_study(self.study, target)
                else:
                    committed_study(self.study, target)
                    self.assertEqual((target / "analysis.md").read_text(), NOTES)
        review_package(self.study.parent / "0/region")


WEB = dict(provider="crossref", trusted={"Uno": "A", "Dos": "B"})
PROPOSAL = dict(claim="Las pruebas coinciden.", consensus="S1.7", support="S1.8")
VERDICT = dict(accept=True, scope_matches=True, consensus=True, independent_support=True, no_conflict=True,
               reason="Both organizations report the same finding.", consensus_excerpt="Las pruebas coinciden.",
               support_excerpt="Resultado confirmado.")


def records():
    return {"message": {"items": [{}] * 6 + [
        {"DOI": "10.1234/abc", "title": ["Síntesis de estudios"], "publisher": "Uno",
         "abstract": "Alcance " * 300 + VERDICT["consensus_excerpt"]},
        {"DOI": "10.1234/def", "title": ["Datos publicados"], "publisher": "Dos",
         "abstract": VERDICT["support_excerpt"]}]}}


class LiteratureTests(unittest.TestCase):
    def test_paging_spends_a_search_and_keeps_source_positions_and_text(self):
        policy = Discovery(dict(WEB, max_searches=1))
        query = dict(query="synthesis", page=2)
        number = policy.reserve(query)
        with patch("marr.evidence.urllib.request.build_opener") as opener:
            opener.return_value.open.return_value = BytesIO(encode(records()).encode())
            result = policy.fetch(query, number)
        self.assertIn("offset=6", opener.return_value.open.call_args.args[0].full_url)
        self.assertEqual([row["id"] for row in result["items"]], ["S1.7", "S1.8"])
        self.assertTrue(result["items"][0]["summary"].endswith(VERDICT["consensus_excerpt"]))
        with self.assertRaisesRegex(Invalid, "allowance"):
            policy.reserve(query)
        with self.assertRaises(Invalid):
            Discovery(WEB).reserve(dict(query="bad page", page=False))

    def test_non_english_synthesis_needs_independent_judgment(self):
        policy = Discovery(WEB)
        rows = sources("crossref", records(), 1)
        candidate = policy.assess(PROPOSAL, [{"items": rows}])
        self.assertEqual(candidate["score"], 2)
        assess_review(candidate, VERDICT)
        self.assertEqual(candidate["score"], 3)
        self.assertNotIn("excerpt", rows[0])
        rows[0]["title"] = "No hay consenso"
        conflict = policy.assess(PROPOSAL, [{"items": rows}])
        assess_review(conflict, dict(VERDICT, consensus=False))
        self.assertEqual(conflict["score"], 2)
        rows[1]["authority"] = rows[0]["authority"]
        self.assertLess(policy.assess(PROPOSAL, [{"items": rows}])["score"], 2)

    def test_known_recomputes_eligibility_checks_and_quotations_offline(self):
        class Study:
            offline = True

            def ask(self, role, model, ctx):
                if role == "verifier":
                    return VERDICT
                return dict(known_solution=PROPOSAL) if ctx["web"]["results"] else dict(search="table")

        with TemporaryDirectory() as tmp:
            directory = Path(tmp) / "literature"
            out = directory / "results"
            engine = Research(dict(web=WEB), Study(), output=out)
            engine.web.fetch = lambda q, i: {"items": sources("crossref", records(), i)}
            report = asyncio.run(engine.run(COUNT))
            self.assertEqual(report["status"], "known")
            checked_findings(out)
            (directory / "analysis.md").write_text(NOTES)
            (directory / "problem.json").write_text(encode(COUNT))
            self.assertIn("Independent literature review", manuscript(directory))
            for change in (
                lambda r: r["root"]["literature"]["checks"].update(scope_matches=False),
                lambda r: r["root"]["literature"]["references"][0].update(excerpt="Invented quote"),
                lambda r: r["root"]["literature"]["references"][1].update(id="S3.1"),
                lambda r: r["root"]["searches"][0]["items"][1].update(warning=True),
                lambda r: r["root"].update(exploratory_searches=[0]),
                lambda r: r["settings"]["web"]["trusted"].update(Dos="A"),
            ):
                changed = deepcopy(report)
                change(changed)
                with self.assertRaisesRegex(Invalid, "literature"):
                    archive.inspect(refreshed(changed), out)
