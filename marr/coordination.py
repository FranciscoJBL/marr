"""Target-specific regressions, reviewed methods and reusable certificates."""

import re
from graphlib import TopologicalSorter
from pathlib import Path

from .wire import loads
from .kernel import encode, require
from .proof import digest


def fingerprint(value):
    return digest(encode(value).encode())


def target_id(node):
    # A replacement contract must still pass the target's old counterexamples.
    goal = {k: v for k, v in node["goal"].items() if k != "contract"}
    if "target" in node:
        return fingerprint([node["level"], goal, node["target"]])
    return fingerprint([node["level"], goal])


def obligation(node):
    return fingerprint([target_id(node), node["contract"]])


def hex_id(value):
    return isinstance(value, str) and bool(re.fullmatch("[a-f0-9]{64}", value))


def inherited_assumptions(record):
    """Carry the assumptions of reviewed premises through a shared DAG once per node."""
    nodes = record["problems"]
    edges = {row["node"]: row["dependencies"] for row in record["findings"]["witnesses"]}
    result = {}
    for key in TopologicalSorter(edges).static_order():
        terms = dict.fromkeys(nodes[key]["candidate"]["assumptions"])
        for child in edges[key]:
            terms.update(dict.fromkeys(result[child]))
        result[key] = list(terms)
    return result


