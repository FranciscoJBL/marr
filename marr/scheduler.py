"""Dispatch ready problems under the round's concurrency and spending constraints."""

import asyncio

from . import archive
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
                pending = [k for k in n["dependencies"] if engine.nodes[k]["status"] not in archive.TERMINAL]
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
            slots = limits["max_parallel"] if engine.agentic else limits["max_agents"] - 1
            pool = {i for i in range(1, slots + 1) if f"researcher-{i}" not in occupied}

            def priority(node):
                # A parent one result away buys one decision of priority. Age breaks ties.
                key = node["id"]
                return node["status"] == "investigating", since[key] - releases.get(key, 0), since[key]

            for n in sorted(ready, key=priority):
                if len(active) >= limits["max_parallel"]:
                    break
                key = n["id"]
                if n["status"] in ("verifying", "literature", "assessing"):
                    owner = "verifier"
                    if owner in occupied:
                        continue
                else:
                    if not pool:
                        continue
                    slot = engine.owners.get(key)
                    if slot is None:
                        slot = engine.owners[key] = min(pool)
                    if slot not in pool:
                        continue
                    pool.remove(slot)
                    owner = f"researcher-{slot}"
                occupied.add(owner)
                del since[key]
                active[asyncio.create_task(engine.turn(n, owner))] = (key, owner)
            require(active, "No reachable problem")
            if engine.snapshots:
                engine.snapshots.publish(engine, [key for key, _ in active.values()])
            done, _ = await asyncio.wait(active, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                del active[task]
                task.result()
    finally:
        if active:
            engine.round.stop = engine.round.stop or "Dispatch interrupted"
            await asyncio.gather(*active, return_exceptions=True)
