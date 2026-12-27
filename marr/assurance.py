"""Checks shared by live agent decisions and offline archive inspection."""

from .decisions import proof, text
from .kernel import encode, require
from .proof import Compiler, Verifier


def control(node, attempt, decision, blobs, timeout):
    """A malformed value, exception or timeout is not a demonstrated rejection."""
    require("negative_control" in decision, "Accept only with a negative_control or reject the candidate")
    wrong = decision["negative_control"]
    candidate = attempt["candidate"]
    require(type(wrong) is type(candidate["answer"]) and encode(wrong) != encode(candidate["answer"]),
            "Supply a distinct negative_control with the same answer type")
    if type(wrong) is dict:
        require(wrong.keys() == candidate["answer"].keys(), "Keep all answer fields in the negative_control")
    payload = proof(dict(node, contract=attempt["contract"]), dict(candidate, answer=wrong), blobs)
    passed, reason = Verifier().check(payload, Compiler().build(payload), timeout)
    require(not passed, "The method accepts this negative_control. Reject with counterexample if incorrect")
    require(reason.startswith("Failed clause:"), "An error is not a rejected negative_control")
    return wrong


def challenge(engine, node, reply):
    """An obstacle can return a concrete route to the investigator or explain an unresolved stop."""
    require(type(reply.get("accept")) is bool, "Expected boolean accept for the obstacle")
    reason = text(reply.get("reason"), "reason")
    field = "missing" if reply["accept"] else "next_step"
    detail = text(reply.get(field), field)
    entry = dict(obstacle=node.pop("obstacle"), by="verifier", accept=reply["accept"],
                 reason=reason, **{field: detail})
    node.setdefault("stop_reviews", []).append(entry)
    if reply["accept"]:
        node["status"] = "dead_end"
        engine.remember(node, "dead_end", reason + " Missing: " + detail)
    else:
        node.update(status="investigating", needs_revision=True, extra={"next_step": detail})
        engine.remember(node, "redirect", reason)


def check_stop(node):
    if node.get("next") == "assessing":
        require(node["id"] == "R", "Only the root may request a stop review")
        text(node.get("obstacle"), "obstacle")
    if node["status"] == "dead_end" and node["id"] == "R":
        reviews = node.get("stop_reviews", [])
        require(reviews and reviews[-1]["accept"] is True and reviews[-1]["by"] == "verifier",
                "Missing independent stop review")
        for field in ("obstacle", "missing", "reason"):
            text(reviews[-1].get(field), field)
