"""Evaluate predictions against reviewed answers, both live and on replay."""

import ast

from . import validation
from .decisions import check_spec, checked_method, scalar, text
from .kernel import CMP, Machine, require


PREDICTION = "Prediction v3"


def prediction(predicate, *, legacy=False):
    return _prediction(predicate, "Prediction" if legacy else PREDICTION)


def _prediction(predicate, version):
    # Preserve the exact predicate. Only new records pin the validated execution
    # method, including the existing ordered evaluator for wide conjunctions.
    check = dict(kind="python", format=version, predicate=predicate)
    if version == PREDICTION:
        return checked_method(check, 0)
    require(version in ("Prediction", "Prediction v2"), "Unknown prediction version")
    return check_spec(check, 0)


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
    machine = Machine() if check["format"] == "Prediction" else Prediction()
    try:
        passed = validation.evaluate(machine, 0, check, node["goal"]["data"], scalar(node["answer"]))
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


def direct_observation(item, node):
    if "check" not in item or node["status"] != "solved":
        return {}
    result = evaluate(item["check"], node)
    if item["check"]["format"] != PREDICTION:
        # Historical direct predictions stored the verdict alone.
        del result["reason"]
    return result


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
        if "check" in item or "subject" in item:
            check = item.get("check")
            require(type(check) is dict and check == _prediction(check.get("predicate"), check.get("format")),
                    "Changed test or check")
        if "subject" in item:
            key = item["subject"]
            require(key in parent["dependencies"], "Detached hypothesis")
            child = nodes[key]
            require(not child["level"] and item["test"] == child["goal"]["problem"], "Changed test or check")
            expected = observation(item, child)
        else:
            expected = direct_observation(item, parent)
        stored = {k: item[k] for k in ("outcome", "reason", "binding") if k in item}
        require(stored == expected, "Changed hypothesis observation")
