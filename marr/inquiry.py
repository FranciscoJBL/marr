"""A prediction about a subproblem is decided before the parent's next turn."""

import ast

from .decisions import check_spec, scalar, text
from .kernel import CMP, Machine, require


PREDICTION = "Prediction v2"


def prediction(predicate, *, legacy=False):
    # Commit the comparison rules before seeing the result. Old checks replay as written.
    label = "Prediction" if legacy else PREDICTION
    return check_spec(dict(kind="python", format=label, predicate=predicate), 0)


class Prediction(Machine):
    """Only comparisons in a prediction may use these two scalar representations."""

    def __init__(self):
        super().__init__()
        self.notes = set()

    def operand(self, expr, value, other):
        if (isinstance(expr, ast.Name) and expr.id == "answer" and type(value) is dict
                and type(other) in (int, str) and type(value.get("value")) is type(other)):
            self.notes.add("compared answer['value']")
            return value["value"]
        return value

    def visit(self, n, e):
        if not isinstance(n, ast.Compare):
            return super().visit(n, e)
        self.tick()
        expr, left = n.left, self.visit(n.left, e)
        for op, right in zip(n.ops, n.comparators):
            value = self.visit(right, e)
            a, b = self.operand(expr, left, value), self.operand(right, value, left)
            if type(a) is not type(b):
                require(isinstance(op, (ast.Eq, ast.NotEq)) and {type(a), type(b)} == {bool, int}
                        and a in (0, 1) and b in (0, 1), "Cannot compare different types")
                self.notes.add("compared boolean as 1/0")
            if not CMP[type(op)](a, b):
                return False
            # A chained comparison uses the original operand again.
            expr, left = right, value
        return True


def evaluate(check, node):
    machine = Prediction() if check["format"] == PREDICTION else Machine()
    try:
        passed = machine.check(0, check, node["goal"]["data"], scalar(node["answer"]))
        outcome = "test_passed" if passed else "test_failed"
        reason = "Valid certificate" if passed else machine.failure
    except (ValueError, TypeError, KeyError, IndexError, ArithmeticError, SyntaxError, RecursionError) as exc:
        outcome, reason = "inconclusive", f"{type(exc).__name__}: {str(exc)[:320]}"
    if isinstance(machine, Prediction) and machine.notes:
        if outcome == "test_passed":
            reason = "Prediction matched"
        reason = " · ".join([reason, *sorted(machine.notes)])
    return dict(outcome=outcome, reason=reason)


def propose(engine, parent, reply):
    """Only attach after the entire proposal passes the usual graph and predicate checks."""
    require(set(reply) == {"hypothesis", "test", "check"},
            "Send a hypothesis, a test problem and its prediction check as one separate decision")
    claim = text(reply["hypothesis"], "hypothesis")
    check = prediction(reply["check"])
    request = reply["test"]
    require("problem" in request and "success" in request and "id" not in request and "purpose" not in request,
            "Give the test its own problem and success criterion")
    # Do not prime the investigator with the parent's preferred outcome.
    edge = {"why": "Measure this prerequisite independently. Either result informs the parent.", **request}
    key, = engine.attach(parent, [edge])
    child = engine.nodes[key]
    timing = "exploratory" if "candidate" in child or child["attempts"] or "reuse" in child else "prior"
    parent["hypotheses"].append(dict(hypothesis=claim, test=request["problem"], subject=key,
                                     check=check, timing=timing))
    parent["needs_revision"] = True
    engine.remember(parent, "hypothesis", f"Test on {key} · {claim}")


def observation(item, child):
    if child["status"] == "solved":
        return dict(evaluate(item["check"], child), binding=child["attempts"][-1]["review"]["binding"])
    if child["status"] in ("dead_end", "known"):
        return dict(outcome="inconclusive", reason="No independently accepted witness")
    return {}


def observe(engine, parent):
    """The scheduler has released the parent. A failed prediction leaves the goal open."""
    for item in parent["hypotheses"]:
        if "subject" in item and "outcome" not in item:
            child = engine.nodes[item["subject"]]
            result = observation(item, child)
            if result:
                item.update(result)
                engine.remember(parent, "observation", f'{child["id"]} · {item["outcome"]} · {item["reason"]}')


def inspect(parent, nodes):
    for item in parent["hypotheses"]:
        if "subject" not in item:
            continue
        key = item["subject"]
        require(key in parent["dependencies"], "Detached hypothesis")
        child = nodes[key]
        check = item["check"]
        require(not child["level"] and item["test"] == child["goal"]["problem"] and
                check == prediction(check["predicate"], legacy=check["format"] == "Prediction"), "Changed test or check")
        stored = {k: item[k] for k in ("outcome", "reason", "binding") if k in item}
        require(stored == observation(item, child), "Changed hypothesis observation")
