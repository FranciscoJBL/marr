"""Two presentations of one public, accepted result. No model calls or replay."""

import json
from bisect import bisect_left
from itertools import accumulate
from pathlib import Path

from . import inquiry
from .coordination import fingerprint, hex_id, inherited_assumptions
from .kernel import encode, require
from .observe import clean
from .proof import digest
from .report import e
from .solution_pdf import pdf
from .watch import regular
from .wire import loads


def explanation(node, directory):
    """Read the candidate's public evidence by content ID, never its attachments."""
    key = node["candidate"]["evidence"]
    if directory is None or not hex_id(key):
        return {}
    try:
        with regular(Path(directory).resolve() / "knowledge" / key) as source:
            raw = source.read()
        if digest(raw) != key:
            return {}
        data = loads(raw)
    except (OSError, ValueError, RecursionError):
        return {}
    if isinstance(data, str):
        try:
            parsed = loads(data)
        except (ValueError, RecursionError):
            parsed = None
        data = parsed if isinstance(parsed, dict) else {"explanation": data}
    if not isinstance(data, dict):
        return {}
    # Only the named public fields are prose, never stringify an entire evidence object.
    if isinstance(data.get("explanation"), dict):
        data = {**data["explanation"], **data}
    fields = ("summary", "eli5", "method", "explanation", "algorithm", "observation", "reconstruction")
    return {k: clean(data[k].strip()) for k in fields
            if isinstance(data.get(k), str) and data[k].strip() and not data[k].lstrip().startswith(("{", "["))}


def schedule(data, answer, children, directory):
    """Recognize start times only when they reconstruct a feasible machine schedule."""
    jobs = data.get("jobs")
    limit = data.get("deadline")
    if not (isinstance(jobs, list) and isinstance(answer, list) and len(jobs) == len(answer) > 0
            and type(limit) is int and 0 < limit):
        return
    machines = {}
    finishes = []
    ends = []
    for job, row in zip(jobs, answer):
        if not (isinstance(job, list) and isinstance(row, list) and len(job) == len(row) > 0):
            return
        end = 0
        ends.append([0])
        for op, start in zip(job, row):
            if not (isinstance(op, list) and len(op) == 2 and type(op[0]) is int
                    and type(op[1]) is int and op[1] > 0 and type(start) is int and start >= end):
                return
            end = start + op[1]
            ends[-1].append(end)
            machines.setdefault(op[0], []).append((start, end))
        finishes.append(end)
    for intervals in machines.values():
        intervals.sort()
        if any(a[1] > b[0] for a, b in zip(intervals, intervals[1:])):
            return
    finish = max(finishes)
    if finish > limit:
        return
    slack = limit - finish
    count = sum(map(len, jobs))
    method = "Add each duration to its start time, check the order of each job and sort each machine's " \
             "operations by time to check for overlaps. The last finish determines whether the plan fits."
    example = ""
    for child in children:
        sub = child.get("answer")
        if child["status"] != "solved" or not isinstance(sub, dict) or sub.get("ends") != ends:
            continue
        algorithm = explanation(child, directory).get("algorithm")
        method = (f"{algorithm} produced the finish times in {child['id']}." if algorithm
                  else f"{child['id']} supplied the finish times.")
        if algorithm and "tabu search" in algorithm.lower():
            method += " The search tries different machine orders while avoiding recent moves."
        method += " Subtracting each operation's duration from its finish time gives the start times below. " \
                  "The reviewer checked the resulting schedule against the deadline and machine constraints."
        i = finishes.index(finish)
        duration = jobs[i][-1][1]
        example = f" The last step takes {duration:,} ticks. Count back from {finish:,} to find its start at {finish-duration:,}."
        break
    return dict(title=f"The schedule finishes at {finish:,}",
                method=method,
                summary=f"The plan fits {count:,} operations on {len(machines):,} machines. "
                        f"All {len(jobs):,} jobs finish by the deadline. A faster plan may exist.",
                metrics=[("Last finish", finish), ("Deadline", limit), ("Time left", slack)],
                eli5=f"Imagine a workshop where each machine can help only one job at a time. "
                     f"The plan gives each step a turn. The last job finishes at {finish:,}, "
                     f"leaving {slack:,} ticks on the clock." + example,
                how="Add each step's length to its start time. Check that the next step waits its turn "
                    "and that two jobs never use the same machine at once. The latest finish sets the total time.",
                chart=(f"Finish time by job · deadline {limit:,}", limit,
                       [(f"Job {i}", t) for i, t in enumerate(finishes)]))


