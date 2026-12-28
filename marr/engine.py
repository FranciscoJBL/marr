"""Research a graph of problems. Only validated candidates reach a verifier."""

import asyncio
import copy
from collections import ChainMap
from pathlib import Path
import time

from .wire import loads
from . import archive, design, graph, inquiry
from .artifacts import Attachments
from .assurance import challenge
from .chat import BadResponse
from .checkpoints import Snapshots, writing
from .config import Exhausted, config, goal
from .coordination import Knowledge, fingerprint, hex_id, obligation
from .decisions import check_proposal, check_spec, parse_candidate, text
from .delivery import page
from .evidence import Discovery
from .kernel import Invalid, encode, require
from .memory import selection
from .observe import Monitor, PRIVATE, USAGE, atomic, clean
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
                 checkpoints=False, reopen=()):
        self.checkpoints = checkpoints
        self.snapshots = None
        self.run_id = archive.run_id()
        self.cfg = config({} if settings is None else settings)
        self.round = Round(self.cfg, agents)
        if self.round.hosted:
            self.round.agents.response_bytes = self.cfg["limits"]["response_bytes"]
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
        self.knowledge.load(reuse, regressions, dispute, reuse_methods, pins=selection(memory),
                            attachment_bytes=self.cfg["limits"]["attachment_bytes"])
        self.nodes, self.ids, self.blobs = {}, {}, {}
        self.events, self.previous = [], []
        self.attachments = Attachments(self.cfg["limits"]["attachment_bytes"], self.cfg.get("attachment_directory"))
        self.repairs = {}
        require(type(reopen) in (list, tuple) and all(type(k) is str for k in reopen)
                and (not reopen or resume), "Reopen named dependencies on resume")
        self.reopen = reopen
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
            pending_candidate="candidate" in n and n["status"] != "solved",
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

    def restricted(self, n, role):
        return (role == "validator" or (self.validation_first and n["level"])
                or n.get("blind") or n.get("isolated"))

    def authorized(self, n, role, key):
        """Read and citation share the same boundary. Knowing a digest grants nothing."""
        if not self.restricted(n, role):
            return True
        design_phase = role == "validator"
        allowed = n.get("design_dependencies", []) if design_phase else n["dependencies"]
        return (key in allowed or any(key in self.nodes[k]["references"] for k in allowed)
                or (not design_phase and (key == n["id"] or key in n["references"])))

    def resource(self, key, offset, length=None, *, n=None, role=None):
        require(type(key) is str and type(offset) is int and offset >= 0, "Expected ID and integer byte offset")
        restricted = n is not None and self.restricted(n, role)
        if key.startswith("spec:") and n is not None:
            parent = key[5:]
            require(parent in n["parents"], "Read only a requester's public specification")
            goal = self.nodes[parent]["goal"]
            raw = encode({k: goal[k] for k in ("problem", "success", "answer_schema", "contract") if k in goal}).encode()
        elif key == "history" and n is not None:
            require(role == "researcher", "Read only the investigator's own history")
            raw = encode({"history": n["history"], "hypotheses": n["hypotheses"]}).encode()
        elif key == "tree":
            if restricted:
                require(n.get("blind") and role != "validator", "Read only this phase's dependencies or formats")
                raw = encode({k: {"problem": self.nodes[k]["goal"]["problem"], "status": self.nodes[k]["status"]}
                              for k in (n["id"], *n["dependencies"])}).encode()
            else:
                raw = encode(archive.graph(self.nodes)).encode()
        else:
            require(not restricted or self.authorized(n, role, key), "Read only this phase's dependencies or formats")
            if key in self.nodes:
                raw = encode({k: v for k, v in self.nodes[key].items() if k != "extra"}).encode()
            else:
                require(key in self.blobs, "Unknown reference")
                raw = self.blobs[key]
        return self.slice(key, raw, offset, length)

    def slice(self, key, raw, offset, length):
        require(type(offset) is int and 0 <= offset <= len(raw), "Offset past end")
        window = self.cfg["limits"]["evidence_bytes"]
        if length is None:
            length = window
        require(type(length) is int and length > 0, "Expected a positive byte length")
        return page(key, offset, len(raw), raw[offset:offset+min(length, window)])

    def read(self, n, role, reply, ctx):
        require(set(reply) <= {"read", "offset", "length", "note", "priority"}, "Request a resource by itself")
        key = reply["read"]
        require(type(key) is str, "Expected a resource ID")
        extra = {k: ctx[k] for k in ("note", "formats", "repair", "next_step") if k in ctx}
        if "priority" in reply:
            require(reply["priority"] in ("answers", "scope", "evidence", "requests"), "Unknown read priority")
            extra["priority"] = reply["priority"]
        offset, length = reply.get("offset", 0), reply.get("length")
        if key == "formats":
            require("offset" not in reply and "length" not in reply, "Formats do not use byte ranges")
            extra["formats"] = True
        elif key.startswith("context:"):
            extra["resource"] = self.round.context_page(n["id"], role, key, offset, length)
        elif key in self.repairs:
            require(self.repairs[key][:2] == (n["id"], role), "Read only this role's own repair")
            # Public checkpoints contain the cursor, never the private draft.
            self.slice(key, self.repairs[key][2], offset, length)
            extra["private_page"] = [key, offset, length]
        else:
            extra["resource"] = self.resource(key, offset, length, n=n, role=role)
        if "resource" in ctx and ctx["resource"].get("id") not in self.repairs:
            if key == "formats":
                extra["resource"] = ctx["resource"]
                if "previous_resources" in ctx:
                    extra["previous_resources"] = ctx["previous_resources"]
            else:
                extra["previous_resources"] = [ctx["resource"], *ctx.get("previous_resources", [])]
        if "note" in reply:
            extra["note"] = text(reply["note"], "note")
        n["extra"] = dict(extra, read_role=role)

    def clarify(self, n, role, reply, ctx):
        """A requester may point out a definition, never inject an answer into design."""
        if "question" in ctx:
            require(set(reply) == {"definition"}, "Point to a definition in the public specification")
            quote = text(reply["definition"], "definition")
            require(any(quote in n["goal"][k] for k in ("problem", "success")),
                    "Quote exactly from the public problem or success criterion")
            question = n["questions"].pop(0)
            child = self.nodes[question["child"]]
            child.pop("awaiting_definition")
            child.setdefault("definitions", []).append(dict(parent=n["id"], definition=quote))
            self.remember(n, "definition", "Clarified public specification for " + child["id"])
            return
        request = reply["clarify"]
        require(set(reply) == {"clarify"} and role != "verifier" and type(request) is dict
                and set(request) == {"parent", "question"} and request["parent"] in n["parents"],
                "Ask one requester for a definition with parent and question")
        parent = self.nodes[request["parent"]]
        require(parent["status"] == "investigating" and not parent["dependencies"][n["id"]].get("optional"),
                "Use the public specification when the requester is not waiting")
        question = text(request["question"], "question")
        if self.validation_first and "contract" not in parent:
            # Do not forward arbitrary child prose into a waiting blind design.
            require(question in ("problem", "success", "answer_schema", "contract") or
                    any(question in goal[field] for goal in (parent["goal"], n["goal"])
                        for field in ("problem", "success")),
                    "For a blind designer identify a public field or quote the problem or success criterion")
        parent.setdefault("questions", []).append(dict(child=n["id"], question=question))
        n["awaiting_definition"] = parent["id"]
        self.remember(n, "definition", "Requested clarification from " + parent["id"])

    def evidence_view(self, candidate):
        key = candidate["evidence"]
        return dict(candidate, evidence_id=key, evidence={"read": key, "bytes": len(self.blobs[key])})

    def context(self, n, role):
        ctx = dict(goal=n["goal"], level=n["level"], id=n["id"])
        if n["parents"]:
            ctx["specifications"] = {k: {"read": "spec:" + k} for k in n["parents"]}
        if n.get("definitions"):
            ctx["definitions"] = n["definitions"]
        if n.get("questions"):
            ctx["question"] = n["questions"][0]
        if "blind" in n:
            ctx["measurement"] = "blind" if n["blind"] else "open"
        extra = n.get("extra", {}).copy()
        if extra.pop("read_role", role) != role or extra.get("repair_role", role) != role:
            extra = {}
        if "private_page" in extra:
            key, offset, length = extra.pop("private_page")
            if key in self.repairs and self.repairs[key][:2] == (n["id"], role):
                extra["resource"] = self.slice(key, self.repairs[key][2], offset, length)
        if n["level"]:
            ctx["target"] = n["target"]
            parent = self.nodes[n["parents"][0]]
            if not self.validation_first and "candidate" in parent:
                ctx["target_candidate"] = self.evidence_view(parent["candidate"])
        if self.round.remote:
            ctx["remaining_tokens"] = max(0, self.round.ledger.available())
        if "retrieval_design" in n and (role == "validator" or n["status"] == "literature"):
            ctx["retrieval_design"] = n["retrieval_design"]
        if role == "validator" and "exploratory_design" in n:
            ctx["exploratory_design"] = n["exploratory_design"]
            ctx["exploratory_results"] = [n["searches"][i] for i in n.get("exploratory_searches", [])]
        if role == "validator":
            # Only the inputs and work requested for design cross this boundary.
            ctx.update(stage="design", dependencies=[self.summary(self.nodes[k])
                       for k in n.get("design_dependencies", [])])
            if n.get("designs"):
                ctx["previous_test"] = design.brief(n)
            if n.get("missing_property"):
                ctx["missing_property"] = n["missing_property"]
            if n.get("gap"):
                ctx["gap"] = n["gap"]
            if self.web.provider != "off":
                ctx["web"] = self.web.context({"searches": [n["searches"][i] for i in n.get("design_searches", [])]})
            return {**ctx, **extra}
        if self.validation_first and "contract" in n:
            ctx["committed"] = True
            if n["origin"] == "validator":
                ctx["design"] = design.brief(n)
        if "contract" in n:
            ctx["goal"] = {k: v for k, v in n["goal"].items() if k != "contract"}
            ctx.update(contract=n["contract"], origin=n["origin"])
            if n["origin"] == "import":
                ctx["imported_method"] = n["imported_method"]
        if "candidate" in n:
            ctx["candidate"] = self.evidence_view(n["candidate"])
            window = self.cfg["limits"]["evidence_bytes"]
            if len(self.blobs[n["candidate"]["evidence"]]) > window:
                ctx["evidence_bytes"] = window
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
                           premises=n["attempts"][-1]["dependencies"],
                           artifacts=n["artifacts"], references=n["references"])
        else:
            if self.agentic:
                ctx["stage"] = "measure" if n["parents"] else "choose"
            ctx.update(references=n["references"], recent=n["history"][-3:])
            if n.get("objections"):
                ctx["objections"] = n["objections"]
            if "missing_check" in n:
                ctx["missing_check"] = n["missing_check"]
            if n["attempts"] and not n["attempts"][-1]["passed"] and "diagnostic" in n["attempts"][-1]:
                ctx["diagnostic"] = n["attempts"][-1]["diagnostic"]
            ctx["artifact_budget"] = self.attachments.budget()
            options = self.knowledge.options(n)
            if options:
                ctx["alternatives"] = options
            if n.get("continuity"):
                ctx["continuity"] = n["continuity"]
            if "observations" in n:
                ctx["observations"] = [h for h in n["hypotheses"] if h.get("subject") in n["observations"]]
            if n["parents"]:
                ctx["requests"] = []
                for k in n["parents"]:
                    edge = self.nodes[k]["dependencies"][n["id"]]
                    details = {f: edge[f] for f in ("why", "obstacle", "reasons", "obstacles") if f in edge}
                    if n.get("blind"):
                        details = {"why": "Measure this prerequisite independently. Either result informs the parent."}
                    ctx["requests"].append(dict(parent=k, **details))
            if n["hypotheses"]:
                ctx["hypothesis"] = n["hypotheses"][-1]
            if self.web.provider != "off":
                ctx["web"] = self.web.context(n)
        if n.get("disputes"):
            ctx["disputed_negatives"] = n["disputes"]
        if n.get("reuse"):
            ctx["reuse"] = n["reuse"]
        return {**ctx, **extra}

    @staticmethod
    def summary(n):
        row = dict(id=n["id"], status=n["status"], problem=n["goal"]["problem"],
                   reason=n.get("reason", ""), references=n["references"])
        if "answer" in n:
            row["answer"] = {"read": n["id"]}
        return row

    def store(self, n, raw):
        key = digest(raw)
        self.blobs[key] = raw
        if key not in n["references"]:
            n["references"].append(key)
        return key

    def parse(self, n, reply, staged):
        refs = reply.get("refs", [])
        require(type(refs) is list and all(type(ref) is str and
                (ref in staged or self.authorized(n, "researcher", ref)) for ref in refs),
                "Cite only references this role may read")
        c, evidence = parse_candidate(reply, ChainMap(staged, self.blobs))
        if n["level"]:
            try:
                check_spec(c["answer"], n["level"] - 1)
                if self.agentic and n["level"] == 1:
                    check_proposal(c["answer"])
                require("answer_schema" not in c["answer"], "Set answer_schema on the target, not a calibration answer")
            except (ValueError, SyntaxError) as exc:
                raise Invalid(f"This dependency requires an executable contract in answer. {exc}") from exc
        return c, encode(evidence).encode()

    def candidate(self, n, reply, *, parsed=None):
        c, evidence = parsed or self.parse(n, reply, {})
        c["evidence"] = self.store(n, evidence)
        for ref in c["refs"]:
            self.store(n, self.blobs[ref])
        n["candidate"] = c
        self.remember(n, "candidate", "Candidate retained for validation")

    def import_witness(self, n, reused, evidence):
        link, value = reused
        n.setdefault("author", "researcher-1")
        if evidence:
            candidate, blobs = evidence
            # Knowledge.load replayed and selected these exact evidence blobs.
            for raw in blobs.values():
                self.store(n, raw)
            n["candidate"] = dict(candidate)
        else:
            self.candidate(n, dict(answer=value, evidence=link, assumptions=link["assumptions"]))
        n["reuse"] = link
        n.pop("needs_revision", None)

    @staticmethod
    def method_scope(n, c, reply):
        if n.get("origin") != "import":
            require("method_assumptions" not in reply and "method_reason" not in reply,
                    "Only assess assumptions of an imported method")
            return
        source = n["imported_method"]
        terms = source["assumptions"]
        applicable = reply.get("method_assumptions", terms)
        require(type(applicable) is list and all(t in terms for t in applicable),
                "Select applicable assumptions from the imported method")
        decision = dict(source=source, applies=applicable)
        if set(applicable) != set(terms) or "method_reason" in reply:
            decision["reason"] = text(reply.get("method_reason"), "method_reason")
        c["method_assessment"] = decision
        c["assumptions"] = list(dict.fromkeys([*c["assumptions"], *applicable]))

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
                if (child["level"] == n["level"] + 1 and not n["dependencies"][key].get("optional")
                        and child["status"] == "solved"
                        and fingerprint(child["answer"]) not in n.get("failed_methods", [])):
                    self.set_method(n, child["answer"], "dependency")
                    n["method_source"] = key
                    if n.pop("retry_witness", False):
                        n.pop("needs_revision", None)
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
                self.import_witness(n, reused, self.knowledge.imported_evidence.get(key))
        if "candidate" in n and not n.get("needs_revision"):
            assessment = n["candidate"].get("method_assessment", {})
            if n.get("origin") == "import" and assessment.get("source") != n["imported_method"]:
                n["candidate"] = dict(n["candidate"])
                self.method_scope(n, n["candidate"], {})
            validate(self, n)

    def objection(self, n, report):
        """Pass only declared field names and a finite diagnostic category to a blind designer."""
        gap = {}
        if type(report) is dict:
            require(set(report) <= {"reason", "property", "fields"} and
                    report.get("property") in ("units", "bounds", "coverage", "consistency", "shape", "cost"),
                    "Identify the missing property and supply a reason")
            fields = report.get("fields", [])
            schema = n["goal"].get("answer_schema", n["contract"].get("answer_schema"))
            names = set(schema) if type(schema) is dict else set()
            if type(schema) is dict and schema.get("$type") == "object":
                names = set(schema["required"]) | set(schema["optional"])
            elif type(schema) is dict and schema.get("$type") == "variant":
                names = {schema["tag"]} | {k for case in schema["cases"].values() for k in case}
            require(type(fields) is list and all(type(f) is str and f in names for f in fields),
                    "Use only declared answer fields")
            gap = dict(property=report["property"], fields=fields)
            report = report.get("reason")
        reason = text(report, "invalid_method")
        if n["origin"] == "input":
            n.setdefault("objections", []).append(dict(gap, reason=reason))
            self.remember(n, "objection", reason)
            return
        withdraw(self, n)
        if gap:
            n["missing_property"] = gap
        else:
            n.pop("missing_property", None)
        self.remember(n, "method", reason)

    async def process(self, n, role, reply, call, ctx):
        require(type(reply) is dict and all(type(k) is str for k in reply), "Return one JSON object")
        try:
            encode(reply)
        except (ValueError, RecursionError, TypeError) as exc:
            raise Invalid("Only JSON values are permitted") from exc
        if "read" in reply:
            return self.read(n, role, reply, ctx)
        if "question" in ctx or "clarify" in reply:
            return self.clarify(n, role, reply, ctx)
        if role == "validator":
            if "search" in reply and self.web.provider != "off":
                # Preflight the request without spending a search or installing a bad design.
                copy.copy(self.web).reserve(reply["search"])
            reply = design.decide(self, n, reply, call)
            if "contract" in n:
                n.pop("missing_property", None)
            if reply is None:
                return
        if role == "verifier":
            return self.verdict(n, reply)
        require(role in ("researcher", "validator"), "Unknown research role")
        if self.validation_first and role == "researcher":
            require("contract" in n, "A validator must commit the test first")
            if "contract" in reply:
                require(encode(reply["contract"]) == encode(n["contract"]), "Use the committed method without changing it")
                reply = {k: v for k, v in reply.items() if k != "contract"}
        if "invalid_method" in reply:
            require(set(reply) == {"invalid_method"} and "contract" in n, "Report a method objection separately")
            return self.objection(n, reply["invalid_method"])
        if "reuse" in reply:
            require(set(reply) == {"reuse"}, "Select an offered witness separately")
            return self.import_witness(n, *self.knowledge.choose(n, reply["reuse"]))
        if type(reply.get("test")) is dict or "predictions" in reply:
            require(role == "researcher", "Only a researcher can propose a test")
            return inquiry.propose(self, n, reply)
        if "search" in reply:
            exploratory = role == "validator" and reply.get("exploratory") is True
            require(set(reply) == ({"search", "exploratory"} if exploratory else {"search"}),
                    "Search separately from other actions")
            query = reply["search"]
            number = self.web.reserve(query)
            self.monitor.message(n["id"], "search", call, "web", query, call=call)
            data = await asyncio.to_thread(self.web.fetch, query, number)
            self.monitor.message(n["id"], "results", "web", call, data, call=call)
            if role == "validator":
                group = "exploratory_searches" if exploratory else "design_searches"
                n.setdefault(group, []).append(len(n.get("searches", [])))
            n.setdefault("searches", []).append(data)
            return
        if "known_solution" in reply:
            require(set(reply) == {"known_solution"}, "Submit a known solution separately")
            require(self.web.provider != "off", "Enable retrieval to establish a known result")
            searches = n.get("searches", [])
            allowed = n.get("design_searches", []) if role == "validator" else range(len(searches))
            results = [searches[i] for i in allowed if i not in n.get("exploratory_searches", [])]
            record = self.web.assess(reply["known_solution"], results)
            if role == "validator":
                record["design"] = fingerprint(n["retrieval_design"])
            require(record["score"] == 2, record["reason"])
            n.update(status="literature", literature=record)
            return
        self.submission(n, reply, call)

    def verdict(self, n, reply):
        require("need" not in reply, "Only the researcher can request dependencies")
        valid = {"accept", "reason"}
        if n["status"] == "assessing":
            valid.add("missing" if reply.get("accept") else "next_step")
        elif n["status"] == "literature":
            valid.update({"scope_matches", "consensus", "independent_support", "no_conflict",
                          "consensus_excerpt", "support_excerpt"})
        elif reply.get("accept"):
            valid.update({"negative_control", "positive_control", "positive_reason", "no_alternative",
                          "resolve", "premises"})
        else:
            valid.update({"invalid_method", "counterexample", "missing_check"})
            if "invalid_method" in reply:
                require(type(reply["invalid_method"]) is bool, "Expected boolean invalid_method in a review")
        require(set(reply) <= valid, "Unexpected fields for this review. Use only " + ", ".join(sorted(valid)))
        if n["status"] == "assessing":
            challenge(self, n, reply)
        else:
            review(self, n, reply)

    def submission(self, n, reply, call):
        """Validate compound actions before installing files, edges or a candidate."""
        if "explanation" in reply:
            require("evidence" not in reply, "Send either evidence or explanation")
            reply = dict(reply)
            reply["evidence"] = reply.pop("explanation")
        support = {"refs", "evidence", "assumptions", "premises", "method_assumptions", "method_reason"}
        require(reply and set(reply) <= support | {"answer", "contract", "need", "note", "observations",
                "hypothesis", "test", "check", "dead_end", "status", "reason", "artifacts"},
                "Unknown submission. Combine answer, evidence, assumptions, premises, artifacts, hypothesis or need")
        require("hypothesis" in reply or not ({"test", "check"} & reply.keys()), "Give a hypothesis with test or check")
        require(not ({"status", "reason"} & reply.keys()) or
                (reply.get("status") == "dead_end" and "reason" in reply and "dead_end" not in reply),
                "Use dead_end or status dead_end with reason")
        reason = text(reply.get("dead_end", reply.get("reason")), "dead_end") if (
            "dead_end" in reply or "status" in reply) else None
        if reason and "need" not in reply:
            require(not (support | {"answer", "contract"}) & reply.keys(), "Report a dead end separately from a candidate")
        planned = graph.plan(self, n, reply["need"], obstacle=reason) if "need" in reply else None
        batch = self.attachments.stage(call, reply["artifacts"]) if "artifacts" in reply else None
        if "observations" in reply:
            selected = reply["observations"]
            subjects = {h["subject"] for h in n["hypotheses"] if "subject" in h}
            require(type(selected) is list and all(type(k) is str and k in subjects for k in selected),
                    "Select observed subjects by dependency ID")
        note = text(reply["note"], "note") if "note" in reply else None
        proposal = None
        if "hypothesis" in reply:
            proposal = {"hypothesis": text(reply["hypothesis"], "hypothesis")}
            if "test" in reply:
                proposal["test"] = text(reply["test"], "test")
            if "check" in reply:
                proposal["check"] = inquiry.prediction(reply["check"])
            proposal["timing"] = "exploratory" if "answer" in reply or "candidate" in n else "prior"
        partial = "answer" not in reply and bool(support & reply.keys())
        if partial:
            require("candidate" in n, "Provide an answer before updating support")
            prior = n["candidate"]
            reply = {**{k: prior[k] for k in ("answer", "refs", "assumptions")}, **reply}
            if "evidence" not in reply:
                reply["evidence"] = loads(self.blobs[prior["evidence"]])
            if n.get("origin") == "import" and "method_assessment" in prior and "method_assumptions" not in reply:
                assessment = prior["method_assessment"]
                reply["method_assumptions"] = assessment["applies"]
                if "reason" in assessment:
                    reply.setdefault("method_reason", assessment["reason"])
        if "premises" in reply:
            graph.premise_keys(dict(n, premises=reply["premises"]), self.nodes)
        candidate = None
        if "answer" in reply:
            staged = {digest(raw): raw for raw in batch[0].values()} if batch else {}
            candidate = self.parse(n, reply, staged)
            self.method_scope(n, candidate[0], reply)
        method_error = None
        if "contract" in reply:
            try:
                self.set_method(n, reply["contract"])
            except (Invalid, SyntaxError, RecursionError) as exc:
                if self.agentic or planned or not candidate:
                    raise
                # Local programs can repair only the check on a standalone witness.
                method_error = exc
        if batch:
            self.attachments.commit(n, batch)
            for data in batch[0].values():
                self.store(n, data)
        if note:
            n["continuity"] = note
        if "observations" in reply:
            n["observations"] = selected
        if proposal and (not n["hypotheses"] or n["hypotheses"][-1] != proposal):
            n["hypotheses"].append(proposal)
        if candidate:
            self.candidate(n, reply, parsed=candidate)
            if not partial:
                n.pop("reuse", None)
                n.pop("premises", None)
            if "premises" in reply:
                n["premises"] = reply["premises"]
        if method_error:
            n["needs_revision"] = True
            raise RejectedContract(f"{method_error}. Candidate and files retained. Resend only contract.") from method_error
        if reason and not planned:
            if self.agentic and n["id"] == "R":
                n.update(status="assessing", obstacle=reason)
                self.remember(n, "obstacle", reason)
            else:
                n["status"] = "dead_end"
                self.remember(n, "dead_end", reason)
            return
        if planned:
            graph.commit(self, n, planned)
            if any(not e.get("optional") and e.get("purpose") != "validation" for e in reply["need"]):
                n["needs_revision"] = True
            elif candidate or "contract" not in n:
                n.pop("needs_revision", None)
            return
        if candidate or "contract" in reply:
            n.pop("needs_revision", None)
        if "candidate" in n and "contract" not in n:
            self.remember(n, "method", "Supply a check for the retained candidate or request validation as a dependency")

    def save_repair(self, node, role, raw):
        key = fingerprint([node["id"], role, digest(raw)])
        self.repairs[key] = node["id"], role, raw
        if self.out:
            private = self.out / PRIVATE / "repairs"
            private.mkdir(mode=0o700, exist_ok=True)
            atomic(private / key, raw.decode())
        return key

    def restore_repairs(self):
        """A public export may omit all drafts and still be resumable."""
        from .watch import regular
        for node in self.nodes.values():
            extra = node.get("extra", {})
            key = extra.get("rejected_id")
            if not key or key in self.blobs:
                continue
            role = extra.get("repair_role")
            require(hex_id(key) and role in ("validator", "researcher", "verifier"), "Invalid repair reference")
            path = Path(self.resume).absolute() / PRIVATE / "repairs" / key
            try:
                with regular(path) as stream:
                    raw = stream.read()
            except FileNotFoundError:
                extra.pop("rejected_id")
                extra.pop("private_page", None)
                continue
            require(key == fingerprint([node["id"], role, digest(raw)]), "Changed private repair")
            self.save_repair(node, role, raw)

    def correction(self, n, error, decision=None, role="researcher"):
        reason = clean(str(error))
        if reason == "String too long":
            reason = "Witness strings allow 16384 characters each. Reference supporting files instead."
        if isinstance(error, (TypeError, KeyError, IndexError)):
            reason = "Invalid field type or missing value. Check the action format."
        if reason.startswith("Unknown problem fields"):
            reason = "Unknown problem fields. Use problem, success, data or answer_schema."
        # Interpreter messages can include arbitrary identifiers from an unaccepted draft.
        if "Free variable:" in reason:
            reason = "Undeclared predicate name. Use answer, data or a bound loop variable."
        if "Unsupported function " in reason and "Unsupported function isinstance." not in reason:
            reason = "Unsupported function. Read formats for available functions."
        if isinstance(error, RejectedContract) and "retained" not in reason:
            reason += " Candidate and files retained. Resend only contract."
        n["extra"] = {"repair": reason}
        if type(decision) is dict:
            if isinstance(error, RejectedContract):
                decision = {"contract": decision["contract"]}
            try:
                raw = encode(decision).encode()
            except (TypeError, ValueError, RecursionError):
                raw = b""
            if raw:
                n["extra"].update(rejected_id=self.save_repair(n, role, raw), repair_role=role)
        self.remember(n, "repair", reason)

    async def turn(self, n, owner):
        role = "verifier" if owner.startswith("verifier") else "researcher"
        if self.validation_first and role == "researcher" and "contract" not in n:
            role, owner = "validator", "validator-" + owner.split("-")[-1]
        self.serial += 1
        call = f"{role}-{self.serial}"
        ctx = self.context(n, role)
        if self.peer_hints and role == "researcher" and not n.get("extra") and not self.restricted(n, role):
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
        waiting = True
        try:
            blobs = self.blobs
            key = ctx.get("rejected_id")
            if key in self.repairs and self.repairs[key][:2] == (n["id"], role):
                blobs = ChainMap({key: self.repairs[key][2]}, blobs)
            elif key and key not in self.blobs:
                ctx.pop("rejected_id")
            reply = await self.round.invoke(role, ctx, ticket, notify, blobs=blobs, nodes=self.nodes)
            waiting = False
            require(type(reply) is dict, "Return one JSON object")
            try:
                encode(reply)
            except (TypeError, ValueError, RecursionError) as exc:
                raise Invalid("Only JSON values are permitted") from exc
            complete("reply", reply)
            prior = n.get("candidate")
            pending = n.pop("extra", {})
            # Unmetered deterministic programs cannot be allowed to spin on unchanged work.
            if not self.agentic:
                state = fingerprint([n["id"], role, reply, ctx.get("candidate"), ctx.get("dependencies"),
                                     ctx.get("contract"), ctx.get("references"), ctx.get("resource"),
                                     ctx.get("next_step"), ctx.get("obstacle"), ctx.get("question"),
                                     ctx.get("continuity"), ctx.get("definitions"), ctx.get("observations"),
                                     ctx.get("formats"), ctx.get("note"), ctx.get("previous_resources"), ctx.get("peer")])
                if state in self.seen:
                    raise Exhausted("Local program repeated the same decision without progress")
                self.seen.add(state)
            await self.process(n, role, reply, call, ctx)
            if role == "researcher" and ("author" not in n or n.get("candidate") is not prior):
                n["author"] = owner
            if "read" in reply and "rejected_id" in pending:
                n["extra"].update({k: pending[k] for k in ("rejected_id", "repair_role") if k in pending})
        except Exhausted as exc:
            self.round.halt(str(exc), exc.code)
        except (BadResponse, SyntaxError, RecursionError, ValueError) as exc:
            if waiting and not isinstance(exc, BadResponse):
                provider = self.round.remote and call in self.monitor.owners
                self.round.halt("Invalid response from provider" if provider else "Local processing failed",
                                "provider_error" if provider else "engine_error")
                return
            if isinstance(exc, RejectedContract):
                n["author"] = owner
            if not self.agentic and ctx.get("repair") == clean(str(exc)):
                self.round.halt("Local program repeated an invalid response")
            # Retain a failed method for correction, without forwarding an attempted answer.
            if role == "validator":
                fields = design.FIELDS | {"contract", "measure"}
                reply = {k: v for k, v in reply.items() if k in fields} if isinstance(reply, dict) else None
            self.correction(n, exc, reply or None, role)
        except (RuntimeError, OSError, TypeError, IndexError, KeyError):
            if waiting and self.round.remote and call in self.monitor.owners:
                self.round.halt("Provider error. Transport failed.", "provider_error")
            else:
                self.round.halt("Local program failed" if waiting else "Engine processing failed", "engine_error")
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
            self.restore_repairs()
            if self.reopen:
                graph.reopen(self, self.reopen)
        else:
            self.add(dict(goal=source, level=0))
        self.web.round = self.number
        root = self.nodes["R"]
        limits = self.cfg["limits"]
        if not self.agentic and limits["max_agents"] < 2:
            self.round.halt("Two independent agents are required")
        await schedule(self, root, limits)
        result = archive.record(self)
        if self.out:
            archive.write(result, self.out, self.blobs)
        if self.snapshots:
            self.snapshots.close()
        self.monitor.finish(result)
        return result
