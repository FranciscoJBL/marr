"""A local index of questions. Suggestions never assign work or confer a verdict."""

import re

from .coordination import fingerprint
from .kernel import require


def phrases(text):
    """Adjacent word pairs avoid matching a single generic word in a template."""
    words = re.findall(r"\w+", text.casefold())
    return set(zip(words, words[1:]))


class Peers:
    def __init__(self):
        self.scopes = {}
        self.questions = {}

    def add(self, node):
        if node["level"]:
            return
        goal = node["goal"]
        key = node["id"]
        self.scopes[key] = fingerprint(goal["data"])
        self.questions[key] = phrases(goal["problem"])

    def suggest(self, node, nodes):
        """Offer an earlier question once. A hit is neither a match nor an instruction."""
        key = node["id"]
        if key == "R" or key not in self.scopes or "author" in node:
            return
        excluded = {key, *node["dependencies"]}
        stack = list(node["parents"])
        while stack:
            parent = stack.pop()
            if parent not in excluded:
                excluded.add(parent)
                stack.extend(nodes[parent]["parents"])
        query = self.questions[key] | phrases(node["goal"]["success"])
        choices = []
        for other, scope in self.scopes.items():
            if other in excluded or scope != self.scopes[key]:
                continue
            # Numeric ID order survives restore. Avoid suggesting reciprocal requests.
            if (len(other), other) >= (len(key), key):
                continue
            terms = self.questions[other]
            common = len(query & terms)
            if common:
                score = common / len(query | terms)
                choices.append((score, nodes[other]["status"] == "solved", other))
        if choices:
            other = max(choices)[2]
            match = nodes[other]
            goal = match["goal"]
            return dict(id=other, status=match["status"], problem=goal["problem"],
                        success=goal["success"], pinned="contract" in goal)

    def expand(self, parent, request, nodes):
        """Normalize an explicit link to an ordinary edge, preserving the original scope."""
        require(set(request) - {"optional"} == {"id", "why"}, "Link existing work with id, why and optional")
        key = request["id"]
        require(type(key) is str and key in nodes, "Unknown problem ID")
        require(not parent["level"] and not nodes[key]["level"],
                "Link ordinary problems only. Request a validation method by purpose.")
        require(self.scopes[key] == self.scopes[parent["id"]], "Link requires the same input data")
        require(key not in parent["dependencies"], "Already a dependency. Read its result by ID.")
        goal = nodes[key]["goal"]
        return {k: v for k, v in goal.items() if k != "data"} | {k: v for k, v in request.items() if k != "id"}
