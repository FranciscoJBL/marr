"""Compare marginal costs of a pair by the signs of their differences."""

import json
import sys


def decide(data):
    a, b = data["before"], data["after"]
    reasons = []
    if a["status"] != "solved" or b["status"] != "solved":
        reasons.append("Both questions must reach independent acceptance.")
    if a["scope"] != b["scope"]:
        reasons.append("Check the answer, method, assumptions and operating settings for changes.")
    if -1 in a["cost"] + b["cost"]:
        reasons.append("A round lacks complete resource measurements.")
    if reasons:
        return dict(answer="inconclusive", evidence=reasons)
    delta = [y - x for x, y in zip(a["cost"], b["cost"], strict=True)]
    changes = {(x > 0) - (x < 0) for x in delta} - {0}
    label = {(1,): "higher", (-1,): "lower", (): "equal", (-1, 1): "mixed"}[tuple(sorted(changes))]
    return dict(answer=label, evidence=dict(zip(data["units"], delta, strict=True)))


if __name__ == "__main__":
    print(json.dumps(decide(json.load(sys.stdin)["goal"]["data"])))
