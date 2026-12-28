"""Stateless JSON chat client with instructions scoped to the current decision."""

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from .kernel import require
from .wire import loads, packet
from .decisions import guidance


class TransportError(RuntimeError):
    """A sanitized provider condition. Never wrap arbitrary exception text here."""


class BadResponse(RuntimeError):
    pass


def decode_reply(text):
    """Remove a single unambiguous outer fence. Never infer values or choose between objects."""
    if not isinstance(text, str):
        raise BadResponse("Expected JSON text")
    raw = text.removeprefix("\ufeff").strip()
    for mark in ("```", "~~~"):
        if raw.startswith(mark) and raw.endswith(mark):
            inner = raw[len(mark):-len(mark)].strip()
            raw = re.sub(r"^(?:json|application/json)\s*(?=\{)", "", inner, flags=re.I)
            break
    try:
        result = loads(raw)
        if type(result) is not dict:
            raise BadResponse("Expected one JSON object")
        packet(result).encode("utf-8")
        return result
    except json.JSONDecodeError as exc:
        raise BadResponse(f"Invalid JSON at line {exc.lineno}, column {exc.colno}. {exc.msg}") from exc
    except (ValueError, RecursionError) as exc:
        raise BadResponse("Expected one valid JSON object") from exc


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Chat:
    def __init__(self, cfg):
        self.endpoint = cfg.get("endpoint", "")
        url = urllib.parse.urlsplit(self.endpoint)
        require(bool(url.hostname) and not url.username and not url.password and not url.query
                and not url.fragment and (url.scheme == "https" or (url.scheme == "http" and
                url.hostname in ("localhost", "127.0.0.1", "::1"))), "Invalid provider URL")
        key_env = cfg.get("key_env")
        self.key = os.getenv(key_env) if key_env else None
        require(not key_env or self.key, "Provider key environment variable is missing")
        self.timeout = cfg["limits"]["request_seconds"]
        limits = cfg["limits"]
        self.response_bytes = limits["response_bytes"]
        self.output = limits["max_output_tokens"] or max(1, limits["max_tokens"] // limits["max_parallel"])

    def prepare(self, role, model, ctx):
        instruction = guidance(role, ctx)
        return {"model": model, "max_completion_tokens": self.output, "messages": [
            {"role": "system", "content": instruction},
            {"role": "user", "content": packet(ctx)}]}

    def send(self, body):
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        request = urllib.request.Request(self.endpoint, data=packet(body).encode(), headers=headers)
        try:
            with urllib.request.build_opener(NoRedirect).open(request, timeout=self.timeout) as res:
                raw = res.read(self.response_bytes + 1)
        except urllib.error.HTTPError as exc:
            raise TransportError(f"Provider HTTP {exc.code}") from None
        except OSError:
            raise TransportError("Provider unavailable or connection failed") from None
        if len(raw) > self.response_bytes:
            raise TransportError(f"Provider response exceeds {self.response_bytes} bytes. Usage unconfirmed.")
        try:
            envelope = loads(raw)
        except (ValueError, RecursionError):
            raise TransportError("Unreadable provider envelope. Usage unconfirmed.") from None
        require(type(envelope) is dict, "Invalid provider response")
        return envelope

    @staticmethod
    def parse(envelope):
        try:
            choices = envelope["choices"]
            if not isinstance(choices, list) or len(choices) != 1:
                raise BadResponse("Expected one completion")
            content = choices[0]["message"]["content"]
            if isinstance(content, list):
                if not all(isinstance(p, dict) and p.get("type") in ("text", "output_text")
                           and isinstance(p.get("text"), str) for p in content):
                    raise BadResponse("Expected text content parts")
                content = "".join(p["text"] for p in content)
            return decode_reply(content)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise BadResponse("Expected a JSON object in choices[0].message.content") from exc
