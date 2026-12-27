"""Verify the order using coordinate bounds, including the submitted evidence."""

import json
import sys


def check(ctx):
    data, claim = ctx["goal"]["data"], ctx["candidate"]
    a, b = data["before"], data["after"]
    x, y = a["cost"], b["cost"]
    if not (a["status"] == b["status"] == "solved" and a["scope"] == b["scope"] and min(x + y) >= 0):
        return claim["answer"] == "inconclusive", "Unmatched outcomes or incomplete inputs preclude an efficiency claim."
    for i, unit in enumerate(data["units"]):
        if x[i] + claim["evidence"][unit] != y[i]:
            return False, "The reported change does not reconstruct the trial measurement."
    lower = any(left > right for left, right in zip(x, y))
    higher = any(left < right for left, right in zip(x, y))
    expected = ("equal", "higher", "lower", "mixed")[2 * lower + higher]
    return claim["answer"] == expected, "Checked each coordinate in both directions and reconstructed the totals."


if __name__ == "__main__":
    ok, why = check(json.load(sys.stdin))
    print(json.dumps(dict(accept=ok, reason=why)))