def coverage(data, answer):
    """Show population targets alongside ranked region counts when the columns agree."""
    if not isinstance(answer, dict):
        return
    names, sizes, targets = (data.get(k) for k in ("names", "n", "targets"))
    rank, counts = answer.get("rank"), answer.get("counts")
    if not (all(isinstance(x, list) for x in (names, sizes, targets, rank, counts))
            and 2 <= len(names) == len(sizes) == len(rank) and len(counts) == len(targets) > 0
            and all(isinstance(s, str) for s in names) and all(type(i) is int for i in rank)
            and sorted(rank) == list(range(len(names))) and all(type(n) is int and n > 0 for n in sizes)
            and [sizes[i] for i in rank] == sorted(sizes, reverse=True)
            and all(type(p) is int and 0 < p <= 100 for p in targets)
            and all(type(n) is int and 1 <= n <= len(names) for n in counts)
            and sum(sizes) == data.get("total") and type(data["total"]) is int
            and type(answer.get("qualifying_pairs")) is int and 0 < answer["qualifying_pairs"] <= len(names)**2
            and type(answer.get("margin")) is int):
        return
    totals = list(accumulate(sizes[i] for i in rank))
    if counts != [1 + bisect_left(totals, (data["total"] * p + 99) // 100) for p in targets]:
        return
    ordered = sorted(sizes)
    half = (data["total"] + 1) // 2
    pairs = sum(len(ordered) - bisect_left(ordered, half - size, i + 1)
                for i, size in enumerate(ordered))
    if pairs != answer["qualifying_pairs"]:
        return
    a, b = rank[:2]
    pair = sizes[a] + sizes[b]
    if not (data["total"] % 2 == 0 and 0 <= pair - data["total"]//2 == answer["margin"]
            and sizes[a] * 2 < data["total"]):
        return
    return dict(title="Two regions reach half",
                summary=f"{names[a]} and {names[b]} together account for {pair:,} of "
                        f"{data['total']:,} people. The largest region alone falls short.",
                method="Rank the regions by population and add their counts from largest to smallest. "
                       "Stop at each target and record how many regions it took. Count all pairs "
                       "separately to see how many reach half.",
                metrics=[("People in top two", pair), ("Above half", answer["margin"]),
                         ("Qualifying pairs", answer["qualifying_pairs"])],
                eli5=f"Imagine one pile of counters for each region and one counter per person. "
                     f"The biggest pile has {sizes[a]:,} counters. Add the next biggest pile, "
                     f"with {sizes[b]:,}, and you reach {pair:,}. Half of all the counters is {data['total']//2:,}.",
                how="Take the biggest piles first. If they fall short of a target, swapping in a smaller pile "
                    "cannot help. The first time the total reaches the target tells us how few piles we need.",
                chart=("Minimum regions by population target", len(names),
                       [(f"{p}%", n) for p, n in zip(targets, counts)]))


def describe(goal, answer, children, directory):
    data = goal.get("data")
    if isinstance(data, dict):
        brief = schedule(data, answer, children, directory)
        if not brief:
            brief = coverage(data, answer)
        if brief:
            return brief
    title = "The accepted solution"
    summary = None
    if isinstance(answer, dict):
        fields = [f"{k.replace('_', ' ')} = {v}" for k, v in sorted(answer.items())
                  if type(v) in (int, bool)]
        summary = " · ".join(fields) or None
        plain = summary or "Read the accepted fields below against the goal. " + goal["success"]
    elif isinstance(answer, list):
        plain = f"The answer has {len(answer):,} parts. " + goal["success"]
    else:
        title = "Yes" if answer is True else "No" if answer is False else str(answer)
        plain = f"The answer is {title}."
    # Only attribute a specific contribution if a reviewed premise is tied to it.
    for child in children:
        if child.get("status") == "solved" and encode(child.get("answer")) == encode(answer):
            plain += f" Supporting task {child['id']} independently checked this value."
            break
    return dict(title=title, summary=summary, eli5=plain,
                how="A program checked the answer against the rule for this question. "
                    "A separate reviewer then checked the result and accepted it.")


def blocks(result, directory):
    """Shared reading order. Keep the prediction and solution verdicts separate."""
    root = result["root"]
    attempt = root["attempts"][-1]
    goal = clean(root["goal"])
    review = clean(attempt["review"]["reason"])
    answer = clean(root["answer"])
    notes = explanation(root, directory)
    children = [result["problems"][k] for k in attempt["dependencies"]]
    brief = describe(goal, answer, children, directory)
    yield "section", ("executive", "Executive summary")
    yield "title", brief["title"]
    summary = notes.get("summary") or brief["summary"] or review
    yield "lead", summary
    if "metrics" in brief:
        yield "metrics", brief["metrics"]
    yield "label", "Research question"
    yield "text", goal["problem"]
    yield "label", "How it was reached"
    # A dependency can replace a failed design without removing it from the history.
    design = (root.get("designs") or [{}])[-1]
    if (root.get("origin") != "validator" or attempt.get("design") != fingerprint(design)
            or encode(design.get("contract")) != encode(attempt["contract"])):
        design = {}
    method = notes.get("method") or brief.get("method") or notes.get("explanation") or notes.get("algorithm")
    if not method and design.get("measure"):
        method = "MARR evaluated the validator's calculation on the supplied inputs. " + clean(design["measure"])
    if method:
        yield "text", method
    elif summary != review:
        yield "text", review
    else:
        source = {"input": "The problem supplied the check.", "validator": "The validator defined the check.",
                  "dependency": "A separate supporting task established the check."}
        yield "text", source.get(root.get("origin"), "The researcher proposed the check.") + \
                      " The answer passed the check and a separate review against this criterion."
        yield "text", goal["success"]
    yield "section", ("eli5", "ELI5 · In plain language")
    yield "text", notes.get("eli5", brief["eli5"])
    yield "text", brief["how"]
    if brief.get("chart"):
        yield "chart", brief["chart"]
    yield "section", ("answer", "The accepted answer")
    yield "text", clean(root["contract"]["format"])
    if root["answer"] != answer:
        yield "text", "The privacy filter has removed or masked fields in this view. Consult the local record."
    yield "code", answer_text(answer)
    yield "section", ("method", "Method and checks")
    if method or summary != review:
        yield "label", "Success criterion"
        yield "text", goal["success"]
    for item in root.get("hypotheses", []):
        outcome = item.get("outcome", "untested").replace("_", " ")
        yield "label", clean(f"Prediction · {item.get('timing', 'unspecified timing')} · {outcome}")
        yield "text", clean(item["hypothesis"])
        if "subject" not in item and item.get("test"):
            yield "text", clean(item["test"])
        if item.get("reason"):
            yield "text", clean(item["reason"])
    for key in root.get("dependency_order", sorted(root["dependencies"])):
        used = key in attempt["dependencies"]
        child = result["problems"][key]
        label = "Reviewed premise" if used else "Consultation"
        yield "label", clean(f"{label} {key} · {child['status'].replace('_', ' ')}")
        if used:
            yield "text", clean(child["attempts"][-1]["review"]["reason"])
            yield "code", child["attempts"][-1]["review"]["binding"]
        yield "text", clean(child["goal"]["problem"])
        yield "text", clean(child["reason"])
    for index, trial in enumerate(root["attempts"][:-1], 1):
        yield "label", f"Earlier attempt {index} · declined"
        yield "text", clean(trial.get("review", trial)["reason"])
    for field in ("observation", "reconstruction"):
        if field in notes:
            yield "label", field.capitalize()
            yield "text", notes[field]
    if method and summary != review:
        yield "label", "Verifier's finding"
        yield "text", review
    if "negative_control" in attempt:
        yield "label", "Control tests"
        yield "text", "The check rejected a deliberately altered answer."
        if "positive_passed" in attempt:
            status = "passed" if attempt["positive_passed"] else "failed"
            yield "text", f"An alternative answer {status} the check. " + clean(attempt["positive_reason"])
        if "no_alternative" in attempt:
            yield "text", clean(attempt["no_alternative"])
    if design or attempt.get("validation_scope") == "witness":
        yield "label", "Scope"
        if design:
            yield "text", clean(design["scope"])
        if attempt.get("validation_scope") == "witness":
            yield "text", "The review covers this answer. Reusing the check for other answers needs further validation."
    assumptions = inherited_assumptions(result)["R"]
    if assumptions:
        yield "label", "Assumptions, including supporting tasks"
        for statement in assumptions:
            yield "text", clean(statement)
    yield "label", "Evidence in the run archive"
    yield "text", f"Read tasks/REPORT.md for the decisions. Inspect {attempt['file']} before replay. " \
                  "The knowledge directory holds the evidence under its SHA-256 identifier. " \
                  "This summary describes the recorded review. It does not run the certificate."
    yield "code", (f"Run SHA-256     {result['digest']}\nProof SHA-256   {attempt['sha256']}\n"
                   f"Evidence        {root['candidate']['evidence']}")


def answer_text(answer):
    """Align small integer matrices. Preserve every value and keep large answers compact."""
    if isinstance(answer, list) and answer and isinstance(answer[0], list) and answer[0]:
        width = len(answer[0])
        if all(isinstance(row, list) and len(row) == width and all(type(n) is int for n in row)
               for row in answer):
            size = max(len(str(n)) for row in answer for n in row)
            return "[[" + "],\n [".join(", ".join(f"{n:{size}}" for n in row) for row in answer) + "]]"
    body = json.dumps(answer, ensure_ascii=False, sort_keys=True)
    if isinstance(answer, dict) and answer:
        chunks = [json.dumps({k: v}, ensure_ascii=False, sort_keys=True)[1:-1] for k, v in sorted(answer.items())]
        return "{\n  " + ",\n  ".join(chunks) + "\n}"
    return body


def web(content):
    css = Path(__file__).with_name("solution.css").read_text(encoding="utf-8")
    links = "".join(f'<a href="#{key}">{label}</a>' for key, label in
                    [("executive", "Executive"), ("eli5", "ELI5"), ("answer", "Answer"), ("method", "Method")])
    parts = ['<!doctype html><html lang="en"><meta charset="utf-8">'
             '<meta name="viewport" content="width=device-width,initial-scale=1">'
             '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; '
             'base-uri \'none\'; form-action \'none\'"><title>Solution · MARR</title>'
             f'<style>{css}</style><header><strong>MARR</strong><nav>{links}</nav>'
             '<a class="pdf" target="_blank" rel="noopener noreferrer" href="solution.pdf">Open PDF</a></header><main>']
    tags = {"title": "h1", "lead": "p", "text": "p", "label": "h3", "code": "pre"}
    for kind, value in content:
        if kind == "section":
            key, heading = value
            if key != "executive":
                parts.append("</section>")
            parts.append(f'<section id="{key}"><h2>{e(heading)}</h2>')
        elif kind == "metrics":
            parts.append('<dl>' + "".join(f'<div><dt>{e(k)}</dt><dd>{v:,}</dd></div>' for k, v in value) + '</dl>')
        elif kind == "chart":
            title, limit, rows = value
            parts.append(f'<figure><figcaption>{e(title)}</figcaption>')
            for label, amount in rows:
                parts.append(f'<div><span>{e(label)}</span><i><b style="width:{100*amount/limit:.3f}%"></b></i>'
                             f'<strong>{amount:,}</strong></div>')
            parts.append("</figure>")
        elif kind == "code" and value.startswith("[[") and "],\n [" in value:
            parts.append(f'<pre class="matrix" tabindex="0">{e(value)}</pre>')
        else:
            tag = tags[kind]
            parts.append(f'<{tag} class="{kind}">{e(value)}</{tag}>')
    return "".join(parts) + "</section></main></html>"


def render(result, filename, directory=None):
    """Rebuild on demand from a public record. Never serve an archive's HTML or PDF."""
    root = result["root"]
    require(filename in ("solution.pdf", "solution.html"), "Unknown presentation")
    require(result["status"] == root["status"] == "solved" and root == result["problems"]["R"]
            and result["digest"] == fingerprint({k: v for k, v in result.items() if k != "digest"}),
            "Expected an intact solved report")
    final = root["attempts"][-1]
    require(final["passed"] is True and final["review"]["accept"] is True
            and final["review"]["by"] == "verifier" and final["candidate"] == root["candidate"]
            and encode(final["candidate"]["answer"]) == encode(root["answer"]), "Missing acceptance")
    inquiry.inspect(root, result["problems"])
    content = blocks(result, directory)
    if filename == "solution.pdf":
        return pdf(content)
    return web(content).encode("utf-8", "xmlcharrefreplace")
