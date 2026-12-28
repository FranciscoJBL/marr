"""Portable problem graph, content-addressed evidence and offline checks for v1."""

import re
from pathlib import Path
from tempfile import NamedTemporaryFile

from .artifacts import relative
from . import design, inquiry
from .handoff import Handoff
from .assurance import assess_controls, check_stop, control
from .config import Limits, goal
from .coordination import fingerprint, hex_id, obligation, target_id
from .decisions import SCOPE_FIELDS, binding, check_spec, dependency, premises, proof, signature
from .kernel import encode, require
from .proof import Compiler, Verifier, digest, proof_path
from .regressions import check_accepted
from .report import code, e, inline, usage_panel

TERMINAL = {"solved", "dead_end", "known"}


def folder(key):
    require(re.fullmatch(r"R|P[1-9][0-9]*", key), "Invalid problem ID")
    return "tasks" if key == "R" else "tasks/subcases/" + key


def index(nodes):
    found = {"witnesses": [], "methods": []}
    for _, n in sorted(nodes.items()):
        if n["status"] != "solved":
            continue
        last = n["attempts"][-1]
        row = dict(node=n["id"], report=folder(n["id"]) + "/REPORT.md",
                   scope=target_id(n), obligation=obligation(n), basis=n["origin"],
                   dependencies=last["dependencies"], assumptions=last["candidate"]["assumptions"],
                   evidence=last["candidate"]["evidence"], refs=last["candidate"]["refs"], proof=last["sha256"])
        if "validation_scope" in last:
            row["validation_scope"] = last["validation_scope"]
        found["witnesses"].append(dict(row, status="solved"))
        if n["level"]:
            found["methods"].append(dict(row, status="reviewed", target=n["target"],
                                         rejected_example=True, kind=n["answer"]["kind"]))
        elif last.get("validation_scope") == "validator":
            target = dict(level=0, goal=n["goal"])
            found["methods"].append(dict(row, status="reviewed", target=target,
                                         rejected_example=True, kind=n["contract"]["kind"]))
    return found


def links(nodes, prefix=""):
    rows = []
    for n in nodes.values():
        key = n["id"]
        parents = ", ".join(n["parents"]) or "central question"
        rows.append(f'- [{key}]({prefix}{folder(key)}/REPORT.md) · {inline(n["goal"]["problem"])} '
                    f'· **{n["status"]}** · {parents}')
        for a in n["artifacts"]:
            rows.append(f'  - [{inline(a["name"])}]({prefix}{folder(key)}/{relative(a)})')
    return "\n".join(rows)


