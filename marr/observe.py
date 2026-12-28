"""Run-local task state and a journal of explicit protocol traffic. No provider envelopes."""

import json
import os
import re
import time
from datetime import datetime, timezone

from .kernel import encode

PRIVATE = ".marr"
LEGACY_PRIVATE = ".lighthouse"
PRIVATE_DIRS = frozenset((PRIVATE, LEGACY_PRIVATE))
SENSITIVE = re.compile(r"(?:^|[_-])(?:authorization|cookie|secret|access_token|refresh_token|api_?key|"
                       r"private_key|token|password|credentials|client_secret|session_token)$", re.I)
HIDDEN = {"reasoning", "reasoning_content", "chain_of_thought", "thinking", "analysis_trace",
          "private_reasoning", "encrypted_content", "thoughts", "analysis", "chainofthought", "reasoningcontent"}


def clean(data):
    """Only journal application data. Drop credentials, attachment bytes and private reasoning."""
    if isinstance(data, dict):
        out = {}
        for k, v in data.items():
            key = str(k)
            if key.lower() in HIDDEN:
                continue
            if SENSITIVE.search(key):
                out[key] = "[redacted]"
            elif key in ("explanation", "evidence") and isinstance(v, str) and v.startswith(("{", "[")):
                # Apply the same journal filters after the candidate's JSON was packed into text.
                try:
                    structured = json.loads(v)
                    out[key] = encode(clean(structured)) if encode(structured) == v else clean(v)
                except (ValueError, RecursionError):
                    out[key] = clean(v)
            elif key == "artifacts" and isinstance(v, list):
                out[key] = [a.get("name") for a in v if isinstance(a, dict)]
            else:
                out[key] = clean(v)
        return out
    if isinstance(data, (list, tuple)):
        return [clean(value) for value in data]
    if isinstance(data, str):
        return re.sub(r"(?i)\b(Bearer\s+|sk-)[a-z0-9._~+/-]{8,}", "[redacted]", data)
    return data


def atomic(path, content):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


# Only observable actions cross the transport boundary. Never use the provider
# envelope or a generated guess about what an agent is currently thinking.
ACTIONS = {
    "accept": "Reviewed evidence", "negative_control": "Checked a counterexample",
    "invalid_method": "Challenged the method", "counterexample": "Found a counterexample",
    "contract": "Proposed a test", "measure": "Proposed a measurement",
    "test": "Requested an experiment", "need": "Requested a prerequisite",
    "answer": "Proposed an answer", "evidence": "Provided evidence",
    "hypothesis": "Proposed a hypothesis", "read": "Requested a record",
    "search": "Requested a search", "dead_end": "Reported an obstacle",
    "known_solution": "Identified prior work", "note": "Recorded a note",
}
USAGE = ("input_tokens", "output_tokens", "cached_tokens", "total_tokens", "measured", "repair")


def activity(kind, body):
    if kind == "request":
        if "repair" in body:
            return "Correcting a decision"
        return {"design": "Designing a test", "measure": "Measuring a result",
                "choose": "Investigating", "validation": "Verifying evidence",
                "obstacle": "Reviewing an obstacle", "literature": "Reviewing sources"}.get(
                    body.get("stage") or body.get("phase"), "Working on the task")
    if kind == "reply":
        if type(body.get("accept")) is bool:
            return "Accepted the evidence" if body["accept"] else "Requested revision"
        return next((label for key, label in ACTIONS.items() if key in body), "Returned a decision")
    return {"handoff": "Assigned a dependency", "search": "Searching sources",
            "results": "Received sources", "call_error": "No usable reply"}.get(kind, kind)


