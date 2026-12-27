"""Same census, two ways to describe the same intermediate quantity."""

import asyncio
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest

from marr.config import Exhausted
from marr.coordination import fingerprint
from marr.decisions import guidance
from marr.delivery import deliver
from marr.engine import Research
from marr.kernel import Invalid, encode
from marr.onboarding import resource
from marr.replay import checked_findings, replay


DATA = json.loads((resource("census") / "problem.json").read_text())["data"]
MAX = dict(problem="What is the largest regional count?", success="Maximum population in persons.",
           contract=dict(kind="python", format="Persons", predicate="answer == max(data['n'])"))
REST = dict(problem="Population outside the largest region?", success="Total minus the largest regional count.",
            contract=dict(kind="python", format="Persons", predicate="answer + max(data['n']) == data['total']"))
SPLIT = dict(problem="Split the population between the largest region and the rest.",
             success="Give both counts in that order.", data=DATA, contract=dict(
                 kind="python", format="Two counts", predicate="len(answer) == 2 and "
                 "answer[0] == max(data['n']) and sum(answer) == sum(data['n']) == data['total']"))


class CensusSplit:
    offline = True

    def __init__(self, link=True, wait=False, pause=False):
        self.link, self.wait, self.pause = link, wait, pause
        self.requested = threading.Event()
        self.calls = []

    def ask(self, role, model, ctx):
        self.calls.append((role, ctx))
        data, deps = ctx["goal"]["data"], ctx["dependencies"]
        values = data["n"]
        problem = ctx["goal"]["problem"]
        if role == "verifier":
            if self.pause and problem == MAX["problem"]:
                raise Exhausted("Review deferred to the next round")
            ordered = sorted(values)
            split = [ordered[-1], sum(ordered[:-1])]
            expected = {SPLIT["problem"]: split, REST["problem"]: split[1]}.get(problem, split[0])
            return dict(accept=ctx["candidate"]["answer"] == expected, reason="Summed the sorted partition.")
        if problem == SPLIT["problem"]:
            if not deps:
                return dict(need=[dict(MAX, why="First component."), dict(REST, why="Second component.")])
            parts = {row["problem"]: row["answer"] for row in deps}
            answer = [parts[MAX["problem"]], parts[REST["problem"]]]
            return dict(answer=answer, evidence={"total": sum(answer)})
        if problem == REST["problem"]:
            if not deps:
                hint = ctx.get("peer", {})
                source = dict(MAX, problem="How many people live in the most populous region?")
                if self.link and hint.get("problem") == MAX["problem"] and hint.get("success") == MAX["success"]:
                    source = {"id": hint["id"]}
                self.requested.set()
                return dict(need=[dict(source, why="Subtract the maximum once.")])
            high = deps[0]["answer"]
            return dict(answer=data["total"]-high, evidence={"excluded": high}, refs=deps[0]["references"])
        if self.wait and not self.requested.wait(5):
            raise RuntimeError("The sibling was not scheduled")
        high = max(values)
        return dict(answer=high, evidence={"region": data["names"][values.index(high)]},
                    assumptions=["Use the supplied census boundaries."])


