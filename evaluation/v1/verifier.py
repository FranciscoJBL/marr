"""Recompute the result from the original data, independently of any decomposition."""

import json
import sys


ctx = json.load(sys.stdin)
data = ctx["goal"]["data"]
values = data["values"]
if data["operation"] == "packing":
    from itertools import combinations
    expected = max(sum(v for _, v in subset) for n in range(len(values)+1)
                   for subset in combinations(values, n) if sum(w for w, _ in subset) <= data["capacity"])
    reason = "Exhaustive subset enumeration excludes every higher feasible value."
elif data["operation"] == "unique":
    expected = int(min(values) == max(values))
    reason = "Distinct extrema refute uniqueness."
else:
    expected = sum(sorted(values))
    reason = "Check every entry exactly once, including negative terms."
print(json.dumps(dict(accept=ctx["candidate"]["answer"] == expected, reason=reason)))
