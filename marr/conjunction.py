"""Ordered evaluation of wide boolean predicates with the shared interpreter."""

import ast

if __package__:
    from .kernel import parse, require
    from .validation import METHODS


class Conjunction:
    @staticmethod
    def validate(spec):
        require(set(spec) == {"kind", "format", "predicate"}, "Unexpected boolean rule fields")
        tree = parse(spec["predicate"])
        operator_type = ast.And if spec["kind"] == "conjunction" else ast.Or
        require(isinstance(tree, ast.BoolOp) and isinstance(tree.op, operator_type),
                "Expected a " + spec["kind"])

    @staticmethod
    def check(machine, spec, data, answer):
        return machine.expression(spec, data, answer)


METHODS["conjunction"] = METHODS["disjunction"] = Conjunction


def uses_conjunction(spec, level):
    if not level:
        return spec["kind"] in ("conjunction", "disjunction")
    return level >= 2 and any(uses_conjunction(c["answer"], level-2) for c in spec["cases"])
