"""A separate verifier checks compiler output and runs it in a new process."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

from .conjunction import uses_conjunction
from .kernel import check_size, compact, encode, require
from .methods import needed
from .schema import schema
from .validation import validate_payload


def render(payload, *, legacy=False):
    check_size(payload, "Certificate", 512000)
    raw = encode(payload) if legacy else compact(payload)

    def source(name):
        # Only fixed, shipped filenames. Historical snapshots are inert package data.
        root = Path(__file__).parent
        path = root / "certificates_v1" / (name + ".txt") if legacy else root / (name + ".py")
        return path.read_text(encoding="utf-8")

    base = source("kernel")
    if validate_payload(payload):
        base += "\n" + source("validation")
        level = payload["level"]
        if needed(payload["contract"], level) or (level and needed(payload["answer"], level-1)):
            base += "\n" + source("methods")
        if uses_conjunction(payload["contract"], level) or (level and uses_conjunction(payload["answer"], level-1)):
            base += "\n" + source("conjunction")
        base += "\nverify = verify_extended\n"
    if "answer_schema" in payload:
        require(payload["level"] == 0, "Declare the schema on the target problem")
        schema(payload["answer_schema"])
        base += "\n" + source("schema")
        base += "\nsemantic = verify\n\ndef verify(payload):\n    return check_then_verify(payload, semantic)\n"
    # Keep the entire payload in one quoted string literal.
    return (base + "\n\nPAYLOAD = json.loads(" + repr(raw) + ")\n"
            "if __name__ == '__main__':\n"
            "    result = verify(PAYLOAD)\n"
            "    print(encode(result))\n"
            "    raise SystemExit(0 if result['accepted'] else 1)\n").encode("utf-8")


def matches(payload, code):
    return render(payload) == code or render(payload, legacy=True) == code


class Compiler:
    def build(self, payload, *, legacy=False):
        code = render(payload, legacy=legacy)
        compile(code, "certificate.py", "exec")
        return code


def digest(code):
    return hashlib.sha256(code).hexdigest()


def proof_path(name, attempt):
    key = name if len(name) <= 200 else digest(name.encode())
    return f"proofs/{key}-{attempt}.py"


def failure(code, reason):
    return dict(accepted=False, reason=reason, code=code, path=[], steps=None)


class Verifier:
    def inspect(self, payload, code, timeout=5):
        # Always execute the locally rebuilt bytes, even for pre-versioned reports.
        trusted = render(payload)
        legacy = trusted != code
        if legacy:
            trusted = render(payload, legacy=True)
            if trusted != code:
                return failure("code_mismatch", "Code does not match contract and answer")
        try:
            proc = subprocess.run([sys.executable, "-I", "-S", "-B", "-"], input=trusted,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        except subprocess.TimeoutExpired:
            return failure("timeout", "Certificate verification timed out")
        try:
            result = json.loads(proc.stdout)
            if (proc.returncode not in (0, 1) or result["accepted"] is not (proc.returncode == 0)
                    or type(result["reason"]) is not str):
                raise ValueError
            if legacy:
                labels = {"Failed clause:": "rejected", "Case ": "case_mismatch",
                          "Invalid answer shape:": "invalid_shape", "Invalid: Evaluation budget exhausted": "budget"}
                label = next((v for k, v in labels.items() if result["reason"].startswith(k)), "invalid_input")
                result.update(code="accepted" if result["accepted"] else label, path=[], steps=None)
            if (result["code"] not in ("accepted", "rejected", "case_mismatch", "invalid_shape", "budget", "invalid_input")
                    or (result["code"] == "accepted") != result["accepted"] or type(result["path"]) is not list
                    or not all(type(p) in (str, int) for p in result["path"])
                    or (not legacy and type(result["steps"]) is not int)):
                raise ValueError
            return result
        except (ValueError, KeyError, TypeError):
            return failure("invalid_result", "Verifier process returned no verdict")

    def check(self, payload, code, timeout=5):
        result = self.inspect(payload, code, timeout)
        return result["accepted"], result["reason"]
