"""A closed JSON shape, checked before the mathematical rule in a standalone certificate."""

if __package__:
    from .kernel import Invalid, bounded, require


def schema(spec, depth=0):
    """A single list item repeats. Multiple items describe a fixed row."""
    if depth == 0:
        bounded(spec)
    if type(spec) is dict:
        children = spec.values()
    elif type(spec) is list:
        require(spec, "Empty list in answer_schema")
        children = spec
    else:
        require(spec in ("int", "str") or (depth == 0 and spec == "bool"),
                "Expected int, str, a closed object, a list, or a top-level bool in answer_schema")
        return
    for child in children:
        schema(child, depth + 1)


def check_shape(spec, value, path="answer"):
    if type(spec) is dict:
        require(type(value) is dict and value.keys() == spec.keys(), f"{path} must have exactly the declared fields")
        for key, sub in spec.items():
            check_shape(sub, value[key], f"{path}.{key[:40]}")
    elif type(spec) is list:
        require(type(value) is list, f"{path} must be a list")
        require(len(spec) == 1 or len(spec) == len(value), f"{path} must have {len(spec)} items")
        for i, item in enumerate(value):
            check_shape(spec[0 if len(spec) == 1 else i], item, f"{path}[{i}]")
    else:
        require(type(value) is {"int": int, "str": str, "bool": bool}[spec], f"{path} must be {spec}")


def check_then_verify(payload, semantic):
    try:
        value = payload["answer"]
        check_shape(payload["answer_schema"], value)
    except Invalid as exc:
        return {"accepted": False, "reason": "Invalid answer shape: " + str(exc)[:320]}
    if "claim" in payload:
        # Check the original JSON type before the predicate sees a numeric truth value.
        value = dict(payload["claim"], value=int(value) if type(value) is bool else value)
        payload = dict(payload, answer=value)
    return semantic(payload)
