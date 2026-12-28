"""Checks shared by live agent decisions and offline archive inspection."""

from .decisions import parse_candidate, proof, text
from .kernel import Invalid, bounded, encode, require
from .proof import Compiler, Verifier
from .schema import check_shape


def declares_shape(node, attempt):
    return ("answer_schema" in node["goal"] or "answer_schema" in attempt["contract"]
            or attempt["contract"].get("kind") == "shortest_path" and attempt["contract"].get("allow_unreachable"))


def control(node, attempt, decision, blobs, timeout):
    """A malformed value, exception or timeout is not a demonstrated rejection."""
    require("negative_control" in decision, "Accept only with a negative_control or reject the candidate")
    wrong = decision["negative_control"]
    candidate = attempt["candidate"]
    require(type(wrong) is type(candidate["answer"]) and encode(wrong) != encode(candidate["answer"]),
            "Supply a distinct negative_control with the same answer type")
    if type(wrong) is dict and not declares_shape(node, attempt):
        require(wrong.keys() == candidate["answer"].keys(), "Keep all answer fields in the negative_control")
    payload = proof(dict(node, contract=attempt["contract"]), dict(candidate, answer=wrong), blobs)
    result = Verifier().inspect(payload, Compiler().build(payload), timeout)
    require(not result["accepted"], "The method accepts this negative_control. Reject with counterexample if incorrect")
    require(result["code"] == "rejected", "An error is not a rejected negative_control")
    return wrong


def calibration_scope(node, attempt, blobs=None):
    """Count presentable examples on the target. Never promote on changed reference labels."""
    wanted = node["target"]["goal"]
    target_data = encode(wanted["data"])
    examples = {True: set(), False: set()}
    evidence_by_value = {}
    claim = attempt["candidate"]["answer"]["kind"] == "claim"
    for case in attempt["contract"]["cases"]:
        if encode(case["data"]) != target_data:
            continue
        value = case["answer"]
        try:
            if claim:
                require(type(value) is dict and set(value) == {"value", "evidence", "refs"}, "Invalid claim")
                value, evidence, refs = value["value"], value["evidence"], value["refs"]
                # These are post-projection calibration witnesses. A raw bool could never arrive here.
                require(type(value) is not bool, "Use 1 or 0 for a claim verdict")
                if wanted.get("answer_schema") == "bool":
                    require(type(value) is int and value in (0, 1), "Invalid boolean projection")
                    value = bool(value)
                _, normalized = parse_candidate(dict(answer=value, evidence=evidence, refs=refs), blobs or {})
                require(encode(normalized) == encode(evidence), "Unpresentable evidence")
                bounded(case["answer"])
            if "answer_schema" in wanted:
                check_shape(wanted["answer_schema"], value)
        except Invalid:
            continue
        examples[case["expected"]].add(encode(value))
        if claim:
            signs = evidence_by_value.setdefault(encode([value, refs]), {True: set(), False: set()})
            signs[case["expected"]].add(encode(evidence))

    def diverse(signs):
        return len(signs[True]) >= 2 and signs[False] - signs[True]

    # Two valid proofs of one value count only if changing evidence alone also caused rejection.
    return "validator" if diverse(examples) or any(map(diverse, evidence_by_value.values())) else "witness"


def assess_controls(node, attempt, decision, blobs, timeout, required):
    """Compute all fields before committing a review. A failed alternative limits reuse."""
    if node["level"]:
        require(not {"positive_control", "negative_control", "positive_reason", "no_alternative"} & decision.keys(),
                "Method reviews use the calibration cases")
        return {"validation_scope": calibration_scope(node, attempt, blobs)}
    result = {"validation_scope": "witness"}
    supplied = "positive_control" in decision
    require(supplied == ("positive_reason" in decision), "Pair positive_control with positive_reason")
    if required or supplied or "negative_control" in decision:
        result["negative_control"] = control(node, attempt, decision, blobs, timeout)
    if "no_alternative" in decision:
        require(not supplied, "Choose a positive_control or explain no_alternative")
        result["no_alternative"] = text(decision["no_alternative"], "no_alternative")
    elif required and "design" not in attempt and type(attempt["candidate"]["answer"]) in (dict, list):
        require(supplied, "Provide a positive_control or explain no_alternative")
    if supplied:
        alt = decision["positive_control"]
        candidate = attempt["candidate"]
        original = candidate["answer"]
        require(type(alt) is type(original) and encode(alt) not in
                (encode(original), encode(result["negative_control"])), "Provide a distinct positive_control")
        if type(alt) is dict and not declares_shape(node, attempt):
            require(alt.keys() == original.keys(), "Keep all answer fields in the positive_control")
        reason = text(decision["positive_reason"], "positive_reason")
        payload = proof(dict(node, contract=attempt["contract"]), dict(candidate, answer=alt), blobs)
        verdict = Verifier().inspect(payload, Compiler().build(payload), timeout)
        passed = verdict["accepted"]
        require(passed or verdict["code"] == "rejected",
                "Inconclusive positive_control. Check its schema and execution or omit the pair")
        result.update(positive_control=alt, positive_reason=reason, positive_passed=passed)
        # Controls chosen after seeing the answer challenge this witness. To offer a
        # new design as a reusable validator, calibrate it in a method problem first.
        if passed and "design" not in attempt:
            result["validation_scope"] = "validator"
    return result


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
