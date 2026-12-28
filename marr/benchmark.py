"""Four paired policies on one question. Only the evaluator sees the separate scoring predicate."""

import asyncio
from time import monotonic

from .campaign import Campaign, read
from .config import Exhausted, goal
from .coordination import fingerprint
from .decisions import check_spec, scalar, semantic_rule
from .engine import Research
from .kernel import Invalid, encode, require, verify
from .meter import measurements
from .replay import replay
from .schema import check_shape


ARMS = ("direct", "reviewed", "cold", "warm")


class SingleProposal(Research):
    """A baseline may make one proposal. Never tag an unreviewed answer as solved."""

    validation_first = False
    proposal = None
    direct = False

    async def turn(self, node, owner):
        if owner != "verifier" and self.round.calls:
            self.round.stop = "Single proposal exhausted"
            return
        await super().turn(node, owner)

    async def process(self, node, role, reply, call, ctx):
        if role == "researcher":
            if type(reply) is dict and "answer" in reply:
                self.proposal = reply
            if self.direct or self.proposal is None or "need" in reply:
                raise Exhausted("Single proposal complete")
        await super().process(node, role, reply, call, ctx)


def grade(problem, oracle, answer):
    for spec in (problem, problem.get("contract", {}), oracle):
        if "answer_schema" in spec:
            try:
                check_shape(spec["answer_schema"], answer)
            except Invalid:
                return "incorrect"
    boolean = any(spec.get("answer_schema") == "bool" for spec in (problem, problem.get("contract", {}), oracle))
    judgment = verify(dict(level=0, contract=semantic_rule(oracle, 0), data=problem["data"],
                           answer=answer if boolean else scalar(answer)))
    if judgment["accepted"]:
        return "correct"
    return "incorrect" if judgment["code"] == "rejected" else "ungradable"


def round_result(batch, label, arm, problem, oracle, prior):
    batch.admit()
    dest = batch.out / label
    start = monotonic()
    seed = [batch.out / prior["path"]] if arm == "warm" and prior["verified"] else []
    runner = SingleProposal if arm in ("direct", "reviewed") else Research
    engine = runner(batch.settings, agents=batch.programs, output=dest, reuse=seed)
    if arm == "direct":
        engine.direct = True
    r = asyncio.run(engine.run(problem))
    batch.settle(r)
    elapsed = monotonic() - start
    verified = r["status"] == "solved"
    verdict = "unfinished"
    if verified:
        answer = replay(problem, dest)["answer"]
        verdict = grade(problem, oracle, answer)
    elif arm == "direct" and engine.proposal is not None:
        answer = engine.proposal["answer"]
        verdict = grade(problem, oracle, answer)
        (dest / "proposal.json").write_text(encode(engine.proposal), encoding="utf-8")
    cost = measurements(r)
    return dict(path=label, arm=arm, question=fingerprint(problem), oracle=fingerprint(oracle),
                run=fingerprint(r), status="proposed" if arm == "direct" and engine.proposal else r["status"],
                verified=verified, grade=verdict, false_positive=verified and verdict == "incorrect",
                seconds=round(elapsed, 6), cost=cost, preparation=prior["cost"] if seed else None,
                reused=r["usage"]["reused"], repairs=r["usage"]["repairs"],
                cost_usd=r["usage"]["cost_usd"])


def summarize(rows):
    results = {}
    for arm in ARMS:
        group = [row for row in rows if row["arm"] == arm]
        results[arm] = dict(attempts=len(group), correct=sum(r["grade"] == "correct" for r in group),
                            verified_correct=sum(r["grade"] == "correct" and r["verified"] for r in group),
                            false_positives=sum(r["false_positive"] for r in group),
                            unfinished=sum(r["grade"] == "unfinished" for r in group),
                            ungradable=sum(r["grade"] == "ungradable" for r in group),
                            tokens=sum(r["cost"]["tokens"] for r in group),
                            decisions=sum(r["cost"]["decisions"] for r in group),
                            seconds=round(sum(r["seconds"] for r in group), 6),
                            preparation_tokens=sum((r["preparation"] or {}).get("tokens", 0) for r in group),
                            preparation_decisions=sum((r["preparation"] or {}).get("decisions", 0) for r in group))
    return results


def benchmark(args):
    cases = []
    for path in args.cases:
        raw = read(path)
        question = goal(raw["goal"])
        oracle = check_spec(raw["oracle"], 0)
        require(oracle["kind"] == "python", "Score the raw answer with a Python predicate")
        cases.append((question, oracle))
    batch = Campaign(args, len(cases) * len(ARMS) * args.repeat)
    rows = []
    with (batch.out / "rows.jsonl").open("x", encoding="utf-8") as log:
        for i, (problem, oracle) in enumerate(cases, 1):
            for j in range(1, args.repeat+1):
                cold = None
                for arm in ARMS:
                    row = round_result(batch, f"{i}-{j}-{arm}", arm, problem, oracle, cold)
                    if arm == "cold":
                        cold = row
                    log.write(encode(row) + "\n")
                    log.flush()
                    rows.append(row)
    summary = summarize(rows)
    (batch.out / "summary.json").write_text(encode(summary), encoding="utf-8")
    return summary
