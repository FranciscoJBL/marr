"""Own problem creation, identity and cycle-free attachment of dependency batches."""

from .coordination import fingerprint, target_id
from .decisions import check_proposal, check_spec, dependency, signature, text
from .kernel import Invalid, check_level, require


def add(engine, spec, parent=None):
    key = "R" if parent is None else "P" + str(len(engine.nodes))
    n = dict(spec, id=key, parents=[parent["id"]] if parent else [], dependencies={},
             depth=parent["depth"] + 1 if parent else 0, status="investigating",
             attempts=[], history=[], references=[], artifacts=[], hypotheses=[], started=engine.monitor.ms)
    engine.nodes[key] = n
    engine.peers.add(n)
    engine.ids[signature(n)] = key
    if "contract" in n["goal"]:
        n.update(contract=check_spec(n["goal"]["contract"], n["level"]), origin="input")
    elif target_id(n) in engine.knowledge.methods:
        source, rule = engine.knowledge.methods[target_id(n)]
        n.update(contract=rule, origin="import", imported_method=source)
    engine.emit(n, "start", n["goal"]["problem"])
    engine.publish(n)
    return n


def premise_keys(node, nodes):
    """By default, a required solved dependency supports the claim. A method always does."""
    edges = node["dependencies"]
    failed = node.get("failed_methods", [])
    used = node.get("premises", [k for k, edge in edges.items()
                                 if not edge.get("optional") and nodes[k]["status"] == "solved"
                                 and not (failed and edge.get("purpose") == "validation"
                                          and fingerprint(nodes[k]["answer"]) in failed)])
    require(type(used) is list and all(type(k) is str and k in edges and nodes[k]["status"] == "solved"
                                       for k in used) and len(used) == len(set(used)),
            "List each solved premise once by dependency ID")
    keys = set(used)
    if node.get("origin") == "dependency":
        keys.add(node["method_source"])
    return sorted(keys)


def plan(engine, parent, requests, *, obstacle=None):
    """Resolve all edges before publishing any part of a combined decision."""
    require(type(requests) is list and requests, "Expected a nonempty need list")
    prepared = {}
    for request in requests:
        require(type(request) is dict and not {"reasons", "obstacle", "obstacles"} & request.keys(),
                "Expected a dependency object with why")
        linked = "id" in request
        if linked:
            source = request["id"]
            request = engine.peers.expand(parent, request, engine.nodes)
        spec, why = dependency(parent, request)
        if spec["level"]:
            try:
                check_level(spec["level"])
            except Invalid as exc:
                raise Invalid("Unsupported formalization level. Request an ordinary prerequisite instead.") from exc
        if engine.validation_first:
            if not linked:
                require("contract" not in spec["goal"], "Let the child validator design its own method")
            if spec["level"] > parent["level"]:
                require(parent.get("origin") != "input", "Input test stays fixed. Request an ordinary prerequisite.")
                require("contract" not in parent, "Report invalid_method to reopen validation")
        elif engine.agentic and not linked and "contract" in spec["goal"]:
            check_proposal(spec["goal"]["contract"])
        identity = signature(spec)
        key = engine.ids.get(identity)
        if linked:
            require(key == source, "Ambiguous problem ID")
        if key and spec["level"]:
            old = engine.nodes[key]
            require(old["status"] != "dead_end" and not (
                    "answer" in old and fingerprint(old["answer"]) in parent.get("failed_methods", [])),
                    "Give a new revision explaining what changed, or request an ordinary prerequisite")
        # A cross-edge is legal unless the proposed dependency already reaches its requester.
        stack, seen = [key] if key else [], set()
        while stack:
            k = stack.pop()
            require(k != parent["id"], "Circular dependency. Resolve directly or choose another approach.")
            if k not in seen:
                seen.add(k)
                stack.extend(engine.nodes[k]["dependencies"])
        request = dict(request, why=why)
        if obstacle:
            request["obstacle"] = text(obstacle, "obstacle")
        prior = parent["dependencies"].get(key)
        if identity in prepared:
            _, prior, previous_link = prepared[identity]
            require(not linked and not previous_link, "Request each linked dependency once")
        if prior:
            reasons = list(dict.fromkeys([prior["why"], *prior.get("reasons", []), why]))
            request["why"] = reasons[0]
            if len(reasons) > 1:
                request["reasons"] = reasons[1:]
            if "obstacle" in prior:
                obstacles = [prior["obstacle"], *prior.get("obstacles", [])]
                if obstacle and obstacle not in obstacles:
                    obstacles.append(obstacle)
                request["obstacle"] = obstacles[0]
                if len(obstacles) > 1:
                    request["obstacles"] = obstacles[1:]
            if not prior.get("optional"):
                request.pop("optional", None)
        prepared[identity] = spec, request, linked
    return prepared


def commit(engine, parent, prepared):
    attached = []
    for identity, (spec, request, linked) in prepared.items():
        key = engine.ids.get(identity)
        child = engine.nodes[key] if key else engine.add(spec, parent)
        if not key and (parent.get("blind") or parent.get("isolated") or
                        (engine.validation_first and (parent["level"] or "contract" not in parent))):
            child["isolated"] = True
        if parent["id"] not in child["parents"]:
            child["parents"].append(parent["id"])
        parent["dependencies"][child["id"]] = request
        if linked:
            engine.emit(parent, "link", f"Linked existing problem {key}", source=key, source_status=child["status"])
        engine.monitor.message(parent["id"], "handoff", parent["id"], child["id"], {"why": request["why"]})
        attached.append(child["id"])
        engine.publish(child)
    # Canonical JSON sorts object keys (P10 before P9). The request order is data.
    parent["dependency_order"] = list(parent["dependencies"])
    engine.remember(parent, "need", "Requested work on unresolved dependencies")
    return attached


def attach(engine, parent, requests, *, obstacle=None):
    return commit(engine, parent, plan(engine, parent, requests, obstacle=obstacle))


def reopen(engine, selected):
    """Retry explicit dead ends. Keep old proof files and retire affected conclusions."""
    nodes = engine.nodes
    require(all(k in nodes and k != "R" and nodes[k]["status"] == "dead_end" for k in selected),
            "Reopen only blocked dependencies from the previous round")
    affected, stack = set(), list(selected)
    while stack:
        key = stack.pop()
        if key not in affected:
            affected.add(key)
            stack.extend(nodes[key]["parents"])
    for key in sorted(affected):
        n = nodes[key]
        if n["status"] == "solved":
            n["attempts"][-1]["superseded"] = engine.number
            n.pop("answer")
        if n.get("method_source") in affected:
            for field in ("origin", "contract", "method_source"):
                n.pop(field, None)
        n.update(status="investigating", needs_revision=True)
        for field in ("extra", "premises", "obstacle", "reuse"):
            n.pop(field, None)
        for item in n["hypotheses"]:
            if "outcome" in item and ("subject" not in item or item["subject"] in affected):
                previous = {k: item.pop(k) for k in ("outcome", "binding", "reason") if k in item}
                item.setdefault("superseded", []).append(previous)
        engine.remember(n, "reopen", "Reassessment required after reopening " + ", ".join(selected))
        engine.publish(n)
