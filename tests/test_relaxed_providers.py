"""Exercise metering, transports and trusted programs without dispatching a model."""

import asyncio
from copy import deepcopy
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

from marr.__main__ import read
from marr.chat import BadResponse, Chat, decode_reply
from marr.config import Exhausted, config, goal
from marr.engine import Research
from marr.kernel import Invalid, encode
from marr.meter import Ledger
from marr.plans import Plan, authenticate, decode
from marr.reflection import applicable, contrasts
from marr.study import Researchers
from marr.wire import loads, packet
from test_relaxed_roles import Counter, GOAL


def settings(**options):
    return config(dict(models=["codex"], backend="plan", plan_budget=dict(tokens_only=True),
                       limits=dict(max_tokens=100000, **options)))


class Transport(unittest.TestCase):
    def test_explicit_data_and_nested_duplicate_keys(self):
        obj = goal(dict(problem="測" * 13000, success="exact", data=list(range(50000))))
        self.assertGreater(len(encode(obj)), 220000)
        with TemporaryDirectory() as temp:
            path = Path(temp) / "data.json"
            path.write_text('{"rows":[{"a":1,"a":2}]}')
            with self.assertRaisesRegex(ValueError, "Duplicate JSON key 'a'"):
                read(path)
        with self.assertRaises(Invalid):
            goal(dict(obj, data_path="/arbitrary"))
        for bad in ("Infinity", "-Infinity", "NaN", "1e9999"):
            with self.assertRaises(ValueError):
                loads(bad)

    def test_multipart_and_only_one_unambiguous_answer(self):
        msg = dict(content=[dict(type="text", text='{"answer":'), dict(type="output_text", text="7}")])
        one = dict(message=msg)
        self.assertEqual(Chat.parse(dict(choices=[one])), {"answer": 7})
        with self.assertRaises(BadResponse):
            Chat.parse(dict(choices=[one, one]))
        msg["content"].append(dict(type="image_url", image_url="unused"))
        with self.assertRaises(BadResponse):
            Chat.parse(dict(choices=[one]))
        for source in ['\ufeff```JSON\n{"x":1}\n```', '~~~application/json{"x":1}~~~', ' ```{"x":1}``` ']:
            self.assertEqual(decode_reply(source), {"x": 1})
        for bad in ['{} {}', '[]', 'prefix {}', '{"x":1,"x":2}', '{"x":NaN}', '```{}```\n```{}```']:
            with self.assertRaises(BadResponse):
                decode_reply(bad)

    def test_real_utf8_envelope_and_authorized_http_body(self):
        cfg = config(dict(backend="chat", models=["local"], endpoint="http://localhost/",
                          limits=dict(max_tokens=9000, response_bytes=20)))
        client = Chat(cfg)
        body = client.prepare("researcher", "local", dict(goal=GOAL, dependencies=[], note="東京🙂" * 40))
        self.assertEqual(Ledger.envelope(body)[0], len(packet(body).encode()) + 256)
        self.assertIn("東京", packet(body))
        self.assertNotIn("東京", encode(body))
        with patch("marr.chat.urllib.request.build_opener") as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value = b" " * 21
            with self.assertRaisesRegex(RuntimeError, "exceeds 20 bytes"):
                client.send(body)
            response.read.assert_called_once_with(21)
            self.assertEqual(opener.return_value.open.call_args.args[0].data, packet(body).encode())

    def test_plan_headroom_is_explicit_and_never_an_output_guarantee(self):
        ledger = Ledger(settings(reserve_tokens=500))
        self.assertEqual((ledger.available(), ledger.limit), (99500, 100000))
        with self.assertRaises(Invalid):
            settings(reserve_tokens=100001)
        with self.assertRaisesRegex(ValueError, "cannot be enforced"):
            Plan(settings(max_output_tokens=8))

    def test_authentication_fails_closed_on_api_key_mode(self):
        with patch.dict(os.environ, {}, clear=True), patch("marr.plans.codex_read", new_callable=AsyncMock) as mode, \
                patch("marr.plans.subprocess.run") as legacy:
            mode.return_value = "chatgpt"
            authenticate("codex", ".")
            mode.return_value = "apiKey"
            with self.assertRaises(Exhausted):
                authenticate("codex", ".")
            legacy.assert_not_called()
            mode.side_effect = OSError()
            legacy.return_value = subprocess.CompletedProcess([], 0, b"", b"Logged in using ChatGPT\n")
            authenticate("codex", ".")
            legacy.return_value = subprocess.CompletedProcess([], 0, b"Not logged in using ChatGPT", b"")
            with self.assertRaises(Exhausted):
                authenticate("codex", ".")

    def test_duplicate_terminal_receipts_do_not_overwrite_usage(self):
        event = dict(type="result", result='{"answer":3}', usage=dict(input_tokens=4, output_tokens=2))
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            decode("claude", packet(event) + "\n" + packet(dict(event, is_error=True)))

    def test_cli_failure_with_and_without_receipt(self):
        for receipt in (True, False):
            cfg = dict(backend="plan", models=["codex"], plan_budget=dict(tokens_only=True),
                       limits=dict(max_tokens=100000))
            engine = Research(cfg)
            out = packet(dict(type="turn.completed", usage=dict(input_tokens=38, output_tokens=12))) if receipt else ""
            failure = subprocess.CalledProcessError(1, [], output=out.encode(), stderr=b"unauthorized SECRET_PAYLOAD")
            with patch.object(Plan, "admit"), patch("marr.plans.subprocess.run", side_effect=failure) as dispatch:
                result = asyncio.run(engine.run(GOAL))
            self.assertEqual(result["status"], "paused")
            self.assertEqual(dispatch.call_count, 1)
            call, = result["usage"]["calls"]
            self.assertEqual(call["receipt"], receipt)
            self.assertIn("authentication failed", call["provider_error"])
            self.assertNotIn("SECRET_PAYLOAD", encode(result))
            self.assertEqual(call.get("total_tokens"), 50 if receipt else None)


