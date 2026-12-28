"""Turn candidates into certificates and bind independent reviews to the evidence."""

from .assurance import assess_controls
from .coordination import fingerprint
from .decisions import binding, premises, proof, text
from .design import discrepancy
from .evidence import assess_review
from .inquiry import evaluate
from .kernel import encode, require
from .proof import Compiler, Verifier, digest, proof_path
from .regressions import InadequateMethod, challenges


def withdraw(engine, n, gap="The prior test was insufficient."):
    """Retain the witness and archive the replaceable check for the next decision."""
    if n["origin"] == "input":
        return
    rejected = n.pop("contract")
    if n["origin"] == "dependency":
        n["method_failed"] = True
    if n["origin"] != "validator":
        ref = engine.store(n, encode({"contract": rejected}).encode())
    if engine.validation_first:
        # A fresh design must not inherit the old answer, its evidence or a raw repair packet.
        n.pop("extra", None)
        n["gap"] = gap + " Seek a different discriminator or a prerequisite."
    elif n["origin"] != "validator":
        n["extra"] = {"rejected_id": ref}
    n.pop("origin")
    n.pop("method_source", None)


def validate(engine, n):
    try:
        n["disputes"] = challenges(n, engine.knowledge.cases(n), engine.blobs,
                                   engine.cfg["limits"]["verify_seconds"], engine.knowledge.disputed)
    except InadequateMethod:
        if not engine.validation_first or n["origin"] == "input":
            raise
        n["needs_revision"] = True
        withdraw(engine, n, "The check did not reject a recorded negative.")
        engine.remember(n, "method", n["gap"])
        return
    payload = proof(n, n["candidate"], engine.blobs)
    code = Compiler().build(payload)
    ok, reason = Verifier().check(payload, code, engine.cfg["limits"]["verify_seconds"])
    path = proof_path(n["id"], len(n["attempts"])+1)
    if engine.out:
        (engine.out / path).write_bytes(code)
    engine.emit(n, "compile", "Compiled certificate", file=path, sha256=digest(code))
    a = dict(by=n["author"], passed=ok, reason=reason, sha256=digest(code), file=path,
             contract=n["contract"], candidate=n["candidate"],
             dependencies=sorted(k for k in n["dependencies"] if engine.nodes[k]["status"] == "solved"))
    if n["origin"] == "validator":
        a["design"] = fingerprint(n["designs"][-1])
    if "reuse" in n:
        a["source"] = n["reuse"]
    if a["dependencies"]:
        a["premises"] = premises(engine.nodes, a["dependencies"])
    n["attempts"].append(a)
    engine.remember(n, "validate", reason)
    if ok:
        n["status"] = "verifying"
    else:
        n["needs_revision"] = True
        if reason in ("Invalid: Evaluation budget exhausted", "Certificate verification timed out"):
            withdraw(engine, n, "The check exceeded the interpreter budget.")
            detail = ("The input check stays pinned." if "contract" in n else
                      "Supply a cheaper equivalent check or request validation.")
            engine.remember(n, "method", "Check inconclusive. Candidate retained. " + detail)


def review(engine, n, reply):
    require(type(reply.get("accept")) is bool, "Expected boolean accept")
    reason = text(reply.get("reason"), "reason")
    require(not (reply["accept"] and (reply.get("invalid_method") is True or "counterexample" in reply)),
            "Reject a method you identify as invalid or give a counterexample for")
    if n["status"] == "literature":
        record = n["literature"]
        assess_review(record, reply)
        n["status"] = "known" if record["confidence"] == "high" else "investigating"
        engine.remember(n, "literature", record["reason"])
        return
    a = n["attempts"][-1]
    require(a["passed"] and "review" not in a, "Review requires an unreviewed passing validation")
    if reply["accept"] and (n.get("disputes") or "resolve" in reply):
        require(reply.get("resolve") == [c["id"] for c in n.get("disputes", [])],
                "Explicitly resolve the disputed negatives by ID in resolve, or reject the method")
    if not reply["accept"] and "counterexample" in reply:
        example = dict(n["candidate"], answer=reply["counterexample"])
        payload = proof(n, example, engine.blobs)
        ok, _ = Verifier().check(payload, Compiler().build(payload))
        require(ok, "Provide an actual false positive or omit counterexample")
    require(not {"validation_scope", "positive_passed"} & reply.keys(), "The engine determines validation scope")
    if reply["accept"]:
        a.update(assess_controls(n, a, reply, engine.blobs, engine.cfg["limits"]["verify_seconds"],
                                 engine.agentic and n["id"] == "R"))
    if a["dependencies"] and "premises" not in a:
        # A pending review may have been resumed from an original format 5 archive.
        a["premises"] = premises(engine.nodes, a["dependencies"])
    a["review"] = dict(accept=reply["accept"], reason=reason, binding=binding(n, a), by="verifier",
                       resolved=reply.get("resolve", []))
    engine.remember(n, "review", reason)
    if reply["accept"]:
        n.update(status="solved", answer=a["candidate"]["answer"])
        for item in n["hypotheses"]:
            if "check" in item and "subject" not in item:
                item["outcome"] = evaluate(item["check"], n)["outcome"]
    else:
        n.update(status="investigating", needs_revision=True)
        # An evidence error must not blacklist the correct answer with repaired support.
        wrong = "counterexample" in reply and encode(reply["counterexample"]) != encode(n["candidate"]["answer"])
        if wrong:
            engine.knowledge.record(n, reply["counterexample"], reason)
            withdraw(engine, n, discrepancy(n, reply["counterexample"]))
        elif reply.get("invalid_method") is True:
            withdraw(engine, n)