def mini(node):
    key = node["id"]
    base = "../" if key == "R" else "../../../"
    lines = [f'# {key} · {inline(node["goal"]["problem"])}', "",
             "**" + node["status"] + "** · " + inline(node.get("reason", "")), "",
             "## Success criterion", "", inline(node["goal"]["success"])]
    if "retrieval_design" in node:
        lines += ["", "## Retrieval criterion", "", "    " + encode(node["retrieval_design"])]
    for d in node.get("designs", []):
        lines += ["", "## Validation design · " + inline(d["by"]), "", inline(d["hypothesis"]),
                  "", "Falsifier · " + inline(d["falsifier"]), "", "Scope · " + inline(d["scope"]),
                  "", "    " + encode(d["contract"])]
    if node.get("hypotheses"):
        lines += ["", "## Hypotheses", ""]
        for item in node["hypotheses"]:
            lines.append("- " + inline(item["hypothesis"]) + " · " + inline(item.get("test", ""))
                         + " · " + item["timing"] + " · " + item.get("outcome", "untested"))
            if "subject" in item:
                lines.append(f'  - [{item["subject"]}]({base}{folder(item["subject"])}/REPORT.md) · '
                             + inline(item["check"]["predicate"]) + " · " + inline(item.get("reason", "Pending")))
            elif "check" in item and "reason" in item:
                lines.append("  - " + inline(item["check"]["predicate"]) + " · " + inline(item["reason"]))
    if node.get("literature"):
        record = node["literature"]
        lines += ["", "## Literature", "", inline(record["claim"]), "", inline(record["reason"])]
        for ref in record["references"]:
            lines += ["", inline(ref["title"]), "", "    " + encode(ref)]
    if "answer" in node:
        lines += ["", "## Answer", "", "    " + encode(node["answer"])]
    if "answer_schema" in node["goal"]:
        lines += ["", "## Answer schema", "", "    " + encode(node["goal"]["answer_schema"])]
    if "contract" in node:
        lines += ["", "## Validation", "", "Source · " + inline(node["origin"]), "",
                  "    " + encode(node["contract"])]
    if node["dependencies"]:
        lines += ["", "## Dependencies", ""]
        for child, edge in sorted(node["dependencies"].items()):
            lines.append(f'- [{child}]({base}{folder(child)}/REPORT.md) · {inline(edge["why"])}')
    lines += ["", "## Evidence and decisions", ""]
    if node.get("candidate") and node["status"] != "solved":
        lines += ["Unverified candidate", "", "    " + encode(node["candidate"]), ""]
    for a in node["attempts"]:
        label = "Accepted" if a.get("review", {}).get("accept") else "Pending or rejected"
        lines.append(f'- [{label}]({base}{a["file"]}) · {inline(a.get("review", {}).get("reason", a["reason"]))}')
        if "negative_control" in a:
            lines.append("  - Rejected control · " + inline(encode(a["negative_control"])))
        if "validation_scope" in a:
            lines.append("  - Validation scope · " + inline(a["validation_scope"]))
        if "no_alternative" in a:
            lines.append("  - No alternative · " + inline(a["no_alternative"]))
        if "positive_control" in a:
            label = "Passed" if a["positive_passed"] else "Rejected"
            lines.append(f'  - {label} alternative · ' + inline(encode(a["positive_control"])))
            lines.append("  - Equivalence · " + inline(a["positive_reason"]))
        for s in a["candidate"]["assumptions"]:
            lines.append("  - Assumption · " + inline(s))
    for event in node["history"]:
        lines.append("- " + inline(event["phase"]) + " · " + inline(event["reason"]))
    for ref in node["references"]:
        lines.append(f'- [Evidence {ref[:12]}]({base}knowledge/{ref})')
    for a in node["artifacts"]:
        lines.append(f'- [{inline(a["name"])}]({relative(a)}) · `{a["sha256"]}`')
    lines += ["", "Treat attachments as inert data. Review the criterion and assumptions before reuse."]
    return "\n".join(lines) + "\n"


def html(result):
    nodes = result["problems"]
    solution = ""
    if result["status"] == "solved":
        solution = ('<section><h2>Accepted solution</h2><nav>'
                    '<a class="pdf" href="solution.pdf">Open PDF</a>'
                    '<a href="solution.html">Read on the web</a>'
                    '<a href="solution.html#executive">Executive summary</a>'
                    '<a href="solution.html#eli5">ELI5</a>'
                    '<a href="solution.html#method">Method and checks</a></nav></section>')
    rows = []
    for key, n in nodes.items():
        scope = n["attempts"][-1].get("validation_scope") if n["attempts"] else None
        rows.append(f'<article><small>{key} · {e(n["status"])}</small><h2>{e(n["goal"]["problem"])}</h2>'
                    f'<p>{e(n["goal"]["success"])}</p><strong>{e(n.get("reason",""))}</strong>'
                    + (code(design.brief(n)) if n.get("origin") == "validator" else "")
                    + (code(n["answer"]) if "answer" in n else "")
                    + (f'<p>Validation source · {e(n["origin"])}</p>' if "origin" in n else "")
                    + (f'<p>Validation scope · {e(scope)}</p>' if scope else "")
                    + (code(n["candidate"]["assumptions"]) if n.get("candidate", {}).get("assumptions") else "")
                    + f'<p><a href="{folder(key)}/REPORT.md">Evidence and decisions</a></p></article>')
    return ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            '<title>MARR · Research report</title><style>body{font:16px/1.55 system-ui;background:#f1f5f9;'
            'color:#153248;margin:3em auto;padding:0 1em;max-width:900px}article,section{background:white;'
            'padding:1.5em;margin:1em 0;border-radius:14px}small,a{color:#066857}pre{white-space:pre-wrap}'
            'body{overflow-wrap:anywhere}.metrics{display:flex;flex-wrap:wrap;gap:1em}span{display:block}'
            'nav{display:flex;align-items:center;gap:1em;flex-wrap:wrap}section h2{margin-top:0}'
            '.pdf{padding:.65em 1.25em;border-radius:8px;background:#066857;color:white;'
            'text-decoration:none;font-weight:650}.pdf:hover{background:#10463f}'
            '</style><small>MARR / 1.0</small><h1>Research report · ' + e(result["status"]) +
            '</h1>' + solution + '<a href="findings.json">Findings</a> · <a href="graph.json">Knowledge graph</a>'
            '<section><h2>Round ' + str(result["round"]) + '</h2>' + usage_panel(result["usage"]) +
            '</section>' + "".join(rows))


