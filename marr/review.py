"""Turn candidates into certificates and bind independent reviews to the evidence."""

from .assurance import assess_controls
from .coordination import fingerprint
from .decisions import binding, premises, proof, text
from .design import discrepancy
from .evidence import assess_review
from .graph import premise_keys
from .inquiry import direct_observation
from .kernel import encode, require
from .proof import Compiler, Verifier, digest, proof_path
from .regressions import InadequateMethod, challenges


def withdraw(engine, n, gap="The prior test was insufficient."):
    """Retain the witness and archive the replaceable check for the next decision."""
    if n["origin"] == "input":
        return
    rejected = n.pop("contract")
    if n["origin"] == "dependency":
        failed = n.setdefault("failed_methods", [])
        identity = fingerprint(rejected)
        if identity not in failed:
            failed.append(identity)
    if engine.validation_first:
        # A fresh design must not inherit the old answer, its evidence or a raw repair packet.
        n.pop("extra", None)
        n["gap"] = gap + " Seek a different discriminator or a prerequisite."
    elif n["origin"] != "validator":
        ref = engine.save_repair(n, "researcher", encode({"contract": rejected}).encode())
        n["extra"] = {"rejected_id": ref, "repair_role": "researcher"}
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
    verdict = Verifier().inspect(payload, code, engine.cfg["limits"]["verify_seconds"])
    ok, reason = verdict["accepted"], verdict["reason"]
    path = proof_path(n["id"], len(n["attempts"])+1)
    if engine.out:
        (engine.out / path).write_bytes(code)
    engine.emit(n, "compile", "Compiled certificate", file=path, sha256=digest(code))
    a = dict(by=n["author"], passed=ok, reason=reason, sha256=digest(code), file=path,
             contract=n["contract"], candidate=n["candidate"],
             diagnostic={k: v for k, v in verdict.items() if k not in ("accepted", "reason")},
             dependencies=premise_keys(n, engine.nodes),
             consulted=sorted(k for k in n["dependencies"] if engine.nodes[k]["status"] == "solved"))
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
        if verdict["code"] in ("budget", "timeout", "invalid_result"):
            withdraw(engine, n, "Inconclusive check (" + verdict["code"] + ").")
            if "contract" not in n and not n["author"].startswith("validator-"):
                n["retry_witness"] = True
            detail = ("The input check stays pinned." if "contract" in n else
                      "Supply a cheaper equivalent check or request validation.")
            engine.remember(n, "method", "Check inconclusive. Candidate retained. " + detail)


def resolutions(disputes, reply, reason):
    ids = [case["id"] for case in disputes]
    supplied = reply.get("resolve", [])
    require(type(supplied) in (list, dict) and all(type(k) is str for k in supplied)
            and len(supplied) == len(ids) and set(supplied) == set(ids),
            "Resolve each disputed negative once by ID or reject the method")
    if isinstance(supplied, dict):
        return {k: text(supplied[k], "resolution") for k in ids}
    # A common argument may address multiple disputes. Archive it against every ID.
    return {k: reason for k in ids}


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
    if "premises" in reply:
        require(type(reply["premises"]) is list and all(type(k) is str for k in reply["premises"])
                and sorted(reply["premises"]) == a["dependencies"], "Review the declared premises or reject")
    resolved = resolutions(n.get("disputes", []), reply, reason) if reply["accept"] else {}
    missing = text(reply["missing_check"], "missing_check") if "missing_check" in reply else None
    if not reply["accept"] and "counterexample" in reply:
        example = dict(n["candidate"], answer=reply["counterexample"])
        payload = proof(n, example, engine.blobs)
        result = Verifier().inspect(payload, Compiler().build(payload), engine.cfg["limits"]["verify_seconds"])
        require(result["code"] not in ("timeout", "budget", "invalid_result"), "Counterexample check inconclusive")
        require(result["accepted"], "Provide an actual false positive or omit counterexample")
    require(not {"validation_scope", "positive_passed"} & reply.keys(), "The engine determines validation scope")
    if reply["accept"]:
        a.update(assess_controls(n, a, reply, engine.blobs, engine.cfg["limits"]["verify_seconds"],
                                 engine.agentic and n["id"] == "R"))
    if a["dependencies"] and "premises" not in a:
        # A pending review may have been resumed from an original format 5 archive.
        a["premises"] = premises(engine.nodes, a["dependencies"])
    if resolved:
        a["resolutions"] = resolved
    a["review"] = dict(accept=reply["accept"], reason=reason, binding=binding(n, a), by="verifier",
                       resolved=list(resolved))
    if missing:
        a["review"]["missing_check"] = missing
        n["missing_check"] = missing
    else:
        n.pop("missing_check", None)
    engine.remember(n, "review", reason)
    if reply["accept"]:
        n.update(status="solved", answer=a["candidate"]["answer"])
        for item in n["hypotheses"]:
            if "subject" not in item:
                item.update(direct_observation(item, n))
    else:
        n.update(status="investigating", needs_revision=True)
        # An evidence error must not blacklist the correct answer with repaired support.
        wrong = "counterexample" in reply and encode(reply["counterexample"]) != encode(n["candidate"]["answer"])
        if wrong:
            engine.knowledge.record(n, reply["counterexample"], reason)
            withdraw(engine, n, discrepancy(n, reply["counterexample"]))
        elif reply.get("invalid_method") is True:
            withdraw(engine, n)
