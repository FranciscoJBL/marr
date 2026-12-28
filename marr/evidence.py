"""Budgeted public discovery and an explicit, conservative prior-evidence policy."""

import html
import os
import re
import urllib.parse
import urllib.request

from .wire import loads
from . import __version__
from .chat import NoRedirect
from .kernel import encode, require

CHECKS = ("accept", "scope_matches", "consensus", "independent_support", "no_conflict")
PAGE_SIZE = 6


def plain(value):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", value)).split()) if isinstance(value, str) else ""


def host(url):
    try:
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme == "https" and parsed.username is None and parsed.password is None:
            return parsed.hostname
    except (ValueError, TypeError):
        pass


def sources(provider, response, number):
    items = (response["message"]["items"] if provider == "crossref"
             else response.get("web", {}).get("results", []))
    records = []
    for i, row in enumerate(items, 1):
        if not isinstance(row, dict):
            continue
        if provider == "crossref":
            doi = row.get("DOI")
            if not isinstance(doi, str) or not re.fullmatch(r"10\.\d{4,9}/\S+", doi):
                continue
            url = "https://doi.org/" + urllib.parse.quote(doi.lower(), safe="/")
            authority = plain(row.get("publisher", ""))
            titles = row.get("title")
            title = " · ".join(filter(None, map(plain, titles))) if isinstance(titles, list) else plain(titles)
            if not title:
                continue
            summary = row.get("abstract", "")
            warning = bool(row.get("update-to") or row.get("updated-by") or
                           row.get("type") in ("posted-content", "peer-review"))
        else:
            url = row.get("url", "")
            authority = host(url) if isinstance(url, str) else None
            if not authority:
                continue
            title, summary = plain(row.get("title", "")), row.get("description", "")
            warning = False
        summary = plain(summary)
        warning = warning or bool(re.search(r"\b(retract\w*|withdrawn|expression of concern)\b", title, re.I))
        records.append({"id": f"S{number}.{i}", "url": url, "authority": authority,
                        "title": title, "summary": summary, "warning": warning})
    return records


def request_page(search):
    if type(search) is str:
        search = dict(query=search, page=1)
    require(type(search) is dict and set(search) == {"query", "page"} and
            type(search["query"]) is str and search["query"].strip()
            and type(search["page"]) is int and search["page"] >= 1, "Invalid search query or page")
    return search["query"], search["page"]


class Discovery:
    def __init__(self, settings, *, offline=False):
        require(type(settings) is dict and set(settings) <= {"provider", "max_searches", "trusted", "key_env"},
                "Invalid web settings")
        self.provider = settings.get("provider", "off")
        require(self.provider in ("off", "crossref", "brave"), "Unknown search provider")
        self.limit = settings.get("max_searches")
        require(self.limit is None or (type(self.limit) is int and self.limit >= 0), "Invalid search budget")
        registry = settings.get("trusted", {})
        require(type(registry) is dict and all(type(k) is str and k.strip() and type(v) is str
                                              and v.strip() for k, v in registry.items()),
                "Trusted sources must map exact publishers or hosts to organization IDs")
        self.trusted = {k.casefold(): v.strip().casefold() for k, v in registry.items()}
        self.used = self.offset = 0
        self.round = 1
        self.key = None
        if self.provider == "brave" and not offline:
            self.key = os.getenv(settings.get("key_env", "BRAVE_SEARCH_API_KEY"))
            require(self.key, "Missing Brave Search API key")

    def context(self, node):
        ctx = {"results": node.get("searches", [])}
        if self.limit is not None:
            ctx["remaining"] = self.limit - self.used
        return ctx

    def reserve(self, query):
        require(self.provider != "off" and (self.limit is None or self.used < self.limit), "Search allowance exhausted")
        text, page = request_page(query)
        if self.provider == "crossref" and re.fullmatch(r"10\.\d{4,9}/\S+", text):
            require(page == 1, "A DOI lookup returns one record")
        self.used += 1
        return self.offset + self.used

    def fetch(self, query, number):
        query, page = request_page(query)
        headers = {"Accept": "application/json", "User-Agent": f"MARR/{__version__}"}
        if self.provider == "crossref":
            base = "https://api.crossref.org/works"
            args = {"query.bibliographic": query, "rows": PAGE_SIZE, "offset": (page-1) * PAGE_SIZE}
            if re.fullmatch(r"10\.\d{4,9}/\S+", query):
                base += "/" + urllib.parse.quote(query, safe="/")
                args = {}
        else:
            base = "https://api.search.brave.com/res/v1/web/search"
            args = {"q": query, "count": PAGE_SIZE, "offset": page-1, "text_decorations": "false"}
            headers["X-Subscription-Token"] = self.key
        request = urllib.request.Request(base + ("?" + urllib.parse.urlencode(args) if args else ""), headers=headers)
        try:
            with urllib.request.build_opener(NoRedirect).open(request, timeout=12) as response:
                raw = response.read(3_000_001)
            if len(raw) > 3_000_000:
                return {"error": "Result exceeded the download limit", "items": []}
            data = loads(raw)
            if not args:
                data = {"message": {"items": [data["message"]]}}
            return {"page": page, "items": sources(self.provider, data, number)}
        except (OSError, KeyError, ValueError, TypeError, AttributeError):
            return {"error": "Search unavailable or malformed result", "items": []}

    def assess(self, proposal, results):
        """Eligibility is based on retrieved records, never on an agent's self-rating."""
        require(type(proposal) is dict and set(proposal) == {"claim", "consensus", "support"}
                and all(type(v) is str and v.strip() for v in proposal.values()),
                "Expected claim and two retrieved reference IDs")
        index = {entry["id"]: entry for group in results for entry in group["items"]}
        require(len(index) == sum(len(group["items"]) for group in results), "Ambiguous search reference")
        refs = [dict(index[k]) for k in (proposal["consensus"], proposal["support"]) if k in index]
        record = {"claim": proposal["claim"], "references": refs, "score": 0, "confidence": "unconfirmed",
                  "assessment_round": self.round}
        if len(refs) != 2 or any(r["warning"] is not False or not host(r["url"]) for r in refs):
            record["reason"] = "Source missing or flagged"
            return record
        record["score"] = 1
        orgs = {self.trusted.get(r["authority"].casefold()) for r in refs}
        if (len(orgs) < 2 or None in orgs or refs[0]["url"] == refs[1]["url"]
                or refs[0]["title"].casefold() == refs[1]["title"].casefold()):
            record["reason"] = "Two distinct trusted organizations must corroborate this result"
        elif any(not r["summary"].strip() for r in refs):
            record["reason"] = "Insufficient text to review the claim"
        else:
            record.update(score=2, confidence="candidate", reason="Independent assessment required")
        return record


