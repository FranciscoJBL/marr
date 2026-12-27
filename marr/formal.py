"""Translate a checked, closed natural-number computation to a Lean 4 proposition."""

from pathlib import Path

from .kernel import require
from .replay import replay


def export(problem, directory, destination):
    verdict = replay(problem, directory)
    require(problem.get("contract", {}).get("kind") == "natural_fold",
            "Lean export requires a pinned natural_fold problem")
    data = problem["data"]
    operator = " + " if data["op"] == "sum" else " * "
    # Every literal comes from the bounded, replayed integer witness, never from free text.
    first, *rest = data["terms"]
    expression = operator.join([f"({first} : Nat)", *map(str, rest)])
    statement = f"theorem marr_result : {expression} = {verdict['answer']} := by decide\n"
    with Path(destination).open("x", encoding="utf-8") as file:
        file.write(statement)
    return dict(exported=str(destination), lean_checked=False)
