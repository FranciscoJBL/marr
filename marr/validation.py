"""Trusted validation methods. The compiler embeds this module only for extended certificates.

Adapters consume data, never commands. Returning False is a definite rejection. Raise
Invalid on malformed inputs or an inconclusive check, including during calibration.
"""

if __package__:
    from .kernel import (bounded, calibration, check_level, check_size, contract, require, shape, verdict)


class Predicate:
    description = "python: a restricted boolean predicate on data and answer"

    @staticmethod
    def validate(spec):
        contract(spec, 0)

    @staticmethod
    def check(machine, spec, data, answer):
        return machine.expression(spec, data, answer)


class ShortestPath:
    """Primal route and dual lower bound, or a closed set separating the endpoints."""

    description = ("shortest_path: data has vertices (count), edges [[u,v,nonnegative cost],...], "
                   "starts and ends (zero-based vertex lists). Answer has distance, path (vertices), "
                   "potential (one integer per vertex). Potential is at most zero on starts, at least "
                   "distance on ends and increases by at most each edge cost. Optional contract field "
                   "allow_unreachable:true also permits {unreachable:[vertices]} containing all starts, "
                   "no end and closed under outgoing edges.")

    @staticmethod
    def validate(spec):
        require(set(spec) <= {"kind", "format", "allow_unreachable"}
                and type(spec.get("allow_unreachable", False)) is bool, "Invalid shortest_path options")

    @staticmethod
    def check(machine, spec, data, answer):
        require(type(data) is dict, "Expected graph data")
        n = data.get("vertices")
        require(type(n) is int and 0 < n <= 100000, "Invalid vertex count")

        def vertices(row):
            return type(row) is list and bool(row) and all(type(v) is int and 0 <= v < n for v in row)

        starts, ends, edges = (data.get(k) for k in ("starts", "ends", "edges"))
        require(vertices(starts) and vertices(ends) and type(edges) is list, "Malformed graph")
        weights = {}
        for edge in edges:
            machine.tick()
            require(type(edge) is list and len(edge) == 3 and vertices(edge[:2])
                    and type(edge[2]) is int and edge[2] >= 0, "Invalid directed edge")
            u, v, w = edge
            weights[u, v] = min(w, weights.get((u, v), w))
        shape(type(answer) is dict, "Expected a graph witness")
        if spec.get("allow_unreachable") and set(answer) == {"unreachable"}:
            cut = answer["unreachable"]
            shape(vertices(cut), "Expected a nonempty vertex set", ("answer", "unreachable"))
            machine.tick(len(cut))
            inside = set(cut)
            shape(len(inside) == len(cut), "Repeated vertex", ("answer", "unreachable"))
            return (inside.issuperset(starts) and inside.isdisjoint(ends)
                    and all(u not in inside or v in inside for u, v in weights))
        shape(set(answer) == {"distance", "path", "potential"}, "Expected distance, path and potential")
        length, path, potential = (answer[k] for k in ("distance", "path", "potential"))
        shape(type(length) is int and length >= 0, "Expected a nonnegative integer", ("answer", "distance"))
        shape(vertices(path), "Expected a nonempty path of vertices", ("answer", "path"))
        shape(type(potential) is list and len(potential) == n and all(type(x) is int for x in potential),
              "Expected one integer per vertex", ("answer", "potential"))
        if path[0] not in starts or path[-1] not in ends:
            return False
        cost = 0
        for pair in zip(path, path[1:]):
            machine.tick()
            if pair not in weights:
                return False
            cost += weights[pair]
        return (cost == length and all(potential[v] <= 0 for v in starts)
                and all(potential[v] >= length for v in ends)
                and all(potential[v] - potential[u] <= w for (u, v), w in weights.items()))


# Only reviewed implementations shipped with the package are selectable by an archive.
METHODS = {"python": Predicate, "shortest_path": ShortestPath}


def validate_method(spec, level):
    """Validate the complete method and report whether it needs the extended runtime."""
    check_level(level)
    require(type(spec) is dict and type(spec.get("format")) is str and spec["format"].strip(),
            "Missing contract format")
    check_size(spec, "Contract", 160000)
    if not level:
        kind = spec.get("kind")
        require(type(kind) is str and kind in METHODS, "Unknown validation method. Available " + ", ".join(METHODS))
        METHODS[kind].validate(spec)
        return kind != "python"
    return calibration(spec, level, validate_method)


def method(spec, level):
    validate_method(spec, level)
    return spec


def validate_payload(payload):
    level = payload["level"]
    extended = validate_method(payload["contract"], level)
    if level:
        extended |= validate_method(payload["answer"], level - 1)
    return extended


def evaluate(machine, level, spec, data, answer):
    if not level:
        machine.failure = ""
        result = METHODS[spec["kind"]].check(machine, spec, bounded(data), bounded(answer))
        require(type(result) is bool, "Validation did not return a verdict")
        return result
    return machine.cases(level, spec, answer, lambda *args: evaluate(machine, *args))


def verify_extended(payload):
    def run(machine):
        validate_payload(payload)
        return evaluate(machine, payload["level"], payload["contract"], payload["data"], payload["answer"])
    return verdict(payload, run)
