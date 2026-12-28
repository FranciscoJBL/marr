"""A round owns spending authority. The problem graph outlives the round."""

import asyncio
from copy import deepcopy

from .chat import Chat
from .config import Exhausted
from .delivery import deliver
from .decisions import guidance
from .kernel import encode, require
from .handoff import Handoff
from .meter import Ledger
from .plans import Plan


class Round:
    def __init__(self, cfg, agents):
        self.cfg = cfg
        self.hosted = isinstance(agents, Handoff)
        if self.hosted:
            require(cfg["backend"] == "custom" and cfg["limits"]["max_parallel"] == 1
                    and cfg["limits"]["max_tokens"] == 0, "Handoffs require serial, host-managed work")
        elif agents is None:
            require(cfg["backend"] in ("plan", "chat"), "Select a provider or supply local programs")
            agents = Plan(cfg) if cfg["backend"] == "plan" else Chat(cfg)
        else:
            require(cfg["backend"] == "custom" and getattr(agents, "offline", False) is True,
                    "Custom research programs must declare offline = True. Use a native provider for metered work.")
        self.agents = agents
        self.remote = isinstance(agents, (Chat, Plan))
        self.ledger = Ledger(cfg)
        self.calls = []
        self.stop = None
        self.settled = asyncio.Event()

    def usage(self):
        stats = self.ledger.summary()
        if isinstance(self.agents, Plan):
            self.agents.summary(stats)
        repairs = [c for c in self.calls if c["repair"]]
        stats["decision_bytes"] = sum(c["decision_bytes"] for c in self.calls)
        stats.update(agents=len({c["agent_id"] for c in self.calls}), subagents=len(self.calls),
                     repairs=len(repairs), repair_tokens=None if self.ledger.uncertain else
                     sum(c.get("total_tokens", 0) for c in repairs))
        if self.remote:
            for field in ("instruction_chars", "context_chars"):
                stats[field] = sum(c[field] for c in self.calls)
        else:
            stats["local_calls"] = self.calls
        if self.hosted:
            for key in stats:
                if key.endswith("_tokens") or key == "cost_usd":
                    stats[key] = None
            stats["host_decisions"] = sum(c["replied"] for c in self.calls)
        return stats

    async def invoke(self, role, ctx, ticket, notify, *, blobs, nodes):
        """Serialize admission and settlement on the event loop. Never discard paid output."""
        client, ledger = self.agents, self.ledger
        model = self.cfg["roles"][role]
        plan = isinstance(client, Plan)
        if self.stop:
            raise Exhausted(self.stop)
        if plan:
            client.budget.check()
            if ledger.blocked or ledger.available() <= 0:
                raise Exhausted("No remaining token allowance")
            await asyncio.to_thread(client.admit, model)
            if client.budget.limit is not None:
                ctx["plan_points"] = round(client.budget.limit - client.budget.spent(), 8)

        def fits():
            if not self.remote:
                return True
            prompt, output = ledger.envelope(client.prepare(role, model, ctx))
            return prompt + (output if ledger.reserved else 1) <= ledger.available()

        # Held reservations are temporary. Retry the full delivery after settlement
        # instead of pausing a funded round or losing a page to a temporary shortage.
        original = deepcopy(ctx) if ledger.reserved else None
        while True:
            deliver(ctx, blobs, nodes, self.cfg["limits"]["evidence_bytes"], fits)
            if not ledger.reserved or fits():
                break
            self.settled.clear()
            await self.settled.wait()
            if self.stop:
                raise Exhausted(self.stop)
            ctx.clear()
            ctx.update(deepcopy(original), remaining_tokens=ledger.available())
        if self.remote:
            body = client.prepare(role, model, ctx)
            ledger.fit_output(body)
            reservation = ledger.reserve(body)
            ticket.update(instruction_chars=len(body["messages"][0]["content"]),
                          context_chars=len(body["messages"][1]["content"]))
            ticket["decision_bytes"] = sum(len(m["content"].encode()) for m in body["messages"])
        else:
            # Measure equivalent protocol inputs even when a local adapter uses fewer fields.
            ticket["decision_bytes"] = len(guidance(role, ctx).encode()) + len(encode(ctx))
        ticket["replied"] = False
        self.calls.append(ticket)
        page = ctx.get("resource")
        if (role == "verifier" and page and "candidate" in ctx
                and page["id"] == ctx["candidate"]["evidence_id"]):
            ticket["witness_bytes"] = page["size"]
        notify("request", ctx)
        if not self.remote:
            reply = await asyncio.to_thread(client.ask, role, model, deepcopy(ctx))
            ticket["replied"] = isinstance(reply, dict)
            return reply
        envelope = {}
        try:
            envelope = await asyncio.to_thread(client.send, body)
            reply = client.parse(envelope)
            ticket["replied"] = True
            return reply
        finally:
            self.settled.set()
            row = ledger.settle(reservation, model, ticket["agent"], envelope.get("usage"))
            row.update(ticket)
            if plan:
                try:
                    await asyncio.to_thread(client.settle, row, envelope, ticket["task"])
                except Exhausted as exc:
                    self.stop = str(exc)
                self.stop = self.stop or client.budget.block
            if not row["measured"] or row.get("total_tokens") == 0:
                ledger.blocked = True
                self.stop = "Unreconciled or zero provider usage. Check the account before continuing."
            elif ledger.blocked or ledger.spent >= ledger.limit:
                ledger.blocked = True
                self.stop = self.stop or f"Token guard reached ({ledger.spent} / {ledger.limit})"
            ticket.update(row)
            notify("usage", row)
