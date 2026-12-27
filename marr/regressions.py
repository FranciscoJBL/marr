"""Run the same negative controls during validation, recovery and replay."""

from .coordination import target_id, fingerprint
from .decisions import proof
from .kernel import require
from .proof import Compiler, Verifier


def challenges(node, cases, blobs, timeout, allowed):
    disputed = []
    target = target_id(node)
    for case in cases:
        if case["target"] != target:
            continue
        require(case["id"] == fingerprint([target, case["answer"]]), "Invalid regression record")
        candidate = dict(node["candidate"], answer=case["answer"])
        payload = proof(node, candidate, blobs)
        ok, reason = Verifier().check(payload, Compiler().build(payload), timeout)
        if ok:
            require(case["id"] in allowed, "Method accepts a recorded counterexample. " + case["reason"])
            disputed.append(case)
        else:
            require(reason.startswith(("Failed clause:", "Case ", "Invalid answer shape:")), "Inconclusive regression")
    return disputed


def check_accepted(node, cases, blobs, timeout):
    review = node["attempts"][-1]["review"]
    resolved = review.get("resolved", [])
    require(type(resolved) is list, "Invalid dispute resolution")
    pending = challenges(node, cases, blobs, timeout, resolved)
    require(pending == node.get("disputes", []) and resolved == [c["id"] for c in pending],
            "Unresolved counterexample or unexpected resolution")