def graph(nodes):
    return {k: {"problem": n["goal"]["problem"], "status": n["status"],
                "dependencies": list(n.get("dependency_order", n["dependencies"])), "references": n["references"],
                "parents": n["parents"], "level": n["level"], "hypotheses": n["hypotheses"],
                **({"design": design.brief(n)} if n.get("origin") == "validator" else {})}
            for k, n in nodes.items()}


def write(result, out, blobs, *, linked=None):
    from .observe import atomic
    if linked is None:
        for ref, data in blobs.items():
            (out / "knowledge" / ref).write_bytes(data)
    for n in result["problems"].values():
        path = out / folder(n["id"])
        path.mkdir(parents=True, exist_ok=True)
        (path / "REPORT.md").write_text(mini(n), encoding="utf-8")
        for a in n["artifacts"]:
            dest = path / relative(a)
            dest.parent.mkdir(parents=True, exist_ok=True)
            if linked:
                linked(out / "knowledge" / a["sha256"], dest)
            else:
                dest.write_bytes(blobs[a["sha256"]])
    for name, data in (("findings", result["findings"]), ("graph", graph(result["problems"])),
                       ("regressions", result["regressions"])):
        (out / (name + ".json")).write_text(encode(data), encoding="utf-8")
    (out / "events.jsonl").write_text("".join(encode(e) + "\n" for e in result["events"]), encoding="utf-8")
    if result["status"] == "solved":
        from .solution import render
        for name in ("solution.pdf", "solution.html"):
            body = render(result, name, out)
            with NamedTemporaryFile(dir=out, delete=False) as presentation:
                presentation.write(body)
            Path(presentation.name).replace(out / name)
    (out / "report.html").write_text(html(result), encoding="utf-8")
    atomic(out / "report.json", encode(result))