class Knowledge:
    """A run owns its index. Archive import always passes through certificate replay."""

    def __init__(self):
        self.certificates = {}
        self.imported_evidence = {}
        self.methods = {}
        self.negatives = {}
        self.disputed = set()
        self.imports = []
        self.variants = {}
        self.offers = {}
        self.alternatives = {}
        self.disagreements = {}
        self.questions = {}
        self.method_choices = {}
        self.claims = {}

    def offer(self, link, answer, evidence=None):
        """Never let archive order decide between different answers or assumptions."""
        key = link["obligation"]
        if type(answer) is bool:
            self.claims.setdefault(link["scope"], {}).setdefault(answer, set()).add(key)
        assumptions = fingerprint(sorted(set(link["assumptions"])))
        rows = self.variants.setdefault(key, {})
        ident = (link["run"], link["node"])
        self.offers[ident] = (link, answer), evidence
        rows[ident] = dict(run=link["run"], node=link["node"], answer=fingerprint(answer),
                           assumptions=assumptions, obligation=key)
        prior = self.certificates.get(key)
        if prior and ident >= (prior[0]["run"], prior[0]["node"]):
            return
        self.certificates[key] = (link, answer)
        if evidence:
            self.imported_evidence[key] = evidence
        else:
            self.imported_evidence.pop(key, None)

    def screen(self):
        # Compare Boolean propositions across methods. Other representations
        # (a distance versus a path, for example) need the same contract.
        groups = dict(self.variants)
        for scope, sides in self.claims.items():
            if len(sides) == 2:
                groups[scope] = {}
                for key in sides[True] | sides[False]:
                    groups[scope].update(groups.pop(key))
        for group, variants in groups.items():
            answers = {v["answer"] for v in variants.values()}
            if len({v["assumptions"] for v in variants.values()}) > 1:
                question = "Which assumptions apply to the original question?"
            elif len(answers) == 1:
                continue
            elif answers == {fingerprint(True), fingerprint(False)}:
                question = "How did opposing answers to the same proposition pass review?"
            else:
                question = "Are these distinct valid witnesses or does the check miss a constraint?"
            self.disagreements[group] = dict(problem=question, sources=[variants[i] for i in sorted(variants)])
            choices = {i: self.offers[i] for i in sorted(variants)}
            for key in {v["obligation"] for v in variants.values()}:
                self.questions[key] = question
                self.alternatives[key] = choices
                self.certificates.pop(key, None)
                self.imported_evidence.pop(key, None)

    def options(self, node):
        """Only expose reviewed alternatives after a matching contract has been chosen."""
        if "contract" not in node:
            return []
        return [dict(run=link["run"], node=link["node"], proof=link["proof"],
                     obligation=link["obligation"], answer=answer, assumptions=link["assumptions"])
                for (link, answer), _ in self.alternatives.get(obligation(node), {}).values()]

    def choose(self, node, selection):
        """A selection supplies a candidate, never the source's verdict or contract."""
        require("contract" in node and type(selection) is dict and set(selection) == {"run", "node"}
                and all(type(v) is str for v in selection.values()), "Choose an offered run and node")
        choices = self.alternatives.get(obligation(node), {})
        ident = selection["run"], selection["node"]
        require(ident in choices, "Unknown witness alternative")
        return choices[ident]

    def offer_method(self, key, link, rule):
        choices = self.method_choices.setdefault(key, set())
        choices.add(fingerprint([rule, sorted(set(link["assumptions"]))]))
        if len(choices) > 1:
            self.methods.pop(key, None)
            return
        if key in self.methods:
            prior, _ = self.methods[key]
            if (link["run"], link["node"]) >= (prior["run"], prior["node"]):
                return
        self.methods[key] = (link, rule)

    def load(self, archives, regressions, disputes, methods=(), pins=None, current=False, attachment_bytes=None):
        from .replay import checked_findings
        from .tree import entries
        witnesses, rules = list(map(Path, archives)), list(map(Path, methods))
        pins = pins or {}
        witnesses.extend(pins)
        failed_alternatives = set()
        for path in dict.fromkeys(witnesses + rules):
            evidence = {}
            record, inventory = checked_findings(path, evidence=evidence, current=current or path in pins,
                                                 attachment_bytes=attachment_bytes)
            source = fingerprint(record)
            if path in pins:
                require(source == pins[path], "Memory archive changed")
            self.imports.append(source)
            if record["version"] == 5:
                assumptions = inherited_assumptions(record)
                # A known false negative takes priority over another archive's successful calibration.
                for n in record["problems"].values():
                    if n["status"] == "solved" and n["attempts"][-1].get("positive_passed") is False:
                        failed_alternatives.add(obligation(n))
                if path in witnesses:
                    require(inventory["witnesses"], "Archive has no replayable witnesses")
                    for row in inventory["witnesses"]:
                        n = record["problems"][row["node"]]
                        link = dict(row, run=source, assumptions=assumptions[row["node"]])
                        candidate = dict(n["candidate"], assumptions=link["assumptions"])
                        # A repair or an unrelated attachment is not evidence for this answer.
                        refs = {candidate["evidence"], *candidate["refs"]}
                        blobs = {ref: evidence[ref] for ref in refs}
                        self.offer(link, n["answer"], (candidate, blobs))
                if path in rules:
                    eligible = [row for row in inventory["methods"] if row.get("validation_scope") == "validator"]
                    require(eligible, "No reusable validator with a tested alternative")
                    for row in eligible:
                        target = row["target"]
                        n = record["problems"][row["node"]]
                        link = dict(row, run=source, assumptions=assumptions[row["node"]])
                        rule = n["answer"] if n["level"] else n["contract"]
                        self.offer_method(target_id(target), link, rule)
                continue
            nodes = {n["id"]: n for _, _, n, _ in entries(record["root"])}
            if path in witnesses:
                require(inventory["witnesses"], "Archive has no replayable witnesses")
                for row in inventory["witnesses"]:
                    self.remember(nodes[row["node"]], source)
            require(path not in rules, "Historical archives can only supply witnesses")
        for target, (_, rule) in list(self.methods.items()):
            if fingerprint([target, rule]) in failed_alternatives:
                del self.methods[target]
        self.screen()
        for path in regressions:
            rows = loads(Path(path).read_text(encoding="utf-8"))
            require(type(rows) is list, "Expected a regression list")
            for case in rows:
                require(type(case) is dict and set(case) == {"target", "id", "answer", "reason", "node"}
                        and hex_id(case["target"]) and type(case["reason"]) is str
                        and 0 < len(case["reason"].strip()) <= 12000
                        and type(case["node"]) is str and len(encode(case)) <= 600000
                        and case["id"] == fingerprint([case["target"], case["answer"]]),
                        "Invalid regression record")
                self.negatives[case["id"]] = case
        self.disputed = set(disputes)
        require(self.disputed <= self.negatives.keys(), "Dispute must identify an imported regression")

    def remember(self, n, source):
        from .tree import support
        if n["status"] != "verified":
            return
        key = obligation(n)
        origin = {"scope": target_id(n), "obligation": key, "run": source, "node": n["id"],
                  "proof": n["attempts"][-1]["sha256"], **support(n)}
        self.offer(origin, n["answer"])

    def record(self, node, answer, reason):
        target = target_id(node)
        ident = fingerprint([target, answer])
        self.negatives[ident] = {"target": target, "id": ident, "answer": answer,
                                 "reason": reason, "node": node["id"]}
        self.disputed.discard(ident)
        return ident

    def cases(self, node):
        target = target_id(node)
        return [case for case in self.negatives.values() if case["target"] == target]
