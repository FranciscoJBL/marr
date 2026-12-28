"""Explicit authority for a finite batch. Never extend a provider round automatically."""

import json
from pathlib import Path

from .config import config
from .kernel import require
from .study import Researchers


def read(path):
    from .wire import loads
    return loads(Path(path).read_text(encoding="utf-8"))


def options(command):
    source = command.add_mutually_exclusive_group(required=True)
    source.add_argument("--study", help="Directory of trusted local researcher and verifier programs")
    source.add_argument("--config", help="Private provider settings with per-run budget")
    command.add_argument("--total-tokens", type=int, help="Authorize the entire remote batch")
    command.add_argument("--out", required=True, type=Path, help="New campaign directory")


class Campaign:
    def __init__(self, args, count):
        require(count > 0, "Empty campaign")
        self.left = count
        self.programs = Researchers(args.study) if args.study else None
        self.settings = self.programs.settings() if self.programs else read(args.config)
        cfg = config(self.settings)
        require(cfg.get("web", {}).get("provider", "off") == "off", "Campaigns require retrieval off")
        self.limit = cfg["limits"]["max_tokens"]
        self.remaining = args.total_tokens
        if self.programs:
            require(self.remaining in (None, 0), "Local campaigns use zero model tokens")
        else:
            require(cfg["backend"] in ("chat", "plan") and self.limit > 0 and self.remaining is not None
                    and count * self.limit <= self.remaining, "Authorize all rounds with --total-tokens")
            require("percent" not in cfg.get("plan_budget", {}),
                    "A percentage allowance is scoped to one round. Use manual trials for this plan.")
        self.out = args.out
        self.out.mkdir(parents=True, exist_ok=False)

    def admit(self):
        require(self.left > 0 and (self.programs or self.remaining >= self.limit),
                "No budget for another complete round")
        self.left -= 1

    def settle(self, result):
        if not self.programs:
            usage = result["usage"]
            total = usage["total_tokens"]
            require(total is not None and not usage["unconfirmed_reservation"]
                    and all(c.get("measured") and c.get("total_tokens") for c in usage["calls"]),
                    "Unreconciled provider usage. Campaign stopped.")
            self.remaining -= total
            require(total <= self.limit and self.remaining >= 0, "Provider overrun. Campaign stopped.")
