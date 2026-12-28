"""Observed actions without provider payloads."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from marr.engine import Research
from marr.observe import PRIVATE, clean, public_event
from marr.onboarding import resource
from marr.study import Census


class MonitorEvents(unittest.TestCase):
    def test_preview_excludes_private_inputs(self):
        event = dict(type="message", kind="request", call="validator-1", role="validator", node="R",
                     body=dict(stage="design", goal=dict(problem="Measure elapsed time.", data="private"),
                               resource={"body": "private"}, repair="private", api_key="private"))
        shown = public_event(event)
        self.assertIsNone(shown["body"])
        self.assertEqual(shown["activity"], "Correcting a decision")
        self.assertEqual(shown["summary"], "Measure elapsed time.")
        self.assertEqual(public_event(shown), shown)
        self.assertNotIn("private", json.dumps(shown))
        event.update(body=dict(reason="The record matches.", evidence="private", thinking="private"),
                     kind="reply")
        self.assertEqual(public_event(event)["summary"], "The record matches.")
        self.assertNotIn("private", json.dumps(public_event(event)))
        event["body"] = None
        self.assertNotIn("summary", public_event(event))

    def test_preview_excludes_candidates_and_artifacts(self):
        node = dict(id="R", status="investigating", reason="Checking a record.",
                    unverified_candidate={"answer": "private"}, files=["private"], evidence="private",
                    hypotheses=[{"test": "Check", "check": {"predicate": "private"}}],
                    api=[{"reasoning_tokens": 40, "reasoning_content": "private"}])
        shown = public_event(dict(type="tree", seq=3, ms=0, changes=[node]))
        self.assertNotIn("private", json.dumps(shown))
        self.assertEqual(shown["changes"][0]["api"][0]["reasoning_tokens"], 40)
        self.assertNotIn("private", json.dumps(clean(dict(thoughts="private", chainOfThought="private",
                                                          credentials="private", apiKey="private"))))

    def test_failed_dispatch_ends_the_activity(self):
        class Unavailable(Census):
            def ask(self, *args):
                raise RuntimeError("No connection")

        with tempfile.TemporaryDirectory() as tmp:
            source = resource("census")
            output = Path(tmp) / "study"
            agents = Unavailable(source)
            config = dict(agents.settings(), trace="metadata")
            research = Research(config, agents=agents, output=output)
            asyncio.run(research.run(json.loads((source / "problem.json").read_text())))
            events = list(map(json.loads, (output / PRIVATE / "trace.jsonl").read_text().splitlines()))
            start, stop = [e for e in events if e["type"] == "message"]
            self.assertEqual(stop["kind"], "call_error")
            self.assertEqual(stop["agent_id"], start["agent_id"])
            self.assertEqual(start["call"], stop["call"])
            self.assertEqual(stop["role"], "researcher")
            self.assertIsNone(stop["body"])
            self.assertFalse(events[-1]["solution"])