class Studies(unittest.TestCase):
    def test_trusted_study_deadline_is_per_round_and_stderr_private(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "researcher.py").write_text("raise RuntimeError('PRIVATE_STDERR')")
            (root / "verifier.py").write_text("print('{}')")
            programs = Researchers(root)
            cfg = programs.settings()
            for seconds in (None, 123):
                cfg["limits"]["study_seconds"] = seconds
                local = Research(cfg, agents=programs).round.agents
                self.assertEqual(local.timeout, seconds)
                with self.assertRaisesRegex(RuntimeError, "^researcher exited with status 1$"):
                    local.ask("researcher", None, {})
            self.assertEqual(programs.timeout, 90)

    def test_matched_interventions_do_not_expand_authority(self):
        record = asyncio.run(Research(agents=Counter()).run(GOAL))
        trial = deepcopy(record)
        trial["settings"]["limits"]["verify_seconds"] += 1
        with patch("marr.reflection.costs", side_effect=lambda r: dict(decisions=1 if r is trial else 2)):
            plans = list(contrasts([("a", record), ("b", trial)]))
            self.assertEqual([p["design"]["factor"] for p in plans], ["verify_seconds"])
            trial["settings"]["limits"]["max_tokens"] += 1
            self.assertFalse(list(contrasts([("a", record), ("b", trial)])))
        self.assertFalse(applicable(dict(backend="plan"), "max_tokens"))
        self.assertFalse(applicable(dict(backend="plan"), "max_output_tokens"))
        self.assertTrue(applicable(dict(backend="study"), "study_seconds"))


class Boundaries(unittest.TestCase):
    def test_chat_cannot_supply_transport_diagnostics(self):
        engine = Research(dict(backend="chat", models=["local"], endpoint="http://localhost/",
                               limits=dict(max_tokens=4200)))
        engine.round.agents.send = lambda body: dict(
            choices=[dict(message=dict(content='{"dead_end":"Unavailable."}'))],
            usage=dict(prompt_tokens=1100, completion_tokens=200), provider_error="UNTRUSTED_METADATA")
        result = asyncio.run(engine.run(GOAL))
        self.assertNotIn("UNTRUSTED_METADATA", encode(result))
        self.assertNotIn("provider_error", result.get("stop_codes", []))
        self.assertGreater(len(result["usage"]["calls"]), 0)

    def test_certificate_size_uses_utf8_and_preserves_legacy_identity(self):
        from marr.proof import Compiler, Verifier
        payload = dict(level=0, data=["測" * 10000] * 10, answer=10,
                       contract=dict(kind="python", format="count", predicate="answer == len(data)"))
        self.assertGreater(len(encode(payload)), 512000)
        code = Compiler().build(payload)
        self.assertTrue(Verifier().check(payload, code)[0])
        with self.assertRaisesRegex(Invalid, "UTF-8 bytes"):
            Compiler().build(dict(payload, data=payload["data"] * 2))

    def test_separate_data_file_is_materialized_for_offline_replay(self):
        import sys
        with TemporaryDirectory() as temp:
            base = Path(temp)
            data = base / "data.json"
            data.write_text('{"counts":[1,2,5]}')
            out = base / "paused"
            cmd = [sys.executable, "-m", "marr", "run", "--goal", "Sum counts", "--success", "Total",
                   "--data-file", data, "--out", out, "--quiet", "--provider", "codex", "--max-tokens", "0"]
            self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 5)  # Paused before dispatch.
            self.assertEqual(read(out / "problem.json")["data"], read(data))
            self.assertEqual(read(out / "report.json")["usage"]["plan_calls"], 0)
