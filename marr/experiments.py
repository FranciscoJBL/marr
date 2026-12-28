"""Opt-in experiment memory. Replay evidence before trusting any historical verdict."""

from collections import defaultdict
from pathlib import Path

from .wire import loads
from .coordination import fingerprint
from .kernel import encode, require
from .reflection import reflect


def select(report, key=None):
    items = [item for item in report["experiments"] if key is None or item["id"] == key]
    require(len(items) == 1, "Select exactly one proposed experiment with --id")
    return items[0]


def relative(file, directory):
    base = file.parent.resolve(strict=True)
    path = Path(directory).resolve(strict=True)
    require(base in path.parents, "Place the journal above the selected archives")
    return path.relative_to(base).as_posix()


def resolve(file, name):
    base = file.parent.resolve(strict=True)
    p = Path(name)
    require(p.parts and not p.anchor and ".." not in p.parts and p.as_posix() == name,
            "Invalid journal reference")
    path = base / p
    require(path.resolve(strict=True) == path and not (path / "report.json").is_symlink(),
            "Linked journal reference")
    return path


def event(report, item):
    return dict(design=item["design"], hypothesis=item["hypothesis"],
                evidence=item["evidence"], status=item["status"], result=item["result"],
                sources=[s["run"] for s in report["sources"]], pair=report["test"])


def history(file):
    """One writer per journal. Never count a control or trial twice for one design."""
    file = Path(file)
    require(not file.is_symlink(), "Linked journal")
    records, seen = defaultdict(list), defaultdict(set)
    if file.exists():
        with file.open(encoding="utf-8") as rows:
            for line in rows:
                row = loads(line)
                key = row["id"]
                paths = [resolve(file, name) for name in row["paths"]]
                report = reflect(paths[:-2], paths[-2:])
                current = event(report, select(report, key))
                require(current == row["observation"], "Changed experiment evidence")
                ids = [arm["identity"] for arm in current["pair"]]
                require(seen[key].isdisjoint(ids), "Repeated experimental arm")
                seen[key].update(ids)
                records[key].append(current)
    return records


def record(file, directories, pair, key=None):
    file = Path(file)
    require(pair and len(pair) == 2, "Recording requires a fresh control and trial")
    report = reflect(directories, pair)
    item = select(report, key)
    key = item["id"]
    previous = history(file)[key]
    ids = [arm["identity"] for arm in report["test"]]
    require(item["result"] != "overlapping_runs" and not any(
        arm["identity"] in ids for row in previous for arm in row["pair"]), "Repeated experimental arm")
    paths = [relative(file, p) for p in [*directories, *pair]]
    row = dict(id=key, paths=paths, observation=event(report, item))
    with file.open("a", encoding="utf-8") as stream:
        stream.write(encode(row) + "\n")
    return report


def annotate(report, records):
    for item in report["experiments"]:
        observations = records.get(item["id"], [])
        counts = {status: sum(r["status"] == status for r in observations)
                  for status in ("supported", "not_supported", "inconclusive")}
        yes, no = counts["supported"], counts["not_supported"]
        if yes and no:
            action = "investigate_conflict"
        elif no:
            action = "deprioritize"
        elif yes >= 2:
            action = "review_change"
        elif yes:
            action = "replicate"
        elif observations:
            action = "check_controls"
        else:
            action = "test"
        item["history"] = dict(**counts, action=action,
                               observations=[fingerprint(row) for row in observations])
    report["experiments"].sort(key=lambda x: (
        x["history"]["action"] not in ("test", "replicate"), x["id"]))
    return report
