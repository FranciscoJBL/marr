"""Commit an observation before asking for a witness. No model output is executed."""

import ast

from .coordination import fingerprint
from .decisions import check_spec, text
from .kernel import Invalid, Machine, bounded, encode, parse, require
from .schema import check_shape


FIELDS = {"hypothesis", "falsifier", "scope"}


def criteria(reply, call):
    require(call.startswith("validator-"), "Expected a validator decision")
    return {**{k: text(reply.get(k), k) for k in sorted(FIELDS)}, "by": call}


def methodology(notes):
    require(type(notes) is dict and set(notes) <= {"units", "assumptions", "limitations"},
            "Method notes may specify units, assumptions or limitations only")
    return {k: text(v, k) for k, v in notes.items()}


def decide(engine, node, reply, call):
    """Consume design decisions locally. Pass shared read, retrieval and obstacle actions on."""
    if "need" in reply:
        require(set(reply) <= {"need", "obstacle"}, "Request prerequisites with an optional obstacle")
        obstacle = reply.get("obstacle")
        if type(obstacle) is dict:
            require(set(obstacle) == {"category", "reason"}, "Describe the obstacle with category and reason")
            obstacle = text(obstacle["category"], "category") + " – " + text(obstacle["reason"], "reason")
        elif "obstacle" in reply:
            obstacle = text(obstacle, "obstacle")
        keys = engine.attach(node, reply["need"], obstacle=obstacle)
        node["design_dependencies"] = list(dict.fromkeys(node.get("design_dependencies", []) + keys))
        if (any(engine.nodes[k]["level"] > node["level"] for k in keys)
                and not node.get("author", "").startswith("validator-")):
            node.pop("needs_revision", None)
    elif "search" in reply:
        require(engine.web.provider != "off", "Public retrieval is disabled")
        return retrieval(engine, node, reply, call)
    elif set(reply) == {"known_solution"}:
        require("retrieval_design" in node, "Define a retrieval criterion before reviewing sources")
        return reply
    elif "read" in reply or set(reply) == {"dead_end"}:
        return reply
    else:
        commit(engine, node, reply, call)
        node.pop("gap", None)


def retrieval(engine, node, reply, call):
    """Precommit what public evidence could settle this problem before fetching it."""
    if "exploratory" in reply:
        require("retrieval_design" in node and reply["exploratory"] is True
                and set(reply) - {"exploratory", "search"} in (FIELDS, set()),
                "Use a separate exploratory criterion after the original search")
        if "exploratory_design" not in node:
            node["exploratory_design"] = criteria(reply, call)
            engine.remember(node, "exploration", node["exploratory_design"]["hypothesis"])
        elif "scope" in reply:
            require(all(text(reply[k], k) == node["exploratory_design"][k] for k in FIELDS),
                    "Keep the exploratory criterion")
        return {"search": reply["search"], "exploratory": True}
    if "retrieval_design" not in node:
        require(set(reply) == FIELDS | {"search"}, "Give hypothesis, falsifier and scope with the first search")
        node["retrieval_design"] = criteria(reply, call)
        engine.remember(node, "design", node["retrieval_design"]["hypothesis"])
    require(set(reply) in ({"search"}, FIELDS | {"search"}), "Search separately")
    if "scope" in reply:
        require(all(text(reply[k], k) == node["retrieval_design"][k] for k in FIELDS),
                "Keep the original retrieval criterion")
    return {"search": reply["search"]}


def brief(node):
    record = node["designs"][-1]
    return {k: record[k] for k in sorted(FIELDS | {"method_notes"}) if k in record}


def discrepancy(node, other):
    """Report only field names from the declared schema, never either value."""
    def changes(spec, left, right, name):
        if encode(left) == encode(right):
            return []
        if type(spec) is dict and type(left) is dict and type(right) is dict:
            return [path for k in spec if k in left and k in right
                    for path in changes(spec[k], left[k], right[k], f"{name}.{k}")]
        return [name]

    schema = node["goal"].get("answer_schema", node["contract"].get("answer_schema"))
    fields = changes(schema, node["candidate"]["answer"], other, "answer")
    return "A false positive changed " + ", ".join(fields) + "."


def measurement(expression, shape=None):
    """A data-only computation can decide the question without a search call."""
    expr = text(expression, "measure")
    spec = dict(kind="python", format="Exact measurement from the supplied data",
                predicate=f"answer == ({expr})")
    tree = parse(spec["predicate"])
    require(isinstance(tree, ast.Compare) and len(tree.ops) == 1 and isinstance(tree.ops[0], ast.Eq)
            and isinstance(tree.left, ast.Name) and tree.left.id == "answer", "Expected one measurement")
    rhs = tree.comparators[0]
    names = {n.id for n in ast.walk(rhs) if isinstance(n, ast.Name)}
    require("data" in names and "answer" not in names, "Measure data without a proposed answer")
    if shape == "bool":
        spec.update(kind="claim", predicate=f"answer['value'] == (1 if ({expr}) else 0)")
    return spec, rhs


