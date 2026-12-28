"""A prediction about a subproblem is decided before the parent's next turn."""

from .decisions import check_spec, scalar, text
from .kernel import require, verify


def prediction(predicate):
    return check_spec(dict(kind="python", format="Prediction", predicate=predicate), 0)


def evaluate(check, node):
    result = verify(dict(level=0, contract=check, data=node["goal"]["data"], answer=scalar(node["answer"])))
    outcome = ("test_passed" if result["accepted"] else "test_failed"
               if result["reason"].startswith("Failed clause:") else "inconclusive")
    return dict(outcome=outcome, reason=result["reason"])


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
        require(not child["level"] and item["test"] == child["goal"]["problem"] and
                item["check"] == prediction(item["check"]["predicate"]), "Changed test or check")
        stored = {k: item[k] for k in ("outcome", "reason", "binding") if k in item}
        require(stored == observation(item, child), "Changed hypothesis observation")