class PeerCoordination(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name) / "run"

    def solve(self, agents, parallel=1, **options):
        settings = {"limits": dict(max_parallel=parallel, max_agents=3)}
        return asyncio.run(Research(settings, agents=agents, output=self.out, **options).run(SPLIT))

    def test_reworded_dependency_with_and_without_a_link(self):
        runs = []
        for enabled in (False, True):
            self.out = self.out.parent / str(enabled)
            policy = CensusSplit(link=enabled)
            result = self.solve(policy)
            runs.append((result, replay(SPLIT, self.out)))
        baseline, linked = runs
        self.assertEqual(baseline[1]["answer"], linked[1]["answer"])
        self.assertEqual([len(t[1]["certificates"]) for t in runs], [4, 3])
        self.assertEqual([t[0]["usage"]["subagents"] for t in runs], [10, 8])
        self.assertEqual(linked[0]["usage"]["peer_hints"], 1)
        self.assertEqual(linked[0]["usage"]["peer_links"], 1)
        self.assertEqual(linked[0]["problems"]["P1"]["parents"], ["R", "P2"])
        edge = linked[0]["problems"]["P2"]["dependencies"]["P1"]
        self.assertEqual(edge["contract"], MAX["contract"])
        self.assertTrue(all("peer" not in ctx for role, ctx in policy.calls if role == "verifier"))
        second = next(c for role, c in policy.calls if role == "verifier" and c["id"] == "P2")
        scope = second["dependencies"][0]["scope"]
        self.assertEqual(scope["success"], MAX["success"])
        self.assertEqual(scope["assumptions"], ["Use the supplied census boundaries."])

    def test_live_link_waits_for_the_real_review(self):
        agents = CensusSplit(wait=True)
        r = self.solve(agents, parallel=2)
        self.assertEqual(r["status"], "solved")
        hint = next(ctx["peer"] for role, ctx in agents.calls if ctx["id"] == "P2" and "peer" in ctx)
        self.assertEqual(hint, dict(id="P1", problem=MAX["problem"], success=MAX["success"],
                                    pinned=True, status="investigating"))
        self.assertEqual([c["status"] for _, ctx in agents.calls for c in ctx["dependencies"]], ["solved"] * 6)
        self.assertEqual(len(replay(SPLIT, self.out)["certificates"]), 3)

    def test_resume_rebuilds_index_and_does_not_repay_for_finished_research(self):
        run = self.solve(CensusSplit(pause=True))
        self.assertEqual(run["status"], "paused")
        checked_findings(self.out)
        old, self.out = self.out, self.out.parent / "resume"
        result = self.solve(CensusSplit(), resume=old)
        self.assertEqual(result["usage"]["peer_links"], 1)
        self.assertEqual(result["usage"]["subagents"], 6)
        self.assertEqual(len(replay(SPLIT, self.out)["certificates"]), 3)

    def test_recomputed_outer_digest_cannot_detach_a_child_review(self):
        result = self.solve(CensusSplit())
        attempt = result["problems"]["P2"]["attempts"][-1]
        original = attempt.pop("premises")
        for key, expected in [(None, "Review detached"), ("R", "Changed reviewed premise")]:
            if key:
                attempt["premises"] = {"P1": result["problems"][key]["attempts"][-1]["review"]["binding"]}
                self.assertNotEqual(original, attempt["premises"])
            result.pop("digest")
            result["digest"] = fingerprint(result)
            (self.out / "report.json").write_text(encode(result))
            with self.assertRaisesRegex(Invalid, expected):
                replay(SPLIT, self.out)

    def test_scope_cycles_and_malformed_links_leave_the_batch_untouched(self):
        e = Research(agents=CensusSplit())
        e.started = time.monotonic()
        root = e.add(dict(level=0, goal=SPLIT))
        e.attach(root, [dict(MAX, why="Maximum."), dict(REST, why="Rest."),
                        dict(MAX, data={"n": [1]}, why="Different input."),
                        dict(purpose="validation", why="Calibration.")])
        a, b = e.nodes["P1"], e.nodes["P2"]
        self.assertEqual(e.peers.suggest(b, e.nodes)["id"], "P1")
        self.assertIsNone(e.peers.suggest(e.nodes["P3"], e.nodes))
        self.assertIsNone(e.peers.suggest(e.nodes["P4"], e.nodes))
        e.attach(b, [dict(id="P1", why="Reuse maximum.")])
        self.assertIsNone(e.peers.suggest(a, e.nodes))
        for item in [dict(id="P999"), dict(id=[]), dict(id="P3"), dict(id="P4"),
                     dict(id="P2"), dict(id="P1"), dict(id="R"), dict(id="P2", contract={})]:
            before = deepcopy(e.nodes)
            with self.subTest(item=item), self.assertRaises(Invalid):
                e.attach(a, [dict(problem="Another task", success="One result", why="Try"),
                             dict(item, why="Invalid")])
            self.assertEqual(e.nodes, before)

    def test_optional_hint_loses_to_evidence_and_actual_request_size(self):
        e = Research(dict(backend="chat", endpoint="http://localhost/", models=["local"], limits={"max_tokens": 0}))
        hint = dict(id="P1", status="investigating", problem=MAX["problem"], success=MAX["success"], pinned=True)
        raw = encode({"payload": "ñ" * 32}).encode()
        key = fingerprint(json.loads(raw))
        base = dict(dependencies=[], candidate=dict(evidence_id=key, evidence=dict(read=key)))
        for room, slack, visible in [(0, 0, False), (1, -1, False), (1, 0, True)]:
            ctx = dict(deepcopy(base), peer=hint)
            def cost():
                return sum(e.round.ledger.envelope(e.round.agents.prepare("researcher", "local", ctx)))
            ctx["candidate"]["evidence"] = json.loads(raw)
            cap = cost() + slack
            ctx["candidate"]["evidence"] = dict(read=key)
            deliver(ctx, {key: raw}, {}, len(raw) + room * len(encode(hint)), lambda: cost() <= cap)
            self.assertEqual("peer" in ctx, visible)
            self.assertEqual("Peer hints" in guidance("researcher", ctx), visible)
            self.assertEqual(ctx["candidate"]["evidence"], json.loads(raw))

    def test_similar_words_never_imply_equivalence_or_approval(self):
        e = Research(agents=CensusSplit())
        e.started = time.monotonic()
        root = e.add(dict(level=0, goal=SPLIT))
        e.attach(root, [dict(MAX, why="All regions."),
                        dict(MAX, success="Population excluding the capital.", why="A different scope.")])
        a, b = e.nodes["P1"], e.nodes["P2"]
        self.assertFalse(b["dependencies"])
        self.assertEqual(e.peers.suggest(b, e.nodes)["id"], a["id"])
        self.assertNotEqual(a["goal"]["success"], b["goal"]["success"])
        with self.assertRaisesRegex(Invalid, "Only the researcher"):
            asyncio.run(e.process(b, "verifier", dict(need=[{"id": "P1", "why": "Hidden"}],
                                  accept=True, reason="Reject this mixed response."), "test", {}))
        self.assertFalse(b["dependencies"])
        for state in ("known", "dead_end"):
            a.update(status=state, reason="A lead, not a certificate")
            self.assertNotIn("answer", e.peers.suggest(b, e.nodes))
            self.assertNotIn("reason", e.peers.suggest(b, e.nodes))

    def test_dead_end_by_id_is_a_lead_only(self):
        class Alternative(CensusSplit):
            def ask(self, role, model, ctx):
                if ctx["id"] == "P1":
                    return dict(dead_end="The selected approach stopped.")
                if role == "researcher" and ctx["dependencies"]:
                    if ctx["id"] == "P2":
                        return dict(dead_end="The requested endpoint is unavailable.")
                    return dict(answer=[max(DATA["n"]), sum(DATA["n"])-max(DATA["n"])],
                                evidence="Direct calculation using the supplied counts.")
                return super().ask(role, model, ctx)

        r = self.solve(Alternative())
        self.assertEqual(r["status"], "solved")
        self.assertEqual(r["usage"]["peer_links"], 1)
        self.assertEqual(r["findings"]["witnesses"][0]["dependencies"], [])
        self.assertEqual(len(replay(SPLIT, self.out)["certificates"]), 1)
