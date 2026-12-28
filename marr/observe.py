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
SENSITIVE = re.compile(r"(?:^|[_-])(?:authorization|cookie|secret|access[_-]?token|refresh[_-]?token|api[_-]?key|"
                       r"private[_-]?key|token|password|credentials|client[_-]?secret|session[_-]?token)$", re.I)
HIDDEN = {"reasoning", "reasoning_content", "chain_of_thought", "thinking", "analysis_trace",
          "private_reasoning", "encrypted_content", "thoughts", "analysis", "chainofthought", "reasoningcontent"}
SECRET = re.compile(r"""\b(?:Bearer\s+|sk-|gh[pousr]_|github_pat_)[a-z0-9._~+/=-]+"""
                    r"""|(?:^|[\s"'?&])(?:api[_-]?key|password|authorization|access[_-]?token|client[_-]?secret)"""
                    r"""["']?\s*[:=]\s*["']?(?:Bearer\s+)?[^\s"',}\]&]+"""
                    r"""|-----BEGIN [\w ]*PRIVATE KEY-----.*?(?:-----END [\w ]*PRIVATE KEY-----|\Z)""",
                    re.I | re.S)
PRIVATE_FIELDS = {k.replace("_", "") for k in HIDDEN}
TREE_FIELDS = ("id", "parent", "parents", "depth", "kind", "phase", "status", "attempts", "dependencies",
               "started", "number", "subject", "outcome", "pending_candidate")


def private_field(key):
    return re.sub(r"[\s_-]", "", key.casefold()) in PRIVATE_FIELDS


def public_evidence(value):
    """Exclude reserved metadata at ingress. Never modify a bound certificate or a supplied attachment."""
    if isinstance(value, dict):
        return {k: public_evidence(v) for k, v in value.items() if not private_field(k) and not SENSITIVE.search(k)}
    if isinstance(value, list):
        return [public_evidence(v) for v in value]
    if isinstance(value, str) and value.lstrip().startswith(("{", "[")):
        try:
            obj = json.loads(value)
            filtered = public_evidence(obj)
            if filtered != obj:
                return encode(filtered)
        except (ValueError, RecursionError):
            pass
    return value


def confidential(data):
    """Reject detectable secrets at export. Never rewrite evidence to force a pass."""
    if isinstance(data, dict):
        return any(private_field(k) or SENSITIVE.search(k) or SECRET.search(k) or confidential(v)
                   for k, v in data.items())
    if isinstance(data, list):
        return any(map(confidential, data))
    if isinstance(data, str):
        if SECRET.search(data):
            return True
        if data.lstrip().startswith(("{", "[", '"')):
            try:
                return confidential(json.loads(data))
            except RecursionError:
                return True
            except ValueError:
                pass
    return False


def clean(data):
    """Only journal application data. Drop credentials, attachment bytes and private reasoning."""
    if isinstance(data, dict):
        out = {}
        for k, v in data.items():
            key = str(k)
            if private_field(key):
                continue
            if SENSITIVE.search(key):
                out[key] = "[redacted]"
            elif key == "artifacts" and isinstance(v, list):
                out[key] = [clean(a["name"]) for a in v if isinstance(a, dict) and type(a.get("name")) is str]
            else:
                out[SECRET.sub("[redacted]", key)] = clean(v)
        return out
    if isinstance(data, (list, tuple)):
        return [clean(value) for value in data]
    if isinstance(data, str):
        if data.lstrip().startswith(("{", "[")):
            try:
                obj = json.loads(data)
                filtered = clean(obj)
                if obj != filtered:
                    return encode(filtered)
            except (ValueError, RecursionError):
                if re.search(r'(?i)(?:reasoning|thinking|chain[_-]?of[_-]?thought|secret|password|api[_-]?key)', data):
                    return "[redacted]"
        return SECRET.sub("[redacted]", data)
    return data


def metadata(node):
    """Shared live trees and metadata journals carry no problem, evidence or decision text."""
    return {k: node[k] for k in TREE_FIELDS if k in node}


def snapshot(result):
    """Rebuild the shareable final tree from the inspected record, without a journal."""
    nodes = {}
    for key, node in result["problems"].items():
        parents = node["parents"]
        common = dict(depth=node["depth"], started=node["started"])
        nodes[key] = dict(common, id=key, parent=parents[0] if parents else None, parents=parents,
                          kind="formalization" if node["level"] else "task", status=node["status"],
                          phase=node["status"], attempts=len(node["attempts"]),
                          pending_candidate="candidate" in node and node["status"] != "solved",
                          dependencies=node.get("dependency_order", sorted(node["dependencies"])))
        for i, item in enumerate(node["hypotheses"], 1):
            ident = f"{key}.H{i}"
            nodes[ident] = dict(common, id=ident, parent=key, kind="hypothesis", phase="hypothesis", number=i,
                                status=item.get("outcome", "untested"),
                                **{k: item[k] for k in ("subject", "outcome") if k in item})
    info = result["monitor"]
    return dict(version=1, mode=result["mode"], status=result["status"], nodes=nodes,
                started=info["started"], elapsed_ms=info["elapsed_ms"], messages=info["messages"])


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
                "api", "subscription", "pending_candidate")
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
        self.append("tree", changes=[metadata(n) for n in changes] if self.trace == "metadata" else changes)
        if self.output:
            public = dict(self.tree, nodes={k: metadata(n) for k, n in self.nodes.items()})
            atomic(self.output / "tree.json", encode(public))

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
        if kind == "request" and isinstance(body, dict):
            # Repair copies and file pages can contain arbitrary text or binary data.
            body = {k: v for k, v in body.items() if k not in ("rejected", "resource", "previous_resources")}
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
        # archive.write published the deterministic final snapshot before report.json.
