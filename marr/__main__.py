import argparse
import asyncio
import json
import sys
import subprocess
from datetime import datetime
from pathlib import Path
from . import __version__
from .config import Exhausted
from .onboarding import ask, configure, install_skill, resource
from .engine import Research
from .memory import catalog
from .watch import announce, watch
from .study import Census, Researchers
from .paper import manuscript, pull_request
from .replay import checked_findings, pin, replay


def read(path):
    from .wire import loads
    return loads(Path(path).read_text(encoding="utf-8"))


def live(url, local):
    print(f"Live monitor · {url}", file=sys.stderr, flush=True)
    if url != local:
        print(f"Offline monitor · {local}", file=sys.stderr, flush=True)


def pages(engine):
    view = engine.monitor.view
    links = {"monitor": str(view.path), "live": view.url}
    if engine.monitor.tree["status"] == "solved":
        for ext in ("html", "pdf"):
            path = engine.out / f"solution.{ext}"
            if path.is_file():
                links[f"solution_{ext}"] = str(path)
    return links


def main():
    token = announce.set(live)
    try:
        return cli()
    finally:
        announce.reset(token)


def cli():
    parser = argparse.ArgumentParser(prog="marr", description="Multi-Agent Recursive Research with executable certificates")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(required=True, dest="command")
    from .campaign import options
    benchmark = sub.add_parser("benchmark", help="Compare direct, reviewed, cold and warm research")
    benchmark.add_argument("cases", nargs="+", help="JSON files with a goal and separate scoring oracle")
    benchmark.add_argument("--repeat", type=int, default=1)
    options(benchmark)
    experiment = sub.add_parser("experiment", help="Run matched trials for one replayed prediction")
    experiment.add_argument("runs", nargs="+", help="Selected discovery archives")
    experiment.add_argument("--history", type=Path, required=True, help="Private experiment journal")
    experiment.add_argument("--id", help="Explicitly select or revisit a design")
    experiment.add_argument("--pairs", type=int, default=1, help="Number of fresh control/trial pairs")
    options(experiment)
    reflection = sub.add_parser("reflect", help="Derive testable coordination hypotheses from replayed runs")
    reflection.add_argument("runs", nargs="+", metavar="RESULTS")
    reflection.add_argument("--test", nargs=2, metavar=("CONTROL", "TRIAL"),
                            help="Evaluate the predictions on two fresh archives")
    reflection.add_argument("--history", help="Recheck this experiment journal and rank proposals")
    reflection.add_argument("--record", action="store_true", help="Append one tested design to --history")
    reflection.add_argument("--id", help="Design ID to record when several proposals are present")
    reflection.add_argument("--out", help="New JSON file for the proposals and any paired results")
    lean = sub.add_parser("lean", help="Export a replayed natural_fold proof for external Lean checking")
    lean.add_argument("problem")
    lean.add_argument("directory")
    lean.add_argument("--out", required=True)
    viewer = sub.add_parser("watch", help="Watch live events on a private loopback URL or Codex Cloud preview")
    viewer.add_argument("directory", help="Run output directory. It may not exist yet.")
    viewer.add_argument("--port", type=int, default=0, help="Local port, selected automatically by default")
    viewer.add_argument("--preview", action="store_true",
                        help="Bind the authenticated Codex Cloud preview port from CODEX_PREVIEW_HOST")
    demo = sub.add_parser("demo", help="Test a census hypothesis and replay the result offline")
    demo.add_argument("--out", help="New output directory")
    demo.add_argument("--quiet", action="store_true")
    skill = sub.add_parser("skill", help="Install the shared instructions into a workspace")
    skill.add_argument("--install", required=True, metavar="DIRECTORY")
    quota = sub.add_parser("quota", help="Read account limits without starting a model turn")
    quota.add_argument("provider", choices=["codex", "claude"])
    quota.add_argument("--capture", action="store_true", help="Read Claude Code status line JSON from stdin")
    run = sub.add_parser("run", help="Investigate a question from JSON or plain language")
    source = run.add_mutually_exclusive_group()
    source.add_argument("problem", nargs="?")
    source.add_argument("--goal", help="Problem in plain language")
    run.add_argument("--data-file", type=Path, help="Attach JSON data from an explicit local file. Saves an expanded problem for replay.")
    run.add_argument("--reserve-tokens", type=int, help="Withhold this many tokens from plan admission for the last call in flight.")
    run.add_argument("--success", help="What would count as success?")
    run.add_argument("--config", help="Private provider configuration")
    run.add_argument("--provider", choices=["codex", "claude"], help="Use your local CLI subscription")
    budget = run.add_mutually_exclusive_group()
    budget.add_argument("--plan-percent", type=float, help="Run allowance in observed percentage points")
    budget.add_argument("--tokens-only", action="store_true", help="Use token-only accounting (default)")
    run.add_argument("--max-tokens", type=int, help="Shared token budget")

    study = sub.add_parser("study", help="Run trusted research programs in a supplied directory")
    study.add_argument("directory")
    study.add_argument("--study-seconds", type=int, help="Trusted local program deadline in seconds. Zero disables the deadline.")
    host = sub.add_parser("handoff", help="Exchange decisions with isolated workers managed by the host")
    host.add_argument("problem", help="Problem JSON. Host manages authorization and worker costs")
    host.add_argument("--wait-seconds", type=int, help="Optional handoff transport timeout in seconds")
    for command in (run, study, host):
        command.add_argument("--brief", action="store_true", help="Return only the checked outcome and accounting")
        command.add_argument("--no-checkpoints", action="store_true",
                             help="Disable private recovery generations during this round")
        command.add_argument("--reopen", metavar="ID", action="append", default=[],
                             help="With --resume, retry a blocked dependency and reassess its ancestors. Repeat for more.")
        command.add_argument("--resume", metavar="RESULTS", help="Continue saved work with a freshly authorized round")
        if command is study:
            command.add_argument("--max-agents", type=int, help="Offline program identities")
        command.add_argument("--evidence-bytes", type=int, help="Evidence window per decision in source bytes")
        command.add_argument("--attachment-bytes", type=int, help="Decoded attachment bytes allowed across the archive")
        command.add_argument("--attachment-directory", help="Directory of authorized local files named by SHA-256")
        command.add_argument("--max-parallel", type=int, help="Maximum parallel work")
        command.add_argument("--web-config", help="Opt into a web search policy from a JSON file")
        command.add_argument("--trace", choices=("full", "metadata"), help="Record traffic locally, optionally omit bodies")
        command.add_argument("--no-peer-hints", action="store_true",
                             help="Disable suggestions while keeping explicit ID links available")
        command.add_argument("--memory", metavar="FILE", help="Replay a local selection of exact witnesses")
        command.add_argument("--reuse", action="append", default=[], metavar="RESULTS",
                             help="Recheck exact matching witnesses, including completed work in partial archives")
        command.add_argument("--reuse-methods", action="append", default=[], metavar="RESULTS",
                             help="Reconsider reviewed validation methods for matching targets")
        command.add_argument("--regressions-from", action="append", default=[], metavar="JSON",
                             help="Import an inspected regressions.json file")
        command.add_argument("--dispute", action="append", default=[], metavar="ID",
                             help="Request fresh independent judgment if this imported negative passes")
        command.add_argument("--out", help="New output directory")
        command.add_argument("--quiet", action="store_true")
    paper = sub.add_parser("paper", help="Assemble a reviewed narrative and verified evidence")
    paper.add_argument("directory")
    paper.add_argument("--out", help="New Markdown file. Defaults to standard output")
    pr = sub.add_parser("pr", help="Render a GitHub PR body without publishing")
    pr.add_argument("directory")
    pr.add_argument("--repo", required=True, help="GitHub owner/repo containing the submitted revision")
    pr.add_argument("--revision", help="Full Git commit SHA. Defaults to HEAD")
    compare = sub.add_parser("compare", help="Run an offline study of two recorded investigations")
    compare.add_argument("before")
    compare.add_argument("after")
    compare.add_argument("--out", required=True, help="New result directory for the comparison")
    audit = sub.add_parser("audit", help="Recheck a run and explain its outcome and spending")
    audit.add_argument("directory")
    memory = sub.add_parser("memory", help="Inspect selected archives for disagreements and pin them for reuse")
    memory.add_argument("archives", nargs="+", metavar="RESULTS")
    memory.add_argument("--out", help="New selection file above all chosen runs")
    findings = sub.add_parser("findings", help="Recheck and list completed work, even in an unfinished run")
    findings.add_argument("directory")
    for cmd in (findings, audit, memory, paper, pr):
        cmd.add_argument("--attachment-bytes", type=int, help="Local attachment allowance for inspection")
    for mode, desc in [("replay", "Recheck certificates"), ("pin", "Export contract for review")]:
        cmd = sub.add_parser(mode, help=desc)
        cmd.add_argument("problem")
        cmd.add_argument("directory")
        cmd.add_argument("--attachment-bytes", type=int, help="Local attachment allowance for inspection")
        if mode == "pin":
            cmd.add_argument("destination")
    args = parser.parse_args(None if len(sys.argv) > 1 else ["--help"])
    try:
        if args.command == "compare":
            from .comparison import compare
            print(json.dumps(compare(args.before, args.after, Path(args.out)), indent=2))
            return 0
        if args.command == "audit":
            from .outcome import audit
            print(json.dumps(audit(args.directory, attachment_bytes=args.attachment_bytes), indent=2))
            return 0
        if args.command == "memory":
            print(json.dumps(catalog(args.archives, args.out, attachment_bytes=args.attachment_bytes), indent=2))
            return 0
        if args.command == "findings":
            result, inventory = checked_findings(args.directory, attachment_bytes=args.attachment_bytes)
            print(json.dumps({"root_status": result["status"], **inventory}, indent=2, ensure_ascii=False))
            return 0
        if args.command == "experiment":
            from .trials import experiment as run_experiment
            print(json.dumps(run_experiment(args), indent=2))
            return 0
        if args.command == "lean":
            from .formal import export
            print(json.dumps(export(read(args.problem), args.directory, args.out), indent=2))
            return 0
        if args.command == "benchmark":
            from .benchmark import benchmark as run_benchmark
            print(json.dumps(run_benchmark(args), indent=2))
            return 0
        if args.command == "reflect":
            from .reflection import reflect
            from .experiments import annotate, history, record
            if args.record and not (args.test and args.history):
                parser.error("--record needs --history and --test")
            if args.out and Path(args.out).exists():
                raise FileExistsError(args.out)
            report = (record(args.history, args.runs, args.test, args.id) if args.record
                      else reflect(args.runs, args.test))
            if args.history:
                annotate(report, history(args.history))
            body = json.dumps(report, indent=2) + "\n"
            if args.out:
                with Path(args.out).open("x", encoding="utf-8") as stream:
                    stream.write(body)
            print(body, end="")
            return 0
        if args.command == "skill":
            print(json.dumps(install_skill(args.install), indent=2))
            return 0
        if args.command == "quota":
            from .quota import claude_path, save_claude, snapshot
            import time
            if args.capture:
                if args.provider != "claude":
                    parser.error("--capture expects Claude Code status line input")
                windows = save_claude(json.load(sys.stdin), claude_path(), time.time())
                print(" · ".join(f"{k} {v['percent']}%" for k, v in windows.items()) or "Quota unavailable")
            else:
                windows = snapshot(args.provider)
                if not windows or any(v["reset"] <= time.time() for v in windows.values()):
                    raise RuntimeError("Missing or expired quota")
                print(json.dumps(windows, indent=2))
            return 0
        if args.command == "demo":
            directory = resource("census")
            problem = read(directory / "problem.json")
            programs = Census(directory)
            out = Path(args.out or datetime.now().strftime("runs/census-%Y%m%d-%H%M%S-%f"))
            engine = Research(programs.settings(), agents=programs, output=out)
            result = asyncio.run(engine.run(problem))
            if result["status"] != "solved":
                raise RuntimeError(result["root"]["reason"])
            answer = replay(problem, out)["answer"]
            trial = result["root"]["hypotheses"][0]
            claims = {"hypothesis": trial["outcome"]}
            names = [problem["data"]["names"][i] for i in answer["rank"][:2]]
            (out / "problem.json").write_text(json.dumps(problem, ensure_ascii=False, indent=2), encoding="utf-8")
            if sys.stdout.isatty() and not args.quiet:
                print(f"MARR · Verified and replayed\n\n{problem['problem']}\n"
                      f"Hypothesis · {trial['hypothesis']}\n"
                      f"Prediction · {claims['hypothesis'].replace('_', ' ')}\n"
                      f"{' and '.join(names)} exceed half by {answer['margin']:,} people.\n"
                      f"{result['usage']['subagents']} local roles · 0 model calls\n\n"
                      f"Report    {out.resolve() / 'report.html'}\n"
                      f"Monitor   {engine.monitor.view.url}")
                if "solution_pdf" in pages(engine):
                    print(f"Solution  {out.resolve() / 'solution.pdf'}")
            else:
                print(json.dumps({"status": "solved", "replayed": True, "study": problem["problem"],
                                  "hypothesis": trial["hypothesis"], "test": trial["test"], "claims": claims,
                                  "leading_pair": names, "margin_above_half": answer["margin"],
                                  "usage": result["usage"], "report": str(out / "report.html"),
                                  **pages(engine)}, ensure_ascii=False, indent=2))
            if not args.quiet:
                print("Next, use marr run for your own goal or marr --help for all commands.",
                      file=sys.stderr)
            return 0
        if args.command == "watch":
            watch(args.directory, args.port, preview=args.preview)
            return 0
        if args.command == "pr":
            revision = args.revision or subprocess.check_output(
                ["git", "-C", args.directory, "rev-parse", "HEAD"], text=True).strip()
            body = pull_request(args.directory, args.repo, revision, attachment_bytes=args.attachment_bytes)
            sys.stdout.buffer.write(body.encode("utf-8"))
            return 0
        if args.command == "paper":
            body = manuscript(args.directory, attachment_bytes=args.attachment_bytes)
            if args.out:
                with Path(args.out).open("x", encoding="utf-8") as out:
                    out.write(body)
            else:
                sys.stdout.buffer.write(body.encode("utf-8"))
            return 0
        local = args.command == "study"
        if args.command == "run" and args.resume and args.problem is None and args.goal is None:
            from .checkpoints import source as resume_source
            problem = read(resume_source(args.resume) / "report.json")["root"]["goal"]
        elif args.command == "run" and args.problem is None:
            problem = {"problem": args.goal or ask("What question should MARR investigate?", "--goal"),
                       "success": args.success or ask("What would count as success?", "--success")}
        else:
            if args.command == "run" and args.success is not None:
                parser.error("Use --success with --goal, not a problem file")
            problem = read(Path(args.directory) / "problem.json" if local else args.problem)
        if args.command == "run" and args.data_file is not None:
            if args.resume or not isinstance(problem, dict) or "data" in problem:
                parser.error("--data-file requires a new question without inline data")
            problem = dict(problem, data=read(args.data_file))
        if args.command == "replay":
            summary = replay(problem, args.directory, attachment_bytes=args.attachment_bytes)
        elif args.command == "pin":
            pin(problem, args.directory, args.destination, attachment_bytes=args.attachment_bytes)
            summary = {"exported": args.destination, "notice": "Review this contract before using it as a criterion."}
        else:
            out = Path(args.out or datetime.now().strftime("runs/%Y%m%d-%H%M%S-%f"))
            programs = Researchers(args.directory) if local else None
            if args.command == "handoff":
                from .handoff import Handoff
                if not args.out or (args.wait_seconds is not None and args.wait_seconds <= 0) or args.web_config:
                    parser.error("Handoff requires --out and retrieval off. If set, --wait-seconds must be positive")
                programs = Handoff(out, args.wait_seconds)
            settings = programs.settings() if programs else configure(args, read(args.config) if args.config else {})
            if local and args.study_seconds is not None:
                settings["limits"]["study_seconds"] = args.study_seconds or None
            if args.web_config:
                settings["web"] = read(args.web_config)
            if args.trace:
                settings["trace"] = args.trace
            if args.attachment_directory is not None:
                settings["attachment_directory"] = args.attachment_directory
            for key in ("max_agents", "max_parallel", "evidence_bytes", "attachment_bytes"):
                if getattr(args, key, None) is not None:
                    settings.setdefault("limits", {})[key] = getattr(args, key)

            def log(e):
                print(f"[{e['node']}] {e['phase']} · {e['message']}", file=sys.stderr, flush=True)

            source = args.resume
            reopen = args.reopen
            if reopen and not source:
                parser.error("--reopen needs --resume and the ID of a blocked dependency")
            if source and not (Path(source) / "report.json").exists():
                print("Resuming an interrupted dispatch. Pending work may repeat. "
                      "Reconcile any previous provider charges separately.", file=sys.stderr)
            while True:
                if settings.get("backend") == "plan":
                    reserve = settings["limits"].get("reserve_tokens", 0)
                    print(f"Plan usage is reported after the call. A call may exceed the balance. "
                          f"Admission reserve: {reserve} tokens.", file=sys.stderr)
                engine = Research(settings, agents=programs, output=out, progress=None if args.quiet else log,
                                  checkpoints=not args.no_checkpoints, resume=source, reopen=reopen,
                                  reuse=args.reuse, reuse_methods=args.reuse_methods,
                                  regressions=args.regressions_from, dispute=args.dispute, memory=args.memory,
                                  peer_hints=not args.no_peer_hints)
                report = asyncio.run(engine.run(problem))
                if args.command == "run" and (args.problem is None or args.data_file is not None):
                    (out / "problem.json").write_text(json.dumps(problem, ensure_ascii=False, indent=2), encoding="utf-8")
                if (programs or report["status"] != "paused" or args.quiet or not sys.stdin.isatty()
                        or report.get("stop_codes") != ["token_admission"]
                        or report["usage"]["unconfirmed_reservation"]):
                    break
                print(f'Paused · {report["root"]["reason"]} · {out / "report.html"}', file=sys.stderr)
                print(f'Authorize a new round with the same providers {engine.cfg["models"]} '
                      f'and a fresh allowance under {settings.get("plan_budget", "API billing")}? '
                      'Enter additional tokens or press Enter to stay paused.', file=sys.stderr)
                more = sys.stdin.readline().strip()
                if not more or more == "0":
                    break
                if not more.isdecimal() or int(more) <= 0:
                    raise ValueError("Invalid token allowance. Round remains paused.")
                settings["limits"]["max_tokens"] = int(more)
                source, out = out, out.with_name(out.name + "-next")
                reopen = []
            from .outcome import audit
            receipt = audit(out, problem, attachment_bytes=engine.attachments.limit)
            summary = {"execution": receipt, "mode": report["mode"], "status": report["status"], "reason": report["root"]["reason"],
                       "answer": report["root"].get("answer"), "usage": report["usage"],
                       "round": report["round"], "basis": report["root"].get("origin"),
                       "hypotheses": report["root"]["hypotheses"], "graph": str(out / "graph.json"),
                       "findings": str(out / "findings.json"), "regressions": str(out / "regressions.json"),
                       "tree": str(out / "tree.json"),
                       "report": str(out / "report.html"), "tasks": str(out / "tasks/REPORT.md")}
            from .reflection import propose
            experiments = propose([report])
            if experiments:
                summary["experiments"] = experiments
            if report["status"] != "solved" and "candidate" in report["root"]:
                summary["unverified_candidate"] = report["root"]["candidate"]
            if report["status"] in ("paused", "dead_end"):
                summary["resume"] = f"Supply --resume {out} with a new output directory and explicit round budget."
            if args.command == "run" and (args.problem is None or args.data_file is not None):
                summary["problem"] = str(out / "problem.json")
            if args.brief:
                summary = receipt
            summary.update(pages(engine))
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return {"solved": 0, "known": 2, "dead_end": 3, "paused": 5, "verified": 0, "conditional": 2}.get(summary.get("status"), 0)
    except (Exhausted, OSError, subprocess.CalledProcessError, ValueError, RuntimeError, KeyError, TypeError, AttributeError, IndexError, SyntaxError, RecursionError) as exc:
        print(f"Error · {exc}", file=sys.stderr)
        return 6


if __name__ == "__main__":
    raise SystemExit(main())
