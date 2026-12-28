"""Run the same negative controls during validation, recovery and replay."""

from .coordination import target_id, fingerprint
from .decisions import proof
from .kernel import Invalid, require
from .proof import Compiler, Verifier


class InadequateMethod(Invalid):
    """A failure of the check itself, distinct from a damaged regression record."""


def challenges(node, cases, blobs, timeout, allowed):
    disputed = []
    target = target_id(node)
    for case in cases:
        if case["target"] != target:
            continue
        require(case["id"] == fingerprint([target, case["answer"]]), "Invalid regression record")
        candidate = dict(node["candidate"], answer=case["answer"])
        payload = proof(node, candidate, blobs)
        result = Verifier().inspect(payload, Compiler().build(payload), timeout)
        if result["accepted"]:
            if case["id"] not in allowed:
                raise InadequateMethod("Method accepts a recorded counterexample. " + case["reason"])
            disputed.append(case)
        elif result["code"] not in ("rejected", "case_mismatch", "invalid_shape"):
            raise InadequateMethod("Inconclusive regression")
    return disputed


def check_accepted(node, cases, blobs, timeout):
    review = node["attempts"][-1]["review"]
    resolved = review.get("resolved", [])
    require(type(resolved) is list, "Invalid dispute resolution")
    explanations = node["attempts"][-1].get("resolutions")
    if explanations is not None:
        require(type(explanations) is dict and set(explanations) == set(resolved)
                and all(type(v) is str and v.strip() for v in explanations.values()), "Invalid resolutions")
    pending = challenges(node, cases, blobs, timeout, resolved)
    require(pending == node.get("disputes", []) and resolved == [c["id"] for c in pending],
            "Unresolved counterexample or unexpected resolution")
