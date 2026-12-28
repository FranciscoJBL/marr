"""One compact, checked receipt for the coordinating chat."""

from collections import Counter
from pathlib import Path

from .replay import read_report
from .archive import inspect
from .checkpoints import active, source
from .config import goal
from .design import brief as design_brief
from .kernel import encode, require
from .meter import measurements, tickets


def audit(directory, expected=None, *, attachment_bytes=None):
    if active(directory):
        # Recovery snapshots deliberately represent the state *after* an interruption.
        # They may also rotate under a reader. Leave the live graph to the monitor.
        return dict(status="running", stop=None, replayed=False,
                    tree=str(Path(directory) / "tree.json"))
    path = source(directory)
    report = read_report(path)
    require(report["version"] == 5, "Audit requires a v1 archive")
    root = report["root"]
    if expected is not None:
        require(encode(goal(expected)) == encode(root["goal"]), "Changed question")
    _, certificates = inspect(report, path, attachment_bytes=attachment_bytes)
    status = report["status"]
    measurements(report)
    usage = report["usage"]
    backend = report["settings"]["backend"]
    remote = backend in ("chat", "plan")
    previous = [*report["previous"], report]
    total = [r["usage"]["total_tokens"] for r in previous]
    used, limit = usage["total_tokens"], usage["max_tokens"]
    remaining = max(0, limit - used) if remote and used is not None else None
    calls = tickets(report)
    requests = dict(Counter(t["role"] for t in calls))
    decisions = None
    if all(type(t.get("replied")) is bool for t in calls):
        decisions = dict(Counter(t["role"] for t in calls if t["replied"]))
        if backend == "handoff":
            require(sum(decisions.values()) == usage["host_decisions"], "Inconsistent host decisions")
    elif backend == "handoff":
        # In earlier serial handoffs a failed envelope triggered a pause on the last request.
        count = usage["host_decisions"]
        require(type(count) is int and 0 <= count <= len(calls), "Invalid host decision count")
        decisions = dict(Counter(t["role"] for t in calls[:count]))
    reason = root.get("reason", "")
    category = status
    if status == "paused" and "stop_codes" in report:
        category = report["stop_codes"][0]
    elif status == "paused":
        # Before structured stop codes, reports preserved only the human explanation.
        if "interrupted" in report:
            category = "interrupted"
        elif usage.get("unconfirmed_reservation") or "zero provider usage" in reason:
            category = "unreconciled_usage"
        elif usage.get("subscription", {}).get("stop"):
            category = "plan_guard"
        elif reason.startswith("Host "):
            category = "host_interrupted"
        elif remaining == 0 or "token budget" in reason.lower() or "token allowance" in reason.lower():
            category = "token_admission"
        elif reason.startswith("Provider error"):
            category = "provider_error"
        else:
            category = "pending"
    if status == "dead_end" and root.get("stop_reviews"):
        category = "reviewed_blocker"
    brief = reason if len(reason) <= 800 else reason[:797].rsplit(" ", 1)[0] + "..."
    result = dict(backend=backend, status=status, stop=category, reason=brief,
                  replayed=status == "solved", certificates=len(certificates), round=report["round"],
                  role_requests=requests, role_decisions=decisions, provider_calls=len(usage["calls"]),
                  cost_usd=usage["cost_usd"], tokens_used=used, token_limit=limit if remote else None, tokens_remaining=remaining,
                  all_round_tokens=sum(total) if None not in total else None,
                  repairs=usage["repairs"], redirects=sum(not row["accept"] for row in root.get("stop_reviews", [])),
                  report=str(path / "report.html"))
    if root.get("designs"):
        result.update(design_count=len(root["designs"]))
        if root.get("origin") == "validator":
            result.update(design=design_brief(root))
    if category == "reviewed_blocker":
        result["missing"] = root["stop_reviews"][-1]["missing"]
    if status == "solved":
        last = root["attempts"][-1]
        result.update(answer=root["answer"], basis=root["origin"], negative_control="negative_control" in last,
                      validation_scope=last.get("validation_scope", "witness"),
                      positive_control=last.get("positive_passed"),
                      assumptions=sorted({term for n in report["problems"].values() if n["status"] == "solved"
                                          for term in n["candidate"]["assumptions"]}))
    if "subscription" in usage:
        result["plan_points"] = usage["subscription"]["points"]
    if backend == "handoff":
        result["accounting"] = "Host-managed workers. Identities and token consumption are not provider-verified."
        result["host_decisions"] = usage.get("host_decisions")
    if status == "paused":
        result["pending"] = root.get("next")
        result["stop_codes"] = report.get("stop_codes", [category])
    for key in ("answer", "assumptions", "missing"):
        if key in result and len(encode(result[key])) > 4096:
            result.pop(key)
            result[key + "_report"] = str(path / "report.json")
    return result