def assess_review(record, verdict):
    require(record["score"] == 2, "Candidate is not eligible for review")
    accepted = all(verdict.get(key) is True for key in CHECKS)
    reason = verdict.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        accepted, reason = False, "Missing independent rationale"
    for source, field in zip(record["references"], ("consensus_excerpt", "support_excerpt")):
        quote = verdict.get(field)
        if (type(quote) is not str or not quote.strip()
                or quote.strip() not in (source["title"] + " " + source["summary"])):
            if accepted:
                reason = "A supporting quotation could not be matched to a retrieved source"
            accepted = False
        else:
            source["excerpt"] = quote.strip()
    record["reason"] = reason
    record["checks"] = {key: verdict.get(key) is True for key in CHECKS}
    if accepted:
        record.update(score=3, confidence="high")


def inspect_literature(node, report):
    """Recheck the recorded decision, without fetching sources or inferring agreement."""
    record = node.get("literature", {})
    refs = record.get("references", [])
    require(len(refs) == 2 and all(isinstance(r, dict) and r.get("id") for r in refs),
            "Expected two retrieved references")
    rounds = [*report["previous"], report]
    number = record.get("assessment_round", len(rounds))
    require(type(number) is int and 1 <= number <= len(rounds), "Unknown literature assessment round")
    policy = Discovery(rounds[number-1]["settings"].get("web", {}), offline=True)
    require(policy.provider != "off", "Missing retrieval policy")
    searches = node.get("searches", [])
    excluded = node.get("exploratory_searches", [])
    selected = node.get("design_searches", []) if "design" in record else range(len(searches))
    require("design" not in record or "retrieval_design" in node, "Missing retrieval design")
    require(all(type(i) is int and 0 <= i < len(searches) for i in [*selected, *excluded]),
            "Invalid search index")
    results = [searches[i] for i in selected if i not in excluded]
    proposal = dict(claim=record.get("claim"), consensus=refs[0]["id"], support=refs[1]["id"])
    candidate = policy.assess(proposal, results)
    require(candidate["score"] == 2, "Ineligible literature sources")
    for source in candidate["references"]:
        # Historical records attached the excerpt to the search row itself.
        source.pop("excerpt", None)
        if policy.provider == "brave":
            require(source["authority"] == host(source["url"]), "Changed search authority")
    if node["status"] == "known":
        checks = record.get("checks", {})
        require(type(checks) is dict and set(checks) == set(CHECKS), "Incomplete literature verdict")
        assess_review(candidate, dict(checks, reason=record.get("reason"), consensus_excerpt=refs[0].get("excerpt"),
                                      support_excerpt=refs[1].get("excerpt")))
        require(candidate["score"] == 3 and candidate["reason"] == record["reason"], "Unsupported literature verdict")
    require(encode(candidate["references"]) == encode(refs)
            and candidate["score"] == record.get("score")
            and candidate["confidence"] == record.get("confidence"), "Changed literature evidence")
