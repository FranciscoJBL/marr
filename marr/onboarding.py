"""Resolve a first run without guessing who pays or silently selecting a remote provider."""

from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
import sys

from .kernel import require

PACKAGE = Path(__file__).resolve().parent


def resource(name):
    installed = PACKAGE / "assets/census-coverage" if name == "census" else PACKAGE / name
    if installed.is_dir():
        return installed
    return PACKAGE.parent / {"census": "problems/census-coverage", "agent_skill": ".agents/skills/marr"}[name]


# Only the unmodified, previously shipped instructions may be upgraded in place.
PRIOR_SKILLS = {
    "b9ebed4e78e4542013322b47a3f14724cab0280dabf26e0546e9e8e763efec8f",
    "14430538ec8f0993d677004746c2b4c0183ea47dfc1558e45518a4ab83e0dbd2",
    "45397108b995b5b48305b97b21c69f399a9b1763f9193b126a7134a95d33e4c0",
    "2de6f17bb0ce1d6112d8eed91edc1f67ea4c9a25fc75d1e61b0541ac2687c52c",
}


def install_skill(root):
    text = (resource("agent_skill") / "SKILL.md").read_bytes()
    files, upgrades = [], {}
    for kind in (".agents", ".claude"):
        path = Path(root) / kind / "skills/marr/SKILL.md"
        require(not any(p.is_symlink() for p in (path, *list(path.parents)[:3])),
                "Refusing to write through a skill symlink")
        if path.exists():
            require(path.is_file(), f"Expected skill file at {path}")
            before = path.read_bytes()
            if before != text:
                require(sha256(before.replace(b"\r\n", b"\n")).hexdigest() in PRIOR_SKILLS,
                        f"Existing skill differs at {path}")
                upgrades[path] = before
        files.append(path)
    for path in files:
        if path in upgrades:
            with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
                tmp.write(text)
            staged = Path(tmp.name)
            try:
                require(not path.is_symlink() and path.read_bytes() == upgrades[path], "Skill changed during install")
                staged.replace(path)
            finally:
                staged.unlink(missing_ok=True)
        elif not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as out:
                out.write(text)
    return {"workspace_skills": [str(p) for p in files]}


def ask(label, flag):
    require(sys.stdin.isatty(), f"Missing {flag}. Non-interactive runs require an explicit value.")
    print(label, file=sys.stderr, end=" ", flush=True)
    try:
        text = input().strip()
    except EOFError:
        text = ""
    require(text, "Cancelled before dispatch")
    return text


def configure(args, supplied):
    cfg = supplied.copy()
    require(cfg.get("mode", "research") == "research", "Only research runs are supported")
    require(not (args.provider and args.config), "Choose --provider or --config")
    if not args.config:
        provider = args.provider or ask("Which subscription should receive this task? (codex/claude)", "--provider")
        require(provider in ("codex", "claude"), "Choose codex or claude")
        cfg = {"backend": "plan", "models": [provider], "trace": "metadata"}
    limits = cfg.setdefault("limits", {}).copy()
    cfg["limits"] = limits
    if args.max_tokens is not None:
        limits["max_tokens"] = args.max_tokens
    if getattr(args, "reserve_tokens", None) is not None:
        limits["reserve_tokens"] = args.reserve_tokens
    if cfg.get("backend") == "plan":
        if args.plan_percent is not None:
            require("plan_budget" not in cfg, "Choose a plan budget in one place")
            cfg["plan_budget"] = {"percent": args.plan_percent}
        if args.tokens_only:
            require("plan_budget" not in cfg, "Cannot override a configured plan budget")
            cfg["plan_budget"] = {"tokens_only": True}
        cfg.setdefault("plan_budget", {"tokens_only": True})
    else:
        require(args.plan_percent is None and not args.tokens_only, "Subscription flags need a plan provider")
    if cfg.get("backend") in ("plan", "chat") and "max_tokens" not in limits:
        limits["max_tokens"] = int(ask("Maximum tokens for this round?", "--max-tokens"))
    return cfg
