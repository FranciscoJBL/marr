"""Own problem creation, identity and cycle-free attachment of dependency batches."""

from .coordination import target_id
from .decisions import check_proposal, check_spec, dependency, signature, text
from .kernel import require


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


def attach(engine, parent, requests, *, obstacle=None):
    require(type(requests) is list and requests, "Expected a nonempty need list")
    prepared = {}
    for request in requests:
        linked = type(request) is dict and "id" in request
        if linked:
            source = request["id"]
            request = engine.peers.expand(parent, request, engine.nodes)
        spec, why = dependency(parent, request)
        if engine.validation_first:
            if not linked:
                require("contract" not in spec["goal"], "Let the child validator design its own method")
            if spec["level"] > parent["level"]:
                require("contract" not in parent, "Report invalid_method to reopen validation")
                require(not parent.get("method_failed"), "A rejected method needs a different prerequisite")
        elif engine.agentic and not linked and "contract" in spec["goal"]:
            check_proposal(spec["goal"]["contract"])
        if obstacle:
            why = text(f"{why}\nBlocked approach: {obstacle}", "why")
            request = dict(request, why=why)
        identity = signature(spec)
        if identity in prepared:
            require(not linked and not prepared[identity][-1], "Request each linked dependency once")
        key = engine.ids.get(identity)
        if linked:
            require(key == source, "Ambiguous problem ID")
        # A cross-edge is legal unless the proposed dependency already reaches its requester.
        stack, seen = [key] if key else [], set()
        while stack:
            k = stack.pop()
            require(k != parent["id"], "Circular dependency. Resolve directly or choose another approach.")
            if k not in seen:
                seen.add(k)
                stack.extend(engine.nodes[k]["dependencies"])
        prepared[identity] = (spec, request, why, linked)
    attached = []
    for identity, (spec, request, why, linked) in prepared.items():
        key = engine.ids.get(identity)
        child = engine.nodes[key] if key else engine.add(spec, parent)
        if parent["id"] not in child["parents"]:
            child["parents"].append(parent["id"])
        parent["dependencies"][child["id"]] = request
        if linked:
            engine.emit(parent, "link", f"Linked existing problem {key}", source=key, source_status=child["status"])
        engine.monitor.message(parent["id"], "handoff", parent["id"], child["id"], {"why": why})
        attached.append(child["id"])
        engine.publish(child)
    # Canonical JSON sorts object keys (P10 before P9). The request order is data.
    parent["dependency_order"] = list(parent["dependencies"])
    engine.remember(parent, "need", "Requested work on unresolved dependencies")
    return attached
