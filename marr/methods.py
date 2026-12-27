"""Data-only methods embedded alongside validation.py when a certificate uses them."""

from math import comb, gcd


if __package__:
    from .kernel import require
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
        return type(answer) is int and answer == result


class SignTest(Closed):
    description = ("paired_sign: data.differences has 1–1024 paired integer differences. Ignore ties. "
                   "Answer is {positive,negative,p}, p the reduced [numerator,denominator] "
                   "for twice the smaller fair-binomial tail, capped at one.")

    @staticmethod
    def check(machine, spec, data, answer):
        differences = data.get("differences") if type(data) is dict else None
        require(type(differences) is list and 1 <= len(differences) <= 1024
                and all(type(x) is int for x in differences), "Invalid paired differences")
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


class LinearTrace(Closed):
    description = ("linear_trace: data has square integer matrix, initial vector and steps. "
                   "Answer is the full trace from time 0 through steps using matrix times column vector.")

    @staticmethod
    def check(machine, spec, data, answer):
        require(type(data) is dict, "Invalid simulation")
        matrix, state, steps = (data.get(key) for key in ("matrix", "initial", "steps"))
        require(type(state) is list and 1 <= len(state) <= 32 and type(matrix) is list
                and len(matrix) == len(state) and type(steps) is int and 1 <= steps <= 256,
                "Invalid simulation dimensions")
        for row in [state, *matrix]:
            require(type(row) is list and len(row) == len(state)
                    and all(type(x) is int and abs(x) <= 10**6 for x in row), "Invalid vector")
        if type(answer) is not list or len(answer) != steps+1 or answer[0] != state:
            return False
        for proposed in answer[1:]:
            next_state = []
            for row in matrix:
                machine.tick()
                value = sum(x*y for x, y in zip(row, state))
                require(value.bit_length() <= 4096, "Simulation out of range")
                next_state.append(value)
            if proposed != next_state:
                return False
            state = next_state
        return True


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
        return answer == {group: sorted(stances) for group, stances in groups.items()}


ADDITIONAL = {"natural_fold": NaturalFold, "paired_sign": SignTest, "linear_trace": LinearTrace,
              "evidence_table": EvidenceTable}
METHODS.update(ADDITIONAL)


def needed(spec, level):
    if level == 0:
        return spec["kind"] in ADDITIONAL
    return level >= 2 and any(needed(case["answer"], level-2) for case in spec["cases"])
