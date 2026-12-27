"""Offline replay. Report JSON is data and cannot supply commands or file paths."""

import json
from pathlib import Path
from .config import goal
from .kernel import encode, require


def replay(source, directory):
    directory = Path(directory)
    result = json.loads((directory / "report.json").read_text(encoding="utf-8"))
    if result["version"] == 5:
        from .archive import inspect
        require(result["status"] == "solved" and encode(goal(source)) == encode(result["root"]["goal"]),
                "Incomplete result or changed problem")
        _, certificates = inspect(result, directory)
        return dict(status="solved", basis=result["root"]["origin"], certificates=certificates,
                    validation_scope=result["root"]["attempts"][-1].get("validation_scope", "witness"),
                    answer=result["root"]["answer"])
    from .legacy import complete
    return complete(source, directory, result)


def checked_findings(directory, *, evidence=None, current=False):
    """Recheck useful units of work without upgrading an incomplete root."""
    directory = Path(directory)
    result = json.loads((directory / "report.json").read_text(encoding="utf-8"))
    if current:
        require(result["version"] == 5, "Memory requires format 5 archives")
    if result["version"] == 5:
        from .archive import inspect
        blobs, _ = inspect(result, directory)
        if evidence is not None:
            evidence.update(blobs)
        return result, result["findings"]
    from .legacy import inventory_for
    return inventory_for(directory, result)


def pin(source, directory, destination):
    """Export the proposed contract for review before a separate run."""
    report, _ = checked_findings(directory, current=True)
    root = report["root"]
    require(report["status"] == "solved" and encode(goal(source)) == encode(root["goal"]),
            "Incomplete result or changed problem")
    require(root["attempts"][-1].get("validation_scope") == "validator",
            "Witness only. Pin requires a reviewed alternative and a rejected negative control")
    pinned = {**source, "contract": root["contract"]}
    with Path(destination).open("x", encoding="utf-8") as file:
        json.dump(pinned, file, ensure_ascii=False, indent=2)
        file.write("\n")