def inspect(result, path):
    """Never import code or follow paths from a checkpoint."""
    root = Path(path)
    nodes = result["problems"]
    require(result["version"] == 5 and nodes["R"] == result["root"]
            and result["status"] == nodes["R"]["status"], "Changed root")
    require(result["digest"] == fingerprint({k: v for k, v in result.items() if k != "digest"}),
            "Run record changed")
    require(nodes["R"]["level"] == 0 and "target" not in nodes["R"], "Changed problem type")
    if "run_id" in result:
        require(re.fullmatch("[0-9a-f]{32}", result["run_id"]), "Invalid run identity")
    timeout = Limits.parse(result["settings"]["limits"]).verify_seconds
    files = set()

    def read(name):
        dest = root
        for part in Path(name).parts:
            dest /= part
            require(not dest.is_symlink(), "Linked archive entry")
        files.add(str(name))
        return dest.read_bytes()

    blobs = {}
    for ref in result["knowledge"]:
        require(hex_id(ref), "Invalid evidence ID")
        data = read("knowledge/" + ref)
        require(digest(data) == ref, "Changed evidence")
        blobs[ref] = data
    incoming = {k: [] for k in nodes}
    visited = []
    for key, n in sorted(nodes.items()):
        path = folder(key)
        require(n["id"] == key and n["status"] in TERMINAL | {"paused", "error"}, "Invalid problem state")
        if result["settings"].get("agent_review"):
            check_stop(n)
        if n["status"] == "known":
            require("literature" in n and n["literature"]["confidence"] == "high"
                    and n["literature"]["score"] == 3, "Unreviewed source claim")
        if n["status"] == "paused":
            require(n.get("next") in ("investigating", "verifying", "literature", "assessing"), "Invalid pending decision")
            if n["next"] == "literature":
                require(n.get("literature", {}).get("score") == 2, "Missing source review material")
        else:
            require("next" not in n, "Unexpected pending decision")
        if "candidate" in n:
            c = n["candidate"]
            require({c["evidence"], *c["refs"]} <= set(n["references"]), "Detached candidate")
        require(read(path + "/REPORT.md") == mini(n).encode(), "Stale problem report")
        goal(n["goal"])
        design.inspect(n)
        require(set(n["references"]) <= blobs.keys(), "Missing supporting evidence")
        for a in n["artifacts"]:
            data = read(path + "/" + relative(a))
            require(data == blobs[a["sha256"]] and len(data) == a["size"], "Changed artifact")
        if "dependency_order" in n:
            order = n["dependency_order"]
            require(type(order) is list and all(type(k) is str for k in order)
                    and sorted(order) == sorted(n["dependencies"]), "Invalid dependency order")
        for child, edge in n["dependencies"].items():
            expected, _ = dependency(n, edge)
            require(signature(expected) == signature(nodes[child]), "Incorrect dependency")
            incoming[child].append(key)
        if "contract" in n["goal"]:
            require(n["goal"]["contract"] == n["contract"] and n["origin"] == "input", "Changed pinned check")
        if "contract" in n:
            check_spec(n["contract"], n["level"])
        if n.get("origin") == "dependency":
            child = nodes[n["method_source"]]
            require(child["id"] in n["dependencies"] and child["status"] == "solved"
                    and child["level"] == n["level"] + 1 and child["answer"] == n["contract"],
                    "Unverified method source")
        accepted = False
        for i, a in enumerate(n["attempts"], 1):
            require(not accepted and a["file"] == proof_path(key, i), "Invalid attempt sequence")
            code_bytes = read(a["file"])
            require(digest(code_bytes) == a["sha256"], "Changed certificate")
            candidate = a["candidate"]
            require(a.get("review", {}).get("accept") is True or
                    not any(k in a for k in (*SCOPE_FIELDS, "negative_control")),
                    "Controls require a completed review")
            require({candidate["evidence"], *candidate["refs"]} <= set(n["references"]), "Missing candidate evidence")
            if "contract" in n["goal"]:
                require(a["contract"] == n["goal"]["contract"], "Changed fixed method")
            trial = dict(n, contract=a["contract"])
            require(set(a["dependencies"]) <= n["dependencies"].keys()
                    and re.fullmatch(r"(researcher|validator)-[1-9][0-9]*", a["by"])
                    and ("design" in a or a["by"].startswith("researcher-")), "Invalid validation provenance")
            if "source" in a:
                source = a["source"]
                require(hex_id(source["run"]) and source["run"] in result["imports"]
                        and source["scope"] == target_id(n) and hex_id(source["proof"]),
                        "Unknown witness source")
            if "premises" in a:
                require(a["premises"] == premises(nodes, a["dependencies"]), "Changed reviewed premise")
            payload = proof(trial, candidate, blobs)
            require(Compiler().build(payload) == code_bytes, "Certificate differs from candidate")
            ok, _ = Verifier().check(payload, code_bytes, timeout)
            require(ok is a["passed"], "Validation verdict changed")
            if "review" in a:
                review = a["review"]
                require(ok and review["by"] == "verifier"
                        and review["binding"] == binding(trial, a), "Review detached from validation")
                accepted = review["accept"] is True
                required = key == "R" and result["settings"].get("agent_review")
                if any(k in a for k in SCOPE_FIELDS):
                    fields = assess_controls(trial, a, a, blobs, timeout, required)
                    stored = {k: a[k] for k in (*SCOPE_FIELDS, "negative_control") if k in a}
                    require(accepted and encode(fields) == encode(stored),
                            "Validation scope or control changed")
                elif "negative_control" in a or (accepted and required):
                    control(n, a, a, blobs, timeout)
            visited.append(a["file"])
        require((n["status"] == "solved") == accepted, "Missing independent acceptance")
        if accepted or n.get("next") == "verifying":
            if n["attempts"] and "source" in n["attempts"][-1]:
                require(n.get("reuse") == n["attempts"][-1]["source"], "Detached witness source")
            solved = sorted(k for k in n["dependencies"] if nodes[k]["status"] == "solved")
            require(n["attempts"] and a["dependencies"] == solved and
                    all(nodes[k]["status"] in TERMINAL for k in n["dependencies"]), "Pending dependencies")
        if accepted:
            check_accepted(n, result["regressions"], blobs, timeout)
            require(encode(n["answer"]) == encode(a["candidate"]["answer"]) and n["contract"] == a["contract"]
                    and encode(n["candidate"]) == encode(a["candidate"]), "Changed answer or method")
        if n.get("next") == "verifying":
            require(n["attempts"] and "review" not in a and a["passed"] and n["contract"] == a["contract"]
                    and encode(n["candidate"]) == encode(a["candidate"]), "Unverified pending review")
    for key in nodes:
        inquiry.inspect(nodes[key], nodes)
        require(set(nodes[key]["parents"]) == set(incoming[key]), "Invalid parent references")
    pending = ["R"]
    reached = set()
    while pending:
        key = pending.pop()
        require(key not in reached, "Repeated problem")
        reached.add(key)
        for child in nodes[key]["dependencies"]:
            incoming[child].remove(key)
            if not incoming[child]:
                pending.append(child)
    require(reached == nodes.keys(), "Cycle or disconnected problem")
    for area in ("tasks", "proofs", "knowledge"):
        base = root / area
        require(base.is_dir() and not base.is_symlink(), "Invalid archive directory")
        for p in base.rglob("*"):
            require(not p.is_symlink() and (p.is_dir() or p.relative_to(root).as_posix() in files),
                    "Unexpected archive content")
    require(result["findings"] == index(nodes), "Altered findings")
    for name, data in (("findings", result["findings"]), ("graph", graph(nodes)),
                       ("regressions", result["regressions"])):
        require(read(name + ".json") == encode(data).encode(), "Changed " + name)
    return blobs, visited


