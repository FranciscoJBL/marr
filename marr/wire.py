"""Strict JSON input and compact UTF-8 transport, independent of archived fingerprints."""

import json
import math

from .kernel import compact as packet


def loads(source):
    def unique(items):
        obj = {}
        for key, value in items:
            if key in obj:
                raise ValueError(f"Duplicate JSON key {key!r}")
            obj[key] = value
        return obj

    def finite(value):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("Expected finite JSON numbers")
        return number

    return json.loads(source, object_pairs_hook=unique, parse_float=finite, parse_constant=finite)
