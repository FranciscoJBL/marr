"""Closed JSON shapes checked before the mathematical rule in a standalone certificate."""

from math import gcd

if __package__:
    from .kernel import Invalid, bounded, require, shape


TYPES = {"int": int, "str": str, "bool": bool, "null": type(None)}


def schema(spec, depth=0):
    """A single list item repeats. Multiple items describe a fixed row."""
    if depth == 0:
        bounded(spec)
    if type(spec) is dict:
        kind = spec.get("$type")
        if kind == "list":
            require({"$type", "items"} <= spec.keys() <= {"$type", "items", "min", "max"},
                    "Expected items with optional min and max")
            low = spec.get("min", 0)
            high = spec.get("max", low)
            require(type(low) is type(high) is int and 0 <= low <= high, "Invalid list length interval")
            children = [spec["items"]]
        elif kind == "object":
            require(set(spec) == {"$type", "required", "optional"}
                    and type(spec["required"]) is type(spec["optional"]) is dict
                    and not spec["required"].keys() & spec["optional"].keys(), "Expected disjoint field maps")
            children = (spec["required"] | spec["optional"]).values()
        elif kind == "variant":
            require(set(spec) == {"$type", "tag", "cases"} and type(spec["tag"]) is str and spec["tag"]
                    and type(spec["cases"]) is dict and spec["cases"], "Expected a tag and named cases")
            children = []
            for fields in spec["cases"].values():
                require(type(fields) is dict and spec["tag"] not in fields, "Expected fields without the tag")
                children.extend(fields.values())
        else:
            children = spec.values()
    elif type(spec) is list:
        require(spec, "Empty list in answer_schema")
        children = spec
    else:
        require(type(spec) is str and spec in (*TYPES, "fraction", "quantity"), "Invalid answer_schema leaf")
        return
    for child in children:
        schema(child, depth + 1)


def check_shape(spec, value, path=("answer",)):
    def check(condition, detail, where=path):
        label = "".join(f"[{k}]" if type(k) is int else "." + k[:40] for k in where)[1:]
        shape(condition, f"{label} {detail}", where)

    kind = spec.get("$type") if type(spec) is dict else None
    if kind == "list" or type(spec) is list:
        check(type(value) is list, "must be a list")
        if kind == "list":
            check(len(value) >= spec.get("min", 0), "has too few items")
            check(len(value) <= spec.get("max", len(value)), "has too many items")
            spec = [spec["items"]]
        check(len(spec) == 1 or len(spec) == len(value), f"must have {len(spec)} items")
        for i, item in enumerate(value):
            check_shape(spec[0 if len(spec) == 1 else i], item, (*path, i))
    elif type(spec) is dict:
        check(type(value) is dict, "must be an object")
        fields, optional = spec, {}
        if kind == "object":
            fields, optional = spec["required"], spec["optional"]
        elif kind == "variant":
            tag = spec["tag"]
            key = value.get(tag)
            check(type(key) is str and key in spec["cases"], "must name a declared variant", (*path, tag))
            fields = {tag: "str", **spec["cases"][key]}
        for key in fields:
            check(key in value, "is required", (*path, key))
        for key, item in value.items():
            check(key in fields or key in optional, "is undeclared", (*path, key))
            check_shape(fields.get(key, optional.get(key)), item, (*path, key))
    elif spec == "fraction":
        check(type(value) is list and len(value) == 2 and all(type(x) is int for x in value)
              and value[1] > 0 and gcd(*value) == 1, "must be a reduced [numerator, positive denominator]")
    elif spec == "quantity":
        check_shape({"value": "fraction", "unit": "str"}, value, path)
        check(value["unit"].strip(), "must name a unit", (*path, "unit"))
    else:
        check(type(value) is TYPES[spec], f"must be {spec}")


def check_then_verify(payload, semantic):
    try:
        value = payload["answer"]
        check_shape(payload["answer_schema"], value)
    except Invalid as exc:
        return dict(accepted=False, reason="Invalid answer shape: " + str(exc)[:320],
                    code=exc.code, path=exc.path, steps=0)
    if "claim" in payload:
        # Check the original JSON type before the predicate sees a numeric truth value.
        value = dict(payload["claim"], value=int(value) if type(value) is bool else value)
        payload = dict(payload, answer=value)
    return semantic(payload)
