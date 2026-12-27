"""Solve integer control tasks and request subtotals on partitioned inputs."""

import json
import sys


ctx = json.load(sys.stdin)
data = ctx["goal"]["data"]
values = data["values"]
if data["operation"] == "packing":
    table = [0] * (data["capacity"]+1)
    for weight, value in values:
        for remaining in range(data["capacity"], weight-1, -1):
            table[remaining] = max(table[remaining], table[remaining-weight]+value)
    print(json.dumps(dict(answer=table[-1], evidence=table)))
elif data["operation"] == "split":
    if not ctx["dependencies"]:
        print(json.dumps(dict(need=[dict(problem="Sum the supplied partition.", success="Exact integer sum.",
                                         data=dict(values=part, operation="sum"), why="Combine subtotals.",
                                         contract=dict(kind="python", format="integer",
                                                       predicate="answer == sum(data['values'])"))
                                    for part in (values[::2], values[1::2])])))
    else:
        parts = [d["answer"] for d in ctx["dependencies"]]
        print(json.dumps(dict(answer=sum(parts), evidence=parts)))
elif data["operation"] == "unique":
    print(json.dumps(dict(answer=int(len(set(values)) == 1), evidence=sorted(set(values)))))
elif data["operation"] == "missing":
    print(json.dumps(dict(dead_end="No observations constrain the missing value.")))
else:
    total = 0
    for value in values:
        total += value
    print(json.dumps(dict(answer=total, evidence=values)))