def commit(engine, node, reply, call):
    if "measure" in reply:
        # Fill only omitted criteria, before computation. Explicit judgments take precedence.
        reply = dict({"hypothesis": node["goal"]["success"],
                      "falsifier": "The answer differs from the declared data measurement.",
                      "scope": "Supplied data for " + node["goal"]["problem"]}, **reply)
    require(set(reply) - {"refs", "method_notes"} in (FIELDS | {"contract"}, FIELDS | {"measure"}),
            "Before solving, give hypothesis, falsifier, scope and contract or measure. Omit answer and evidence.")
    design = criteria(reply, call)
    if "method_notes" in reply:
        design["method_notes"] = methodology(reply["method_notes"])
    if "refs" in reply:
        # Design references are labels such as record IDs, never certified evidence.
        require(type(reply["refs"]) is list, "Expected a list of record IDs")
        design["refs"] = [text(item, "refs") for item in reply["refs"]]
    if "measure" in reply:
        require(not node["level"], "Use calibration to assess a method")
        design["measure"] = reply["measure"]
        rule, expr = measurement(reply["measure"], node["goal"].get("answer_schema"))
    else:
        rule = reply["contract"]
    engine.set_method(node, rule, "validator")
    design.update(after=len(node["attempts"]), contract=rule)
    node.setdefault("designs", []).append(design)
    engine.remember(node, "design", design["hypothesis"])
    if node.pop("retry_witness", False):
        node.pop("needs_revision", None)
    if "measure" in design:
        try:
            value = Machine().visit(expr, {"data": node["goal"]["data"]})
            if "answer_schema" in node["goal"]:
                check_shape(node["goal"]["answer_schema"], value)
            if type(value) is bool:
                require(node["goal"].get("answer_schema") == "bool", "Use 1 if condition else 0 for numeric verdicts")
            else:
                bounded(value)
        except (ArithmeticError, KeyError, IndexError, TypeError, ValueError, RecursionError) as exc:
            node.pop("contract")
            node.pop("origin")
            raise Invalid(f"Measurement inconclusive. Revise it or request a prerequisite. {exc}") from exc
        node.pop("reuse", None)
        node["author"] = call
        engine.candidate(node, dict(answer=value, evidence={"measurement": design["measure"]}))
        node.pop("needs_revision", None)


def inspect(node):
    """An attempt can only use the design in force at that attempt."""
    if "retrieval_design" in node:
        prior = node["retrieval_design"]
        require(criteria(prior, prior["by"]) == prior, "Invalid retrieval design")
        if "design" in node.get("literature", {}):
            require(node["literature"]["design"] == fingerprint(prior), "Changed retrieval criterion")
    if "exploratory_design" in node or "exploratory_searches" in node:
        other = node.get("exploratory_design", {})
        require("retrieval_design" in node and criteria(other, other.get("by", "")) == other,
                "Invalid exploratory criterion")
        indices = node.get("exploratory_searches", [])
        require(type(indices) is list and all(type(i) is int and 0 <= i < len(node.get("searches", []))
                                              for i in indices) and indices == sorted(set(indices))
                and not set(indices).intersection(node.get("design_searches", [])), "Invalid exploratory search")
    designs = node.get("designs", [])
    last = 0
    for design in designs:
        for field in ("hypothesis", "falsifier", "scope"):
            text(design[field], field)
        require(design["by"].startswith("validator-") and
                last <= design["after"] <= len(node["attempts"]), "Invalid design order")
        last = design["after"]
        if "method_notes" in design:
            methodology(design["method_notes"])
        check_spec(design["contract"], node["level"])
        if "measure" in design:
            rule, _ = measurement(design["measure"], node["goal"].get("answer_schema"))
            require(rule == design["contract"], "Changed measurement")
    if node.get("origin") == "validator":
        require(designs and node["contract"] == designs[-1]["contract"], "Changed active design")
    for i, attempt in enumerate(node["attempts"]):
        if "design" not in attempt:
            require(not (node.get("origin") == "validator" and i >= designs[-1]["after"]),
                    "Missing validation design")
            continue
        current = next((d for d in reversed(designs) if d["after"] <= i), None)
        require(current and attempt["design"] == fingerprint(current)
                and encode(attempt["contract"]) == encode(current["contract"]), "Detached validation design")
        if attempt["by"].startswith("validator-"):
            require("measure" in current and current["by"] == attempt["by"], "Designer supplied a solution")
