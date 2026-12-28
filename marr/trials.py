"""Execute one scoped design with a matched control and fresh independent reviews."""

import asyncio
from copy import deepcopy
from pathlib import Path

from .archive import profile
from .campaign import Campaign
from .config import config
from .coordination import fingerprint
from .engine import Research
from .experiments import annotate, history, record, relative, select
from .kernel import encode, require
from .reflection import applicable, arm, load, reflect


def choose(report, requested):
    if requested:
        return select(report, requested)
    for item in report["experiments"]:
        if item["history"]["action"] in ("test", "replicate"):
            return item
    raise ValueError("No fresh prediction or replication pending. Inspect history before revisiting a design.")


def controls(batch, item, sources):
    design = item["design"]
    candidates = [r for _, r in sources if arm(r) == design["control_id"]]
    require(candidates, "Missing control archive")
    original = candidates[0]
    require(not original["regressions"], "Use manual trials to review and import negative controls")
    expected = original["settings"]
    settings = deepcopy(batch.settings)
    if batch.programs:
        # Allow only the resource settings exposed by the local study CLI.
        for key in ("max_agents", "max_parallel", "evidence_bytes", "verify_seconds", "study_seconds"):
            if key in expected["limits"]:
                settings["limits"][key] = expected["limits"][key]
    peer = expected["peer_hints"]
    require(profile(config(settings), batch.programs, peer) == expected,
            "Provide the original study programs or matching provider and budget")
    arms = [(settings, peer, [])]
    trial = deepcopy(settings)
    factor = design["factor"]
    reuse = []
    if factor == "reuse":
        donors = [path for path, r in sources if fingerprint(r) == design["trial"]]
        require(donors, "Missing donor")
        reuse = [donors[0]]
    elif factor == "peer_hints":
        peer = design["trial"]
    else:
        require(applicable(expected, factor), "Unsupported intervention")
        trial["limits"][factor] = design["trial"]
    config(trial)
    arms.append((trial, peer, reuse))
    return original["root"]["goal"], arms


def experiment(args):
    require(args.pairs > 0, "Specify a positive number of pairs")
    prior = history(args.history)
    report = annotate(reflect(args.runs), prior)
    item = choose(report, args.id)
    sources = [(Path(path), load(path)) for path in args.runs]
    for path, _ in sources:
        relative(args.history, path)
    batch = Campaign(args, 2*args.pairs)
    relative(args.history, batch.out)
    question, arms = controls(batch, item, sources)
    # Save the original prediction before paying for either arm.
    (batch.out / "prediction.json").write_text(encode(item), encoding="utf-8")
    outcomes = []
    for i in range(args.pairs):
        pair = [batch.out / f"{i+1}-{name}" for name in ("control", "trial")]
        for j in ((0, 1) if i % 2 == 0 else (1, 0)):
            cfg, peer, reuse = arms[j]
            batch.admit()
            engine = Research(cfg, agents=batch.programs, output=pair[j], peer_hints=peer, reuse=reuse)
            result = asyncio.run(engine.run(question))
            batch.settle(result)
        tested = record(args.history, args.runs, pair, item["id"])
        verdict = select(tested, item["id"])
        outcomes.append(dict(status=verdict["status"], result=verdict["result"], pair=tested["test"]))
    final = select(annotate(report, history(args.history)), item["id"])
    summary = dict(id=item["id"], design=item["design"], history=final["history"], outcomes=outcomes)
    if final["history"]["action"] == "review_change":
        summary["proposal"] = dict(hypothesis=item["hypothesis"], scope=item["design"]["question"],
                                   intervention=item["design"]["factor"], value=item["design"]["trial"],
                                   requires_independent_review=True, applied=False)
    (batch.out / "assessment.json").write_text(encode(summary), encoding="utf-8")
    return summary
