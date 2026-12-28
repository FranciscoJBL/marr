"""Per-run usage ledger. Reserve and settle on the event loop, outside worker threads."""

from decimal import Decimal

from .config import Exhausted


def currency(amount):
    return format(amount.quantize(Decimal("0.000000000001")), "f") if amount else "0.00"


class Ledger:
    def __init__(self, cfg):
        self.limit = cfg["limits"]["max_tokens"]
        self.headroom = cfg["limits"].get("reserve_tokens", 0)
        self.plan = cfg["backend"] == "plan"
        self.prices = cfg["prices"]
        self.reserved = self.spent = self.uncertain = 0
        self.blocked = False
        self.calls = []

    @staticmethod
    def envelope(body):
        # Admission bound for byte-level tokenizers with a bounded message envelope.
        from .wire import packet
        prompt = len(packet(body).encode("utf-8")) + 256
        output = body["max_completion_tokens"]
        return prompt, output

    def available(self):
        return self.limit - self.headroom - self.spent - self.reserved

    def fit_output(self, body):
        """Use a smaller final completion when the full reservation would strand tokens."""
        prompt, output = self.envelope(body)
        room = self.available() - prompt
        if room <= 0:
            raise Exhausted("Token budget cannot cover the prompt and a reply", "token_admission")
        body["max_completion_tokens"] = min(output, room)

    def reserve(self, body):
        prompt, output = self.envelope(body)
        amount = prompt + output
        if self.blocked or amount > self.available():
            raise Exhausted("Token budget cannot cover another request", "token_admission")
        self.reserved += amount
        return prompt, output

    def settle(self, ticket, model, agent, usage):
        prompt_bound, output_bound = ticket
        self.reserved -= sum(ticket)
        row = {"agent": agent, "model": model, "reserved": sum(ticket)}
        self.calls.append(row)
        try:
            x, y = usage["prompt_tokens"], usage["completion_tokens"]
            details = usage.get("prompt_tokens_details") or {}
            cached = details.get("cached_tokens")
            writes = details.get("cache_write_tokens")
            reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
            total = usage.get("total_tokens", x + y)
            if not (all(type(n) is int and n >= 0 for n in (x, y, total)) and x + y == total
                    and all(n is None or type(n) is int and 0 <= n <= bound
                            for n, bound in ((cached, x), (writes, x), (reasoning, y)))):
                raise ValueError
        except (AttributeError, KeyError, ValueError, TypeError):
            self.blocked = True
            self.uncertain += sum(ticket)
            row.update(measured=False, cost_usd=None)
            return row
        self.spent += total
        # CLI wrappers add their own prompts and do not expose a hard output ceiling.
        exceeded = self.spent > self.limit if self.plan else (x > prompt_bound or y > output_bound)
        if exceeded:
            self.blocked = True
        cost = None
        if model in self.prices and (cached is not None or "cached" not in self.prices[model]):
            rates = {k: Decimal(str(v)) for k, v in self.prices[model].items()}
            hits = cached or 0
            cost = currency(((x - hits) * rates["input"] + hits * rates.get("cached", rates["input"])
                             + y * rates["output"]) / 1000000)
        row.update(measured=True, input_tokens=x, cached_tokens=cached, output_tokens=y,
                   uncached_input_tokens=x - cached if cached is not None else None,
                   cache_write_tokens=writes, reasoning_tokens=reasoning,
                   nonreasoning_output_tokens=y - reasoning if reasoning is not None else None,
                   total_tokens=total, cost_usd=cost)
        return row

    def summary(self):
        known = not self.uncertain
        priced = all(c["cost_usd"] is not None for c in self.calls)
        cost = currency(sum(Decimal(c["cost_usd"]) for c in self.calls)) if priced else None
        stats = {key: sum(c[key] for c in self.calls) if known and all(
                     c.get(key) is not None for c in self.calls) else None
                 for key in ("input_tokens", "cached_tokens", "uncached_input_tokens", "cache_write_tokens",
                             "output_tokens", "reasoning_tokens", "nonreasoning_output_tokens", "total_tokens")}
        return {**stats, "cost_usd": cost, "max_tokens": self.limit, "reserve_tokens": self.headroom, "api_calls": len(self.calls),
                "unconfirmed_reservation": self.uncertain, "known_tokens": self.spent,
                "blocked": self.blocked, "calls": self.calls}


def tickets(record):
    usage = record["usage"]
    return usage.get("local_calls", usage["calls"])


def measurements(record):
    """Reconcile one round for comparison and reflection. Unknown amounts use -1."""
    from .kernel import require
    usage, calls = record["usage"], tickets(record)
    remote = usage["calls"]
    plan = record["settings"]["backend"] == "plan"
    require(len(calls) == usage["subagents"], "Inconsistent decision count")
    require(usage["api_calls"] == (0 if plan else len(remote))
            and usage.get("plan_calls", 0) == (len(remote) if plan else 0)
            and not ("local_calls" in usage and (remote or plan)),
            "Inconsistent provider count")
    tokens = usage["total_tokens"]
    if (tokens is None or usage["unconfirmed_reservation"]
            or any(not c.get("measured") or type(c.get("total_tokens")) is not int
                   or c["total_tokens"] <= 0 for c in remote)):
        tokens = -1
    else:
        require(type(tokens) is int and tokens == sum(c["total_tokens"] for c in remote),
                "Inconsistent token total")
    searches = usage["web_searches"]
    require(type(searches) is int and searches >= 0, "Invalid search count")
    result = dict(decisions=len(calls), tokens=tokens, searches=searches)
    if "decision_bytes" in usage:
        size = usage["decision_bytes"]
        require(type(size) is int and all(type(c.get("decision_bytes")) is int and c["decision_bytes"] > 0
                                          for c in calls) and size == sum(c["decision_bytes"] for c in calls),
                "Inconsistent input size")
        result["decision_bytes"] = size
    return result
