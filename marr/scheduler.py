"""Dispatch ready problems under the round's concurrency and spending constraints."""

import asyncio

from . import archive, inquiry
from .kernel import Invalid, require


async def schedule(engine, root, limits):
    """Refill free slots on completion. A stop closes admission, not work already paid for."""
    active, since = {}, {}
    try:
        while root["status"] not in archive.TERMINAL:
            if engine.round.stop and active:
                await asyncio.gather(*active)
                active.clear()
            busy = {key for key, owner in active.values()}
            ready, releases = [], {}
            for key, n in engine.nodes.items():
                if key in busy or n["status"] in archive.TERMINAL:
                    continue
                if n.get("awaiting_definition"):
                    continue
                if n.get("questions"):
                    since.setdefault(key, engine.serial)
                    ready.append(n)
                    continue
                pending = [k for k, edge in n["dependencies"].items()
                           if not edge.get("optional") and engine.nodes[k]["status"] not in archive.TERMINAL]
                if len(pending) == 1:
                    child = pending[0]
                    releases[child] = releases.get(child, 0) + 1
                if pending:
                    continue
                try:
                    engine.prepare(n)
                except (Invalid, SyntaxError, TypeError, RecursionError, ValueError) as exc:
                    engine.correction(n, exc)
                engine.publish(n)
                since.setdefault(key, engine.serial)
                ready.append(n)
            if engine.round.stop:
                for n in engine.nodes.values():
                    if n["status"] not in archive.TERMINAL:
                        n.update(next=n["status"], status="paused")
                        engine.remember(n, "pause", engine.round.stop)
                        engine.publish(n)
                return
            occupied = {owner for key, owner in active.values()}
            slots = limits["max_parallel"]
            known = {call["agent_id"] for call in engine.round.calls}

            def priority(node):
                # A parent one result away buys one decision of priority. Age breaks ties.
                key = node["id"]
                return node["status"] == "investigating", since[key] - releases.get(key, 0), since[key]

            for n in sorted(ready, key=priority):
                if len(active) >= limits["max_parallel"]:
                    break
                key = n["id"]
                if n["status"] in ("verifying", "literature", "assessing"):
                    choices = ["verifier", *(f"verifier-{i}" for i in range(2, slots + 1))]
                else:
                    choices = [f"researcher-{i}" for i in range(1, slots + 1)]
                # Keep an offline identity available on each side of the review boundary.
                owner = next((name for name in choices if name not in occupied and
                              (engine.agentic or len(known | {name, "researcher-1", "verifier"})
                               <= limits["max_agents"])), None)
                if not owner:
                    continue
                occupied.add(owner)
                known.add(owner)
                del since[key]
                active[asyncio.create_task(engine.turn(n, owner))] = (key, owner)
            require(active, "No reachable problem")
            if engine.snapshots:
                engine.snapshots.publish(engine, [key for key, _ in active.values()])
            done, _ = await asyncio.wait(active, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                del active[task]
                task.result()
        # The answer did not need all optional branches. Settle admitted work
        # without buying another turn, and preserve the remaining work for inspection.
        if active:
            await asyncio.gather(*active)
            active.clear()
        for n in engine.nodes.values():
            inquiry.observe(engine, n)
            if n["status"] not in archive.TERMINAL:
                n.update(next=n["status"], status="paused")
                engine.remember(n, "pause", "Root finished before this consultation")
                engine.publish(n)
    finally:
        if active:
            engine.round.stop = engine.round.stop or "Dispatch interrupted"
            await asyncio.gather(*active, return_exceptions=True)
