"""Generate hypotheses from selected work. No model, policy change or trial dispatch."""

from collections import Counter, defaultdict
from copy import deepcopy
from itertools import permutations
from pathlib import Path

from .wire import loads
from .archive import inspect
from .coordination import fingerprint
from .kernel import Invalid, require
from .meter import measurements, tickets


def load(path):
    directory = Path(path)
    record = loads((directory / "report.json").read_text(encoding="utf-8"))
    require(record["version"] == 5, "Reflection needs format 5 results")
    blobs, _ = inspect(record, directory)
    sizes = {}
    for call in tickets(record):
        if "witness_bytes" in call:
            task = call["task"]
            if task not in sizes:
                node = record["problems"][task]
                sizes[task] = {len(blobs[a["candidate"]["evidence"]]) for a in node["attempts"]}
            require(call["role"] == "verifier" and type(call["witness_bytes"]) is int
                    and call["witness_bytes"] in sizes[task], "Changed witness size")
    return record


def costs(record):
    """A prediction requires reconciled usage and an actual root review."""
    try:
        result = measurements(record)
    except Invalid:
        return None
    if record["status"] == "solved" and not any(
            c["task"] == "R" and c["role"] == "verifier" for c in tickets(record)):
        return None
    return result if min(result.values()) >= 0 else None


def exclusion(record):
    if record["status"] != "solved":
        return "unfinished"
    if record["previous"] or record["round"] != 1:
        return "resumed"
    if costs(record) is None:
        return "uncertain_usage"


def scope(record):
    root = record["root"]
    terms = sorted({term for n in record["problems"].values() if n["status"] == "solved"
                    for term in n["candidate"]["assumptions"]})
    return fingerprint([root["goal"], root["contract"], root["answer"], terms, record["regressions"]])


def arm(record):
    return fingerprint([scope(record), record["settings"], record["imports"]])


# Only vary one effective, non-authority setting. Never propose more spending or tools.
INTERVENTIONS = {
    "evidence_bytes": "evidence window", "peer_hints": "peer suggestions",
    "verify_seconds": "validation deadline", "study_seconds": "local program deadline",
    "max_parallel": "concurrent dispatches", "max_agents": "local program slots",
    "max_output_tokens": "chat output allowance",
}


def applicable(settings, factor):
    backend = settings["backend"]
    if factor in ("study_seconds", "max_agents"):
        return backend == "study"
    if factor in ("max_parallel", "max_output_tokens"):
        return backend == "chat"
    return factor in INTERVENTIONS


def plan(record, factor, trial, evidence, hypothesis, metric="decisions"):
    settings = deepcopy(record["settings"])
    imports = []
    if factor == "reuse":
        baseline = []
        imports = [trial]
    else:
        fields = settings if factor == "peer_hints" else settings["limits"]
        baseline, fields[factor] = fields[factor], trial
    design = dict(question=fingerprint(record["root"]["goal"]), factor=factor,
                  control=baseline, trial=trial, primary=metric, measures=sorted(costs(record)),
                  control_id=arm(record), trial_id=fingerprint([scope(record), settings, imports]))
    return dict(id=fingerprint(design), hypothesis=hypothesis, design=design,
                evidence=evidence, status="untested")


def contrasts(records):
    """Let observed differences suggest either direction, even without a known symptom."""
    groups = defaultdict(lambda: defaultdict(list))
    for run, r in records:
        for factor in INTERVENTIONS:
            if not applicable(r["settings"], factor):
                continue
            fixed = deepcopy(r["settings"])
            fields = fixed if factor == "peer_hints" else fixed["limits"]
            if factor not in fields:
                continue
            value = fields.pop(factor)
            if factor == "peer_hints":
                require(type(value) is bool, "Invalid peer hint setting")
            group = (factor, scope(r), fingerprint(fixed))
            groups[group][value].append((r, dict(run=run, value=value, costs=costs(r))))
    for (factor, _, _), values in groups.items():
        for control, trial in permutations(values, 2):
            before, after = values[control], values[trial]
            observations = [row for _, row in before + after]
            measures = observations[0]["costs"].keys()
            if any(row["costs"].keys() != measures for row in observations):
                continue
            # Compare the most expensive trial to the least expensive control
            # in each dimension, so a single favorable pair cannot hide a loss.
            gap = {m: max(o["costs"][m] for _, o in after) - min(o["costs"][m] for _, o in before)
                   for m in measures}
            if min(gap.values()) < 0 and max(gap.values()) <= 0:
                metric = next(k for k in measures if gap[k] < 0)
                label = INTERVENTIONS[factor]
                unit = metric.replace("_", " ")
                hypothesis = f"Changing the {label} from {control} to {trial} will again reduce {unit}."
                yield plan(before[0][0], factor, trial, observations, hypothesis, metric)