def public_event(entry):
    """Owner-only preview of the task tree and application decisions, never raw prompts."""
    event = {k: entry[k] for k in ("type", "seq", "ms") if k in entry}
    if entry["type"] == "message":
        event.update({k: entry[k] for k in ("number", "node", "depth", "kind", "sender", "receiver",
                      "agent_id", "call", "role", "stage", "activity", "fields", "usage") if k in entry})
        event["body"] = None
        body = entry.get("body")
        if type(body) is dict:
            # Summarize explicit protocol messages only for a full journal.
            keys = {"reply": ("reason", "hypothesis", "scope", "dead_end", "invalid_method", "measure"),
                    "handoff": ("why",), "request": ("problem",)}.get(entry.get("kind"), ())
            if entry["kind"] == "request" and type(body.get("goal")) is dict:
                body = body["goal"]
            for key in keys:
                if isinstance(body.get(key), str):
                    event["summary"] = clean(body[key])[:600]
                    break
            if "activity" not in event:
                event["activity"] = activity(entry["kind"], entry["body"])
        elif isinstance(entry.get("summary"), str):
            event["summary"] = entry["summary"][:600]
    elif entry["type"] == "tree":
        # Skip raw candidates, arbitrary file payloads, retrieval results and evidence.
        keys = ("id", "parent", "parents", "depth", "kind", "problem", "success", "phase",
                "status", "reason", "dependencies", "attempts", "history", "method_source",
                "started", "hypothesis", "hypotheses", "outcome", "test", "subject", "number",
                "api", "subscription")
        event["changes"] = []
        columns = {"hypotheses": ("timing", "hypothesis", "test", "subject", "outcome", "reason"),
                   "history": ("phase", "reason", "round")}
        usage = USAGE + ("agent", "agent_id", "role", "task", "reasoning_tokens")
        for node in entry["changes"]:
            item = {k: node[k] for k in keys if k in node}
            for field in ("hypotheses", "history", "api", "subscription"):
                if field in item:
                    item[field] = [{k: row[k] for k in columns.get(field, usage) if k in row}
                                   for row in item[field] if isinstance(row, dict)]
            event["changes"].append(item)
    elif entry["type"] in ("run", "end"):
        event.update({k: entry[k] for k in ("mode", "started", "trace", "status", "usage",
                      "solution") if k in entry})
    return clean(event)


class Monitor:
    def __init__(self, output, mode, trace="full"):
        self.output = output
        self.private = output / PRIVATE if output else None
        self.trace = trace
        self.tree = {"version": 1, "mode": mode, "status": "running", "nodes": {}}
        self.nodes = self.tree["nodes"]
        self.seq = self.count = self.ms = 0
        self.owners = {}
        self.started = None

    def start(self):
        self.started = time.monotonic()
        self.tree["started"] = datetime.now(timezone.utc).isoformat()
        if self.private:
            from .watch import LivePage
            self.private.mkdir(mode=0o700)
            self.view = LivePage(self.private)
        self.append("run", mode=self.tree["mode"], started=self.tree["started"], trace=self.trace)

    def append(self, event_type, **data):
        self.seq += 1
        if self.private:
            entry = {"seq": self.seq, "ms": self.ms, "type": event_type, **data}
            with (self.private / "trace.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(encode(entry) + "\n")
            self.view.update(entry)

    def publish(self, *changes):
        for change in changes:
            current = self.nodes.setdefault(change["id"], {})
            current.update(change)
        self.tree.update(elapsed_ms=self.ms, messages=self.count)
        self.append("tree", changes=changes)
        if self.output:
            atomic(self.output / "tree.json", encode(self.tree))

    def message(self, node, kind, sender, receiver, body, **extra):
        self.count += 1
        if self.started is not None:
            self.ms = max(self.ms, int((time.monotonic() - self.started) * 1000))
        details = body if isinstance(body, dict) else {}
        extra["activity"] = activity(kind, details)
        if kind == "reply":
            extra["fields"] = [key for key in ACTIONS if key in details]
        if extra.get("call") in self.owners:
            extra["agent_id"] = self.owners[extra["call"]]
        self.append("message", number=self.count, node=node, depth=self.nodes[node]["depth"],
                    kind=kind, sender=sender, receiver=receiver,
                    body=clean(body) if self.trace == "full" else None, **extra)

    def finish(self, result):
        usage = result["usage"]
        self.tree.update(status=result["status"], elapsed_ms=self.ms, messages=self.count)
        solved = bool(self.output and result["status"] == "solved" and
                      all((self.output / name).is_file() for name in ("solution.html", "solution.pdf")))
        self.append("end", status=result["status"], solution=solved, usage={k: usage[k] for k in (
            "agents", "subagents", "subdivisions", "repairs", "instruction_chars", "context_chars",
            "input_tokens", "cached_tokens", "uncached_input_tokens", "cache_write_tokens", "output_tokens",
            "reasoning_tokens", "nonreasoning_output_tokens", "repair_tokens", "total_tokens", "cost_usd") if k in usage})
        if self.output:
            atomic(self.output / "tree.json", encode(self.tree))
