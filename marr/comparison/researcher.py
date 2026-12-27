"""Compare marginal costs of a pair by the signs of their differences."""

import json
import sys


def decide(data):
    a, b = data["before"], data["after"]
    reasons = []
    if a["status"] != "solved" or b["status"] != "solved":
        reasons.append("Both questions must reach independent acceptance.")
    for key, value in a["scope"].items():
        if b["scope"][key] != value:
            reasons.append(f"The recorded {key} changed.")
    if -1 in a["cost"] + b["cost"]:
        reasons.append("A round lacks complete resource measurements.")
    if reasons:
        return dict(answer="inconclusive", evidence=reasons)
    delta = [y - x for x, y in zip(a["cost"], b["cost"], strict=True)]
    low, high = min(delta), max(delta)
    if low < 0 < high:
        label = "mixed"
    elif high > 0:
        label = "higher"
    else:
        label = "lower" if low < 0 else "equal"
    return dict(answer=label, evidence=dict(zip(data["units"], delta, strict=True)))


if __name__ == "__main__":
    print(json.dumps(decide(json.load(sys.stdin)["goal"]["data"])))
