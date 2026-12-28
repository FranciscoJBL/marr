"""Research a graph of problems. Only validated candidates reach a verifier."""

import asyncio
import copy
from pathlib import Path
import time

from . import archive, design, graph, inquiry
from .artifacts import Attachments
from .assurance import challenge
from .chat import BadResponse
from .checkpoints import Snapshots, writing
from .config import Exhausted, config, goal
from .coordination import Knowledge, fingerprint, obligation
from .decisions import check_proposal, check_spec, parse_candidate, text
from .delivery import page
from .evidence import Discovery
from .kernel import Invalid, encode, require
from .memory import selection
from .observe import Monitor, USAGE, clean
from .peers import Peers
from .proof import digest
from .recovery import restore
from .review import review, validate, withdraw
from .scheduler import schedule
from .rounds import Round


class RejectedContract(Invalid):
    """The candidate was retained before the proposed check failed."""


class Research:
    validation_first = True

    def __init__(self, settings=None, agents=None, output=None, progress=None, *,
                 resume=None, reuse=(), reuse_methods=(), regressions=(), dispute=(), memory=None, peer_hints=True,
                 checkpoints=False):
        self.checkpoints = checkpoints
        self.snapshots = None
        self.run_id = archive.run_id()
        self.cfg = config({} if settings is None else settings)
        self.round = Round(self.cfg, agents)
        self.agentic = self.round.remote or self.round.hosted
        self.validation_first = self.agentic and self.validation_first
        self.out = Path(output) if output else None
        self.monitor = Monitor(self.out, "research", self.cfg.get("trace", "full"))
        self.progress, self.resume = progress, resume
        self.web = Discovery(self.cfg.get("web", {}))
        self.peers = Peers()
        require(type(peer_hints) is bool, "Expected boolean peer_hints")
        self.peer_hints = peer_hints
        self.knowledge = Knowledge()
        self.knowledge.load(reuse, regressions, dispute, reuse_methods, pins=selection(memory))
        self.nodes, self.ids, self.blobs = {}, {}, {}
        self.events, self.previous = [], []
        self.attachments = Attachments()
        self.owners = {}
        self.started = None
        self.serial = 0
        self.seen = set()

    @property
    def number(self):
        return len(self.previous) + 1

    def emit(self, n, phase, message, **details):
        self.monitor.ms = int((time.monotonic() - self.started) * 1000)
        event = dict(seq=len(self.events)+1, ms=self.monitor.ms, round=self.number, node=n["id"],
                     phase=phase, message=message, **details)
        self.events.append(event)
        if self.progress:
            self.progress(copy.deepcopy(event))

    def publish(self, n):
        update = clean(dict(id=n["id"], parent=n["parents"][0] if n["parents"] else None,
            parents=n["parents"], depth=n["depth"], kind="formalization" if n["level"] else "task",
            problem=n["goal"]["problem"], success=n["goal"]["success"], phase=n["status"],
            status=n["status"], reason=n.get("reason"), references=n["references"],
            dependencies=list(n["dependencies"]), hypotheses=n["hypotheses"], attempts=len(n["attempts"]),
            history=n["history"], files=[a["name"] for a in n["artifacts"]],
            method_source=n.get("method_source", n.get("origin")), answer=n.get("answer"), validation=n.get("contract"), evidence=n.get("literature"),
            **({"design": design.brief(n)} if n.get("origin") == "validator" else {}),
            **({"retrieval_design": n["retrieval_design"]} if "retrieval_design" in n else {}),
            unverified_candidate=n.get("candidate") if n["status"] != "solved" else None,
            started=n["started"], **{k: n[k] for k in ("api", "subscription", "reuse") if k in n}))
        if self.monitor.nodes.get(n["id"]) != update:
            trials = [clean(dict(h, id=f"{n['id']}.H{i}", parent=n["id"], kind="hypothesis",
                                 number=i, phase="hypothesis", depth=n["depth"], started=n["started"],
                                 status=h.get("outcome", "untested")))
                      for i, h in enumerate(n["hypotheses"], 1)]
            self.monitor.publish(update, *trials)

    def remember(self, n, phase, reason):
        n["reason"] = reason
        n["history"].append(dict(phase=phase, reason=reason, round=self.number))
        self.emit(n, phase, reason)

    def add(self, spec, parent=None):
        return graph.add(self, spec, parent)

    def attach(self, parent, requests, *, obstacle=None):
        return graph.attach(self, parent, requests, obstacle=obstacle)

    def resource(self, key, offset, length=None):
        require(type(key) is str and type(offset) is int and offset >= 0, "Expected ID and integer byte offset")
        if key == "tree":
            raw = encode(archive.graph(self.nodes)).encode()
        elif key in self.nodes:
            raw = encode(self.nodes[key]).encode()
        else:
            require(key in self.blobs, "Unknown reference")
            raw = self.blobs[key]
        require(offset <= len(raw), "Offset past end")
        window = self.cfg["limits"]["evidence_bytes"]
        if length is None:
            # Leave room for the preceding page during long reads.
            length = window if len(raw) <= window else max(1, window//2)
        require(type(length) is int and length > 0, "Expected a positive byte length")
        return page(key, offset, len(raw), raw[offset:offset+min(length, window)])

    def evidence_view(self, candidate):
        key = candidate["evidence"]
        return dict(candidate, evidence_id=key, evidence={"read": key, "bytes": len(self.blobs[key])})

    def context(self, n, role):
        ctx = dict(goal=n["goal"], level=n["level"], id=n["id"])
        if n["level"]:
            ctx["target"] = n["target"]
            parent = self.nodes[n["parents"][0]]
            if not self.validation_first and "candidate" in parent:
                ctx["target_candidate"] = self.evidence_view(parent["candidate"])
        if self.round.remote:
            ctx["remaining_tokens"] = max(0, self.round.ledger.available())
        if "retrieval_design" in n and (role == "validator" or n["status"] == "literature"):
            ctx["retrieval_design"] = n["retrieval_design"]
        if role == "validator":
            # Only the inputs and work requested for design cross this boundary.
            ctx.update(stage="design", dependencies=[self.summary(self.nodes[k])
                       for k in n.get("design_dependencies", [])])
            if n.get("designs"):
                ctx["previous_test"] = design.brief(n)
            if n.get("gap"):
                ctx["gap"] = n["gap"]
            if self.web.provider != "off":
                ctx["web"] = self.web.context({"searches": [n["searches"][i] for i in n.get("design_searches", [])]})
            return {**ctx, **n.get("extra", {})}
        if self.validation_first and "contract" in n:
            ctx["committed"] = True
            if n["origin"] == "validator":
                ctx["design"] = design.brief(n)
        if "contract" in n:
            ctx["goal"] = {k: v for k, v in n["goal"].items() if k != "contract"}
            ctx["contract"] = n["contract"]
        if "candidate" in n:
            ctx["candidate"] = self.evidence_view(n["candidate"])
        ctx["dependencies"] = [self.summary(self.nodes[key]) for key in n["dependencies"]]
        if role == "verifier":
            if n["status"] == "assessing":
                ctx.update(phase="obstacle", obstacle=n["obstacle"], recent=n["history"][-3:])
            elif n["status"] == "literature":
                ctx.update(phase="literature", evidence=n["literature"])
            else:
                if self.agentic and n["id"] == "R":
                    ctx["require_control"] = True
                ctx.update(phase="validation", validation=n["attempts"][-1]["reason"],
                           artifacts=n["artifacts"], references=n["references"])
        else:
            if self.agentic:
                ctx["stage"] = "measure" if n["parents"] else "choose"
            ctx.update(references=n["references"], recent=n["history"][-3:])
            if n["parents"]:
                ctx["requests"] = [{"parent": k, "why": self.nodes[k]["dependencies"][n["id"]]["why"]}
                                   for k in n["parents"]]
            if n["hypotheses"]:
                ctx["hypothesis"] = n["hypotheses"][-1]
            if self.web.provider != "off":
                ctx["web"] = self.web.context(n)
        if n.get("disputes"):
            ctx["disputed_negatives"] = n["disputes"]
        if n.get("reuse"):
            ctx["reuse"] = n["reuse"]
        return {**ctx, **n.get("extra", {})}

    @staticmethod
    def summary(n):
        row = dict(id=n["id"], status=n["status"], problem=n["goal"]["problem"][:500],
                   reason=n.get("reason", "")[:500], references=n["references"])
        if "answer" in n:
            row["answer"] = {"read": n["id"]}
        return row

    def store(self, n, raw):
        key = digest(raw)
        self.blobs[key] = raw
        if key not in n["references"]:
            n["references"].append(key)
        return key

    def candidate(self, n, reply):
        c, evidence = parse_candidate(reply, self.blobs)
        if n["level"]:
            try:
                check_spec(c["answer"], n["level"] - 1)
                if self.agentic and n["level"] == 1:
                    check_proposal(c["answer"])
                require("answer_schema" not in c["answer"], "Set answer_schema on the target, not a calibration answer")
            except (ValueError, SyntaxError) as exc:
                raise Invalid(f"This dependency requires an executable contract in answer. {exc}") from exc
        c["evidence"] = self.store(n, encode(evidence).encode())
        for ref in c["refs"]:
            self.store(n, self.blobs[ref])
        n["candidate"] = c
        self.remember(n, "candidate", "Candidate retained for validation")

    def set_method(self, n, rule, origin="proposed"):
        if "contract" in n["goal"]:
            require(rule == n["goal"]["contract"], "Pinned contract cannot change")
            return
        if "contract" in n and rule == n["contract"]:
            return
        if "answer_schema" in n["goal"] and type(rule) is dict and "answer_schema" in rule:
            require(rule["answer_schema"] == n["goal"]["answer_schema"], "Cannot replace the problem answer_schema")
        check_spec(rule, n["level"])
        if self.agentic and not n["level"] and origin in ("validator", "proposed"):
            check_proposal(rule)
        n.update(contract=rule, origin=origin)
        if origin != "dependency":
            n.pop("method_source", None)

    def prepare(self, n):
        """Continue locally before requesting any more work."""
        if n["status"] != "investigating" or n.get("extra"):
            return
        inquiry.observe(self, n)
        if "contract" not in n:
            for key in n["dependencies"]:
                child = self.nodes[key]
                if child["level"] == n["level"]+1 and child["status"] == "solved" and not n.get("method_failed"):
                    self.set_method(n, child["answer"], "dependency")
                    n["method_source"] = key
                    break
        if "contract" not in n:
            return
        if "candidate" not in n and not n["attempts"]:
            key = obligation(n)
            if key in self.knowledge.questions and key not in n.get("withheld", []):
                n.setdefault("withheld", []).append(key)
                self.remember(n, "withheld", self.knowledge.questions[key])
            reused = self.knowledge.certificates.get(key)
            if reused:
                link, value = reused
                n.setdefault("author", "researcher-1")
                n["reuse"] = link
                evidence = self.knowledge.imported_evidence.get(key)
                if evidence:
                    n["candidate"], blobs = evidence
                    for raw in blobs.values():
                        self.store(n, raw)
                else:
                    self.candidate(n, dict(answer=value, evidence=link, assumptions=link["assumptions"]))
        if "candidate" in n and not n.get("needs_revision"):
            validate(self, n)

    async def process(self, n, role, reply, call, ctx):
        require(type(reply) is dict and len(encode(reply)) <= 512000,
                "Return one JSON object up to 512000 encoded bytes. Use references for large evidence.")
        if role == "validator":
            reply = design.decide(self, n, reply, call)
            if reply is None:
                return
        if self.validation_first and role == "researcher":
            require("contract" in n, "A validator must commit the test first")
            if "invalid_method" in reply:
                require(set(reply) == {"invalid_method"} and n["origin"] != "input",
                        "Report a gap separately. Input criteria stay pinned.")
                gap = text(reply["invalid_method"], "invalid_method")
                withdraw(self, n)
                self.remember(n, "method", gap)
                return
            if "contract" in reply:
                require(encode(reply["contract"]) == encode(n["contract"]), "Use the committed method without changing it")
                reply = {k: v for k, v in reply.items() if k != "contract"}
        if type(reply.get("test")) is dict:
            require(role == "researcher", "Only a researcher can propose a test")
            inquiry.propose(self, n, reply)
            return
        if "read" in reply:
            require(set(reply) <= {"read", "offset", "length", "note"}, "Request a resource by itself")
            key = reply["read"]
            if self.validation_first and (role == "validator" or n["level"]):
                allowed = n.get("design_dependencies", []) if role == "validator" else n["dependencies"]
                retry = ctx.get("rejected")
                own_repair = isinstance(retry, dict) and "read" in retry and key == retry["read"]
                require(key == "formats" or own_repair or key in allowed or
                        any(key in self.nodes[k]["references"] for k in allowed) or
                        (role != "validator" and key in n["references"]),
                        "Read only this phase's dependencies or formats")
            extra = {k: ctx[k] for k in ("note", "formats", "repair", "next_step") if k in ctx}
            if key == "formats":
                extra["formats"] = True
                for field in ("resource", "previous_resources"):
                    if field in ctx:
                        extra[field] = ctx[field]
            else:
                extra["resource"] = self.resource(key, reply.get("offset", 0), reply.get("length"))
                if "resource" in ctx:
                    extra["previous_resources"] = [ctx["resource"], *ctx.get("previous_resources", [])]
            if "note" in reply:
                extra["note"] = text(reply["note"], "note")
            n["extra"] = extra
            return
        if role == "verifier":
            require("need" not in reply, "Only the researcher can request dependencies")
            if n["status"] == "assessing":
                challenge(self, n, reply)
            else:
                review(self, n, reply)
            return
        if "search" in reply:
            query = text(reply["search"], "search")
            number = self.web.reserve(query)
            self.monitor.message(n["id"], "search", call, "web", query, call=call)
            data = await asyncio.to_thread(self.web.fetch, query, number)
            self.monitor.message(n["id"], "results", "web", call, data, call=call)
            if role == "validator":
                n.setdefault("design_searches", []).append(len(n.get("searches", [])))
            n.setdefault("searches", []).append(data)
            return
        if "known_solution" in reply:
            require(self.web.provider != "off", "Enable retrieval to establish a known result")
            results = ctx["web"]["results"] if role == "validator" else n.get("searches", [])
            record = self.web.assess(reply["known_solution"], results)
            if role == "validator":
                record["design"] = fingerprint(n["retrieval_design"])
            require(record["score"] == 2, record["reason"])
            n.update(status="literature", literature=record)
            return
        if "artifacts" in reply:
            batch = self.attachments.stage(call, reply["artifacts"])
            self.attachments.commit(n, batch)
            for data in batch[0].values():
                self.store(n, data)
        if "hypothesis" in reply:
            proposal = {"hypothesis": text(reply["hypothesis"], "hypothesis")}
            if "test" in reply:
                proposal["test"] = text(reply["test"], "test")
            if "check" in reply:
                proposal["check"] = inquiry.prediction(reply["check"])
            proposal["timing"] = "exploratory" if "answer" in reply or "candidate" in n else "prior"
            if not n["hypotheses"] or n["hypotheses"][-1] != proposal:
                n["hypotheses"].append(proposal)
        reason = None
        if "dead_end" in reply or reply.get("status") == "dead_end":
            reason = text(reply.get("dead_end", reply.get("reason")), "dead_end")
        # An explicit dependency scopes the dead end to the approach, even below the root.
        if reason and "need" not in reply:
            if self.agentic and n["id"] == "R":
                n.update(status="assessing", obstacle=reason)
                self.remember(n, "obstacle", reason)
            else:
                n["status"] = "dead_end"
                self.remember(n, "dead_end", reason)
            return
        if "evidence" in reply and "answer" not in reply and "candidate" in n:
            prior = n["candidate"]
            reply = {**{k: prior[k] for k in ("answer", "refs", "assumptions")}, **reply}
        if "answer" in reply:
            self.candidate(n, reply)
            n.pop("reuse", None)
        if "contract" in reply:
            try:
                self.set_method(n, reply["contract"])
            except (Invalid, SyntaxError, RecursionError) as exc:
                raise RejectedContract(str(exc)) from exc
        if "need" in reply:
            self.attach(n, reply["need"], obstacle=reason)
            if any(e.get("purpose") != "validation" for e in reply["need"]):
                n["needs_revision"] = True
            elif "contract" not in n:
                # A newly reviewed method can check the existing witness directly.
                n.pop("needs_revision", None)
            return
        if "answer" in reply or "contract" in reply:
            n.pop("needs_revision", None)
        else:
            require("hypothesis" in reply or "artifacts" in reply,
                    "Expected an answer, contract, dependency, evidence artifact or dead_end")
        if "candidate" in n and "contract" not in n:
            self.remember(n, "method", "Supply a check for the retained candidate or request validation as a dependency")

    def correction(self, n, error, decision=None):
        hints = {
            "String too long": "Witness strings allow 16384 characters each. Use a compact witness and refs for files.",
            "Certificate too large": "The certificate payload allows 512000 encoded bytes. Reduce the witness.",
            "Unsupported syntax: List": "No list literals in predicates. Iterate over data, answer or range instead.",
            "Too many predicate nodes": "Split the check into independently reviewed prerequisites or use a smaller witness.",
            "Contract too large": "Contracts allow 160000 encoded bytes.",
            "Missing or oversized predicate": "Supply a predicate between 1 and 8192 characters.",
        }
        reason = clean(hints.get(str(error), str(error)))[:500]
        n["extra"] = {"repair": reason}
        if type(decision) is dict:
            if isinstance(error, RejectedContract):
                decision = {k: decision[k] for k in ("contract", "need") if k in decision}
            try:
                raw = encode(decision).encode()
            except (ValueError, RecursionError):
                raw = b""
            if raw and len(raw) <= 512000:
                n["extra"]["rejected_id"] = self.store(n, raw)
        self.remember(n, "repair", reason)

    async def turn(self, n, owner):
        role = "verifier" if owner == "verifier" else "researcher"
        if self.validation_first and role == "researcher" and "contract" not in n:
            role, owner = "validator", "validator-" + owner.split("-")[-1]
        self.serial += 1
        call = f"{role}-{self.serial}"
        ctx = self.context(n, role)
        if self.peer_hints and role == "researcher" and not n.get("extra") and not n["level"]:
            hint = self.peers.suggest(n, self.nodes)
            if hint:
                ctx["peer"] = hint
        ticket = dict(agent=call, agent_id=owner, role=role, task=n["id"], decision=n["status"],
                      repair="repair" in ctx)

        def notify(kind, value):
            if kind == "request":
                if "peer" in ctx:
                    ticket["peer"] = ctx["peer"]["id"]
                self.monitor.owners[call] = owner
                self.monitor.message(n["id"], kind, "orchestrator", call, value, call=call,
                                     role=role, stage=ctx.get("stage") or ctx.get("phase"))
                self.emit(n, "agent", f"{owner} · {call}", **ticket)
            else:
                field = "subscription" if "provider" in value else "api"
                n.setdefault(field, []).append(value)
                self.emit(n, "usage", "Provider usage", **value)

        def complete(kind, body=None):
            usage = {k: ticket[k] for k in USAGE if k in ticket}
            self.monitor.message(n["id"], kind, call, "orchestrator", body, call=call, role=role, usage=usage)

        reply = None
        try:
            reply = await self.round.invoke(role, ctx, ticket, notify, blobs=self.blobs, nodes=self.nodes)
            if reply is not None:
                complete("reply", reply)
            if role == "researcher":
                n["author"] = owner
            pending = n.pop("extra", {})
            # Unmetered deterministic programs cannot be allowed to spin on unchanged work.
            if not self.agentic:
                state = fingerprint([n["id"], role, reply, ctx.get("candidate"), ctx.get("dependencies"),
                                     ctx.get("contract"), ctx.get("references"), ctx.get("resource"),
                                     ctx.get("next_step"), ctx.get("obstacle"),
                                     ctx.get("formats"), ctx.get("note"), ctx.get("previous_resources"), ctx.get("peer")])
                if state in self.seen:
                    raise Exhausted("Local program repeated the same decision without progress")
                self.seen.add(state)
            await self.process(n, role, reply, call, ctx)
            if "read" in reply and "rejected_id" in pending:
                n["extra"]["rejected_id"] = pending["rejected_id"]
        except Exhausted as exc:
            self.round.stop = str(exc)
        except (BadResponse, SyntaxError, RecursionError, ValueError) as exc:
            if not self.agentic and ctx.get("repair") == clean(str(exc))[:500]:
                self.round.stop = "Local program repeated an invalid response"
            # Retain a failed method for correction, without forwarding an attempted answer.
            if role == "validator":
                fields = design.FIELDS | {"contract", "measure"}
                reply = {k: v for k, v in reply.items() if k in fields} if isinstance(reply, dict) else None
            self.correction(n, exc, reply or None)
        except (RuntimeError, OSError, KeyError, IndexError, TypeError) as exc:
            self.round.stop = f"Provider error. {str(exc)[:300]}"
        finally:
            if reply is None and call in self.monitor.owners:
                complete("call_error")
        self.publish(n)

    async def run(self, problem):
        require(self.started is None, "Create a fresh Research instance for each round")
        source = goal(copy.deepcopy(problem))
        if "contract" in source:
            check_spec(source["contract"], 0)
        if self.out:
            self.out.mkdir(parents=True, exist_ok=False)
            for name in ("proofs", "tasks", "knowledge"):
                (self.out / name).mkdir()
        self.started = time.monotonic()
        self.monitor.start()
        with writing(self.out):
            return await self._dispatch(source)

    async def _dispatch(self, source):
        if self.out and self.checkpoints:
            self.snapshots = Snapshots(self.out)
        if self.resume:
            restore(self, source)
        else:
            self.add(dict(goal=source, level=0))
        root = self.nodes["R"]
        limits = self.cfg["limits"]
        if not self.agentic and limits["max_agents"] < 2:
            self.round.stop = "Two independent agents are required"
        await schedule(self, root, limits)
        result = archive.record(self)
        if self.out:
            archive.write(result, self.out, self.blobs)
        if self.snapshots:
            self.snapshots.close()
        self.monitor.finish(result)
        return result