def propose(records):
    """Use only independent, complete observations. A suggestion never becomes an instruction."""
    experiments = {}
    leaves = defaultdict(list)
    if len(records) == 1 and not any("witness_bytes" in c or "peer" in c for c in tickets(records[0])):
        return []
    eligible = [(fingerprint(r), r) for r in records if not exclusion(r) and not r["imports"]]
    if len(eligible) > 1:
        for proposal in contrasts(eligible):
            collect(experiments, proposal)
    for run, r in eligible:
        window = r["settings"]["limits"]["evidence_bytes"]
        reads = Counter((c["task"], c["witness_bytes"]) for c in tickets(r) if "witness_bytes" in c)
        for (node, size), count in reads.items():
            if window < size:
                proposal = plan(r, "evidence_bytes", size,
                                [dict(run=run, node=node, pages=count, witness_bytes=size)],
                                "Fitting the reviewed witness in one evidence window will reduce role calls.")
                collect(experiments, proposal)

        # A delivered hint can be useful without an explicit link. Test removal before judging it.
        hints = sum("peer" in c for c in tickets(r))
        if (hints and r["settings"].get("peer_hints") is True and "decision_bytes" in r["usage"]
                and not any(e["phase"] == "link" for e in r["events"])):
            proposal = plan(r, "peer_hints", False, [dict(run=run, hints=hints, links=0)],
                            "Omitting suggestions will reduce input bytes with no extra decisions.", "decision_bytes")
            collect(experiments, proposal)

        if len(eligible) < 2:
            continue
        for row in r["findings"]["witnesses"]:
            n = r["problems"][row["node"]]
            if n["level"] == 0 and "contract" in n["goal"] and not n["dependencies"]:
                leaves[row["obligation"]].append((run, r, n))

    for work in leaves.values():
        # A standalone donor permits one exact intervention. Importing a whole graph
        # could accidentally supply the answer to a different part of the experiment.
        donors = sorted(run for run, _, node in work if node["id"] == "R")
        variants = {fingerprint([n["answer"], sorted(set(n["candidate"]["assumptions"]))]) for _, _, n in work}
        if not donors or len(variants) != 1:
            continue
        donor = donors[0]
        for run, r, node in work:
            if run == donor:
                continue
            evidence = [dict(run=donor, node="R"), dict(run=run, node=node["id"])]
            proposal = plan(r, "reuse", donor, evidence,
                            "Rechecking the existing witness will use fewer role calls than reconstructing it.")
            collect(experiments, proposal)
    return [experiments[key] for key in sorted(experiments)]


def collect(experiments, proposal):
    existing = experiments.setdefault(proposal["id"], proposal)
    if existing is not proposal:
        existing["evidence"].extend(row for row in proposal["evidence"] if row not in existing["evidence"])


def identity(record):
    return record.get("run_id") or fingerprint(record)


def evaluate(proposal, pair, seen):
    """A fresh pair must match the predicted arms including the original review scope."""
    before, after = pair
    ids = [identity(r) for r in pair]
    design = proposal["design"]
    if len(set(ids)) != 2 or not seen.isdisjoint(ids):
        return "inconclusive", "overlapping_runs"
    for name, r in zip(("control", "trial"), pair):
        reason = exclusion(r)
        if reason:
            return "inconclusive", name + "_" + reason
        if arm(r) != design[name + "_id"]:
            return "inconclusive", name + "_mismatch"
    if design["factor"] == "reuse" and not any(
            n.get("reuse", {}).get("run") == design["trial"] for n in after["problems"].values()):
        return "inconclusive", "witness_unused"
    left, right = costs(before), costs(after)
    if left.keys() != right.keys() or sorted(left) != design["measures"]:
        return "inconclusive", "unmatched_measurements"
    delta = {key: right[key] - left[key] for key in left}
    passed = delta[design["primary"]] < 0 and max(delta.values()) <= 0
    return ("supported" if passed else "not_supported"), delta


def reflect(directories, test=None):
    runs, inputs, seen = {}, defaultdict(list), {}
    for position, directory in enumerate(directories, 1):
        record = load(directory)
        key = fingerprint(record)
        require(seen.setdefault(identity(record), key) == key, "Conflicting reports for one run")
        inputs[key].append(position)
        runs[key] = record
    ordered = [runs[k] for k in sorted(runs)]
    proposals = propose(ordered)
    sources = []
    for key in sorted(runs):
        record = runs[key]
        reason = exclusion(record) or ("imported" if record["imports"] else None)
        sources.append(dict(run=key, inputs=inputs[key], status=record["status"], excluded=reason))
    report = dict(sources=sources, experiments=proposals, protocol=[
        "Use two fresh runs with the recorded question, budget, checks and independent review.",
        "Repeat the control and vary only the named factor in the trial. Include failed runs.",
        "Require the same reviewed answer and assumptions. The primary measure must decrease "
        "with no increase in other listed measures. Reuse measures marginal work only."])
    if test:
        require(len(test) == 2, "Supply a control and trial")
        pair = [load(directory) for directory in test]
        report["test"] = [dict(run=fingerprint(r), identity=identity(r), status=r["status"], costs=costs(r)) for r in pair]
        for proposal in proposals:
            proposal["status"], proposal["result"] = evaluate(proposal, pair, seen.keys())
    return report