def run_id():
    from uuid import uuid4
    return uuid4().hex


def record(engine):
    """One public schema for the live round, without provider credentials."""
    root = engine.nodes["R"]
    usage = engine.round.usage()
    usage.update(peer_hints=sum("peer" in ticket for ticket in engine.round.calls),
                 peer_links=sum(event["phase"] == "link" for event in engine.events),
                 subdivisions=len(engine.nodes)-1, web_searches=engine.web.used, web_provider=engine.web.provider,
                 withheld=sum(event["phase"] == "withheld" for event in engine.events),
                 reused=sum("reuse" in n for n in engine.nodes.values()),
                 reused_methods=sum("imported_method" in n for n in engine.nodes.values()))
    public = profile(engine.cfg, engine.round.agents, engine.peer_hints)
    result = dict(version=5, run_id=engine.run_id, mode="research", round=engine.number, previous=engine.previous, serial=engine.serial,
                  root=root, problems=engine.nodes, knowledge=sorted(engine.blobs), status=root["status"],
                  usage=usage, settings=public, events=engine.events, findings=index(engine.nodes),
                  imports=engine.knowledge.imports, regressions=list(engine.knowledge.negatives.values()))
    result["digest"] = fingerprint(result)
    return result


def profile(cfg, agents, peer_hints):
    """Only the public evaluation conditions. Never reconstruct credentials from a report."""
    public = {k: cfg[k] for k in ("backend", "models", "roles", "limits", "prices",
              "distinct_reviewer_model", "plan_budget") if k in cfg}
    public["peer_hints"] = peer_hints
    if isinstance(agents, Handoff):
        public["backend"] = "handoff"
    if public["backend"] in ("chat", "plan", "handoff"):
        public["agent_review"] = 1
    if "web" in cfg:
        public["web"] = cfg["web"]
    if hasattr(agents, "fingerprints"):
        public.update(backend="study", programs=agents.fingerprints)
    return public
