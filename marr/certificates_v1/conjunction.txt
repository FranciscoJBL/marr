"""Evaluate a wide conjunction in order with the existing interpreter and one step counter."""

import ast

if __package__:
    from .kernel import contract, require
    from .validation import METHODS


def parts(spec):
    require(set(spec) == {"kind", "format", "predicate"}, "Unexpected conjunction fields")
    source = spec["predicate"]
    require(type(source) is str and len(source) <= 8192, "Missing or oversized predicate")
    tree = ast.parse("(\n" + source + "\n)", mode="eval").body
    require(isinstance(tree, ast.BoolOp) and isinstance(tree.op, ast.And), "Expected a conjunction")
    for term in tree.values:
        yield dict(kind="python", format=spec["format"], predicate=ast.unparse(term))


class Conjunction:
    @staticmethod
    def validate(spec):
        # Check all syntax, including clauses short-circuited at evaluation time.
        for part in parts(spec):
            contract(part, 0)

    @staticmethod
    def check(machine, spec, data, answer):
        return all(machine.check(0, part, data, answer) for part in parts(spec))


METHODS["conjunction"] = Conjunction


def uses_conjunction(spec, level):
    if not level:
        return spec["kind"] == "conjunction"
    return level >= 2 and any(uses_conjunction(c["answer"], level-2) for c in spec["cases"])
