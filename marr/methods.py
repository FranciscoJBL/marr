"""Data-only methods embedded alongside validation.py when a certificate uses them."""

from math import comb, gcd


if __package__:
    from .kernel import integer, require, shape
    from .validation import METHODS


class Closed:
    @staticmethod
    def validate(spec):
        require(set(spec) == {"kind", "format"}, "Expected only kind and format")


class NaturalFold(Closed):
    description = ("natural_fold: data has op (sum or product) and terms, 1–64 natural numbers "
                   "up to 1000000. Answer is the exact integer. Supports a separate Lean export.")

    @staticmethod
    def check(machine, spec, data, answer):
        require(type(data) is dict and data.get("op") in ("sum", "product"), "Invalid natural operation")
        terms = data.get("terms")
        require(type(terms) is list and 1 <= len(terms) <= 64
                and all(type(t) is int and 0 <= t <= 10**6 for t in terms), "Invalid natural terms")
        result = terms[0]
        for value in terms[1:]:
            machine.tick()
            result = result + value if data["op"] == "sum" else result * value
        shape(type(answer) is int and answer >= 0, "Expected a natural number")
        return answer == result


class IntegerExpression(Closed):
    description = ("integer_expression: data.expression is a signed integer or {op:sum/product,terms:[expressions]}. "
                   "Empty sums and products give 0 and 1. Answer is the exact integer.")

    @staticmethod
    def check(machine, spec, data, answer):
        require(type(data) is dict and "expression" in data, "Missing integer expression")
        shape(type(answer) is int, "Expected an integer")

        def compute(expr):
            machine.tick()
            if type(expr) is int:
                return expr
            require(type(expr) is dict and set(expr) == {"op", "terms"} and expr["op"] in ("sum", "product")
                    and type(expr["terms"]) is list, "Invalid integer expression")
            total = 0 if expr["op"] == "sum" else 1
            for child in expr["terms"]:
                value = compute(child)
                total = integer(total + value if expr["op"] == "sum" else total * value)
            return total

        return compute(data["expression"]) == answer


class SignTest(Closed):
    description = ("paired_sign: data.differences has 1–1024 paired integer differences. Ignore ties. "
                   "Answer is {positive,negative,p}, p the reduced [numerator,denominator] "
                   "for twice the smaller fair-binomial tail, capped at one.")

    @staticmethod
    def check(machine, spec, data, answer):
        differences = data.get("differences") if type(data) is dict else None
        require(type(differences) is list and 1 <= len(differences) <= 1024
                and all(type(x) is int for x in differences), "Invalid paired differences")
        shape(type(answer) is dict and set(answer) == {"positive", "negative", "p"},
              "Expected positive, negative and p")
        for field in ("positive", "negative"):
            shape(type(answer[field]) is int and answer[field] >= 0, "Invalid count", ("answer", field))
        prob = answer["p"]
        shape(type(prob) is list and len(prob) == 2 and all(type(x) is int for x in prob)
              and 0 <= prob[0] <= prob[1] and prob[1] > 0 and gcd(*prob) == 1,
              "Expected a reduced probability", ("answer", "p"))
        pos = sum(x > 0 for x in differences)
        neg = sum(x < 0 for x in differences)
        n = pos + neg
        require(n, "No nonzero pairs")
        denominator = 2**n
        tail = 0
        for k in range(min(pos, neg)+1):
            machine.tick()
            tail += comb(n, k)
        numerator = min(denominator, 2*tail)
        common = gcd(numerator, denominator)
        return answer == dict(positive=pos, negative=neg, p=[numerator//common, denominator//common])


class LinearTrace:
    description = ("linear_trace: data has square integer matrix, initial vector and steps. "
                   "Answer is the full trajectory. Set contract.output to final to return just the last vector.")

    @staticmethod
    def validate(spec):
        require(set(spec) <= {"kind", "format", "output"} and spec.get("output", "trace") in ("trace", "final"),
                "Expected trace or final output")

    @staticmethod
    def check(machine, spec, data, answer):
        require(type(data) is dict, "Invalid simulation")
        matrix, state, steps = (data.get(key) for key in ("matrix", "initial", "steps"))
        require(type(state) is list and state and type(matrix) is list
                and len(matrix) == len(state) and type(steps) is int and steps >= 0,
                "Invalid simulation dimensions")

        def vector(row):
            return type(row) is list and len(row) == len(state) and all(type(x) is int for x in row)

        require(vector(state) and all(vector(row) for row in matrix), "Invalid vector")
        final = spec.get("output") == "final"
        if final:
            shape(vector(answer), "Expected a final integer vector")
        else:
            shape(type(answer) is list and len(answer) == steps+1, "Expected all states")
            for i, row in enumerate(answer):
                shape(vector(row), "Invalid state vector", ("answer", i))
            if answer[0] != state:
                return False
        # Charge every scalar product, including transitions omitted from a compact witness.
        machine.tick(steps * len(state) ** 2)
        for i in range(steps):
            state = [integer(sum(x*y for x, y in zip(row, state))) for row in matrix]
            if not final and answer[i+1] != state:
                return False
        return not final or state == answer


class EvidenceTable(Closed):
    description = ("evidence_table: data.sources rows have id, group and stance (support, oppose, unclear). "
                   "Answer maps every group to the sorted unique stances. This checks the supplied coding only.")

    @staticmethod
    def check(machine, spec, data, answer):
        sources = data.get("sources") if type(data) is dict else None
        require(type(sources) is list and 1 <= len(sources) <= 4096, "Missing source records")
        groups, seen = {}, set()
        for row in sources:
            machine.tick()
            require(type(row) is dict and all(type(row.get(k)) is str and row[k].strip()
                    for k in ("id", "group")) and row.get("stance") in ("support", "oppose", "unclear"),
                    "Invalid source coding")
            require(row["id"] not in seen, "Duplicate source ID")
            seen.add(row["id"])
            groups.setdefault(row["group"], set()).add(row["stance"])
        shape(type(answer) is dict and answer.keys() == groups.keys(), "Expected all coded groups")
        for group, stances in answer.items():
            shape(type(stances) is list and stances and all(s in ("support", "oppose", "unclear") for s in stances)
                  and stances == sorted(set(stances)), "Expected sorted unique stances", ("answer", group))
        return answer == {group: sorted(stances) for group, stances in groups.items()}


ADDITIONAL = {"natural_fold": NaturalFold, "integer_expression": IntegerExpression, "paired_sign": SignTest, "linear_trace": LinearTrace,
              "evidence_table": EvidenceTable}
METHODS.update(ADDITIONAL)


def needed(spec, level):
    if level == 0:
        return spec["kind"] in ADDITIONAL
    return level >= 2 and any(needed(case["answer"], level-2) for case in spec["cases"])
