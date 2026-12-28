# The problem is the unit of research

## Research objectives

For every question ask **what observation would change our conclusion?** Commit that test before searching for an answer. If the observation itself decides the question, go straight to independent review. Otherwise seek the missing evidence. Each missing method or fact can become another question with exactly the same lifecycle.

## Decision path

1. **Design.** A fresh validator receives the goal, data and any prerequisites it requested. It states a hypothesis, a falsifier and the scope of the test. A pinned or previously reviewed method can already supply the criterion. A missing way to discriminate calls for a smaller question. For a method itself, commit calibration cases before proposing the method.
2. **Observe or search.** The engine can evaluate a direct measurement locally after commitment. A prior evidence criterion can route matching sources straight to independent literature review. Otherwise a fresh researcher sees the committed criterion and looks for evidence in either direction. It may test a strategy, request prerequisites, or challenge the method. Only resolved prerequisites support the conclusion.
3. **Try to break the inference.** Execute the check and independently review passing evidence against the original question. A bad witness goes back for correction. A false positive retires a replaceable method and becomes a regression. Redesign sees a description of the gap without the proposed answer. An unsupported explanation can be repaired without blacklisting its numeric result.

A question need not branch. A child can serve several parents. A blocked strategy leaves the goal open. A proposed root dead end receives independent challenge. See the [wire protocol](protocol.md).

## Choosing a test

Consider the cost of **finding** evidence separately from the cost of **checking** it. Prefer the cheapest observation likely to separate live explanations and change the next decision. This is a heuristic for allocating tokens. It confers no proof and requires no numeric score or mandatory decomposition.

| Question | Evidence worth seeking | Limit of the inference |
| --- | --- | --- |
| Does a feasible route exist? | Check a proposed route against the constraints. | Failing to find one leaves existence open. |
| Is this the least possible cost? | Pair a feasible cost with a matching independently checkable lower bound. | A better candidate alone improves only the upper bound. |
| Can a renderer beat a baseline? | Fix the scene, output fidelity, hardware, workload, baseline, metric, repetitions and uncertainty rule before optimization. | A win applies to the tested conditions. A loss cannot establish a global limit. |
| Does an observation imply a cause? | Seek a discriminating prediction, rival mechanism and independent observations. | Reproducing a calculation leaves identification assumptions for review. |

Some searches admit compact certificates. For other questions even checking a result may be as hard as discovering it. Recursion helps when an intermediate question can narrow that uncertainty. It gives no guarantee of a cheaper algorithm, termination or a conclusive result. If the data cannot decide the original claim, preserve that limitation.

## Enforcement and judgment

The engine separates messages, records the design before a candidate, and binds the design, evidence and reviewed premises to an attempt. This enforces observable order. It cannot prevent a worker from inferring an answer while thinking about a test, guarantee that a benchmark is fair or turn arbitrary prose into a formal proof. A reviewer should try changing a conclusion while preserving the measurements. Keep narrative in evidence and make critical verdicts checkable.

[Local studies](protocol.md#local-programs) and the single-proposal benchmark control retain their historic protocols for comparison. They do not establish independent model behavior.

## Rounds and evidence

One token allowance covers model decisions, repairs, design, review and all descendants. There is no independent trial, depth, worker-count or research-time budget. Concurrency schedules work. Checkpointing preserves a pending decision. A new round requires authorization. Explicit account restrictions still apply. Native handoffs rely on the host for metering and report unknown tokens. See [accounting](subscriptions.md).

The certificate interpreter has finite representation and execution bounds. A timeout or malformed control proves nothing. Seek a cheaper check or an independently reviewed component. Untrusted code stays outside the interpreter. See [validation](validation.md) and the [monitor](observability.md).

## Where to make a change

- [Design and measurement](../marr/design.py), [role messages](../marr/decisions.py) and [dispatch](../marr/engine.py)
- [Dependencies](../marr/graph.py), [strategy tests](../marr/inquiry.py) and [scheduling](../marr/scheduler.py)
- [Independent review](../marr/review.py), [controls](../marr/assurance.py) and [archive inspection](../marr/archive.py)
- [Round admission](../marr/rounds.py) and [token ledger](../marr/meter.py)
