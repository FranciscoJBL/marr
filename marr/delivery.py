"""Fit decision evidence to the working window and the actual provider envelope."""

import base64

from .wire import loads, packet


def page(key, offset, size, part):
    info = dict(id=key, offset=offset, size=size, next_offset=offset+len(part))
    try:
        return dict(info, text=part.decode())
    except UnicodeDecodeError:
        return dict(info, base64=base64.b64encode(part).decode())


def unpack(item):
    return item["text"].encode() if "text" in item else base64.b64decode(item["base64"], validate=True)


def compact(ctx, fits, store, priority):
    """Page only material already visible in this role's projection."""
    if not store or fits():
        return
    group = dict(requests="requests", dependencies="answers", artifacts="evidence",
                 references="evidence", definitions="scope")
    optional = ("exploratory_results", "recent", "observations", "continuity", "alternatives", "specifications",
                "references", "artifacts", "requests", "definitions", "dependencies")
    fields = [(ctx, k) for k in optional if k in ctx]
    if "results" in ctx.get("web", {}):
        fields.append((ctx["web"], "results"))
    options = [(record, k, packet(record[k]).encode()) for record, k in fields]
    for record, key, raw in sorted(options, key=lambda p: (priority == group.get(p[1], ""), -len(p[2]))):
        pointer = store(raw)
        if len(packet(pointer).encode()) < len(raw):
            record[key] = pointer
            if fits():
                break


def deliver(ctx, blobs, nodes, window, fits, store=None):
    """Prefer the explicit request, its recent context, the failed field, then useful witnesses.

    The window counts source bytes. The admission check also includes JSON escaping,
    instructions, provider metadata and output. Leave a reference when an object cannot fit.
    """
    peer = ctx.pop("peer", None)
    history = ctx.pop("previous_resources", [])
    rejected = ctx.pop("rejected_id", None)
    if rejected:
        ctx["rejected"] = {"read": rejected, "bytes": len(blobs[rejected])}
    current = ctx.get("resource")
    priority = ctx.get("priority")
    if current:
        part = unpack(current)[:window]
        # A whole code point can cost less than one byte wrapped in base64.
        first = part[:4].decode("utf-8", "ignore")[:1].encode()
        minimum = len(first) if first and part.startswith(first) else 1
        ctx["resource"] = page(current["id"], current["offset"], current["size"], part[:minimum])
        if minimum > 1 and not fits():
            ctx["resource"] = page(current["id"], current["offset"], current["size"], part[:1])
            if fits():
                minimum = 1
    compact(ctx, fits, store, priority)
    if current:
        def take(length):
            ctx["resource"] = page(current["id"], current["offset"], current["size"], part[:length])

        take(len(part))
        if not fits() and len(part) > 1:
            # Keep progress possible even for one byte or a split UTF-8 sequence.
            low, high = minimum, len(part)
            while high > low + 1:
                mid = (low + high) // 2
                # Compare like encodings whenever a split character ends the prefix.
                try:
                    part[:mid].decode()
                except UnicodeDecodeError as exc:
                    if exc.reason == "unexpected end of data" and exc.start > low:
                        mid = exc.start
                take(mid)
                if fits():
                    low = mid
                else:
                    high = mid
            take(low)
        window -= len(unpack(ctx["resource"]))
        # A checkpoint from the original v1 reader may contain only a pending tail.
        start = current["offset"]
        if "next_offset" not in current and 0 < start <= window and current["id"] in blobs:
            raw = blobs[current["id"]]
            history = [page(current["id"], 0, len(raw), raw[:start])]
        for item in history:
            size = len(unpack(item))
            if not size or size > window or item == ctx["resource"]:
                continue
            previous = ctx.setdefault("previous_resources", [])
            previous.append(item)
            if not fits():
                previous.pop()
                break
            window -= size
        if not ctx.get("previous_resources"):
            ctx.pop("previous_resources", None)

    def include(record, field, value, size):
        nonlocal window
        if size > window:
            return
        pointer = record.get(field)
        record[field] = value
        if fits():
            window -= size
        elif pointer is None:
            del record[field]
        else:
            record[field] = pointer

    # Explicit reads already provide the requested data. Never send a second copy.
    reading = {item["id"] for item in ctx.get("previous_resources", [])}
    if current:
        reading.add(current["id"])
    rows = ctx["dependencies"] if isinstance(ctx["dependencies"], list) else []

    def evidence():
        if rejected and rejected not in reading and len(blobs[rejected]) <= window:
            include(ctx, "rejected", loads(blobs[rejected]), len(blobs[rejected]))
        for field in ("candidate", "target_candidate"):
            if field in ctx:
                record = ctx[field]
                key = record["evidence_id"]
                raw = blobs[key]
                if key not in reading and len(raw) <= window:
                    include(record, "evidence", loads(raw), len(raw))

    def answers():
        for row in rows:
            if "answer" in row and row["id"] not in reading:
                value = nodes[row["id"]]["answer"]
                include(row, "answer", value, len(packet(value).encode()))

    def optional(row, field, value):
        raw = packet(value).encode()
        include(row, field, value, len(raw))
        if store and field not in row:
            include(row, field, store(raw), 0)

    def scope():
        for row in rows:
            node = nodes[row["id"]]
            if node.get("status") == "solved" and row["id"] not in reading:
                optional(row, "scope", dict(success=node["goal"]["success"],
                                             assumptions=node["candidate"]["assumptions"]))

    def requests():
        # A shared child may have been requested first by the candidate's author.
        if (ctx.get("stage") != "design" and "phase" not in ctx and ctx.get("id") in nodes
                and ctx["id"] not in reading):
            for row in rows:
                why = nodes[ctx["id"]]["dependencies"][row["id"]]["why"]
                include(row, "why", why, len(why.encode()))
                if store and "why" not in row:
                    include(row, "why", store(packet(why).encode()), 0)

    groups = dict(evidence=evidence, answers=answers, scope=scope, requests=requests)
    for key in sorted(groups, key=lambda k: k != priority):
        groups[key]()
    if peer:
        include(ctx, "peer", peer, len(packet(peer).encode()))
