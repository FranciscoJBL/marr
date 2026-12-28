# Coordination rules

**Every restriction must earn its place.** Identify the concrete failure it prevents, the affected route and the evidence that justifies enforcement. Remove an unjustified limit instead of raising it. Prefer a choice or a reversible default when the investigator can decide. Keep authorized spending, privacy, independent review, safe execution and evidence integrity enforceable. Test both a legitimate case the rule could block and an adverse case it must stop.

The research unit is a problem. The runtime enforces boundaries that have to hold for every approach. Within them the investigator decides how to work.

| Rule | Consequence |
| --- | --- |
| Resolve the question in either direction. | A counterexample may answer the question. Failure to find one leaves it open. |
| Resolve what you can directly. | A direct measurement can finish with a design and independent review. |
| Test a strategy before relying on it. | Return a prediction and a scoped measurement. The engine evaluates the prediction on independently reviewed evidence before the next choice. A refuted prediction leaves the goal open. |
| Treat an unresolved prerequisite as a problem. | The validator can request a missing test. The researcher can request missing knowledge. The same dependency can serve several parents. |
| Every claim must be traceable to its supporting evidence. | Send the evidence needed for the next decision when it fits. Preserve the rest by reference. |
| An agent may assume multiple responsibilities unless doing so compromises the independence of a decision. | A fresh validator commits a criterion before solution search. A separate verifier evaluates a passing candidate. |
| Spend only authorized resources. | Corrections, retries and further investigations draw on the same budget. Preserve completed work and ask before spending more. |
| Separate a blocked strategy from a blocked goal. | When evidence rules out a strategy, request the smallest unresolved change that could unlock progress while work is still authorized. A failed attempt alone does not justify subdivision. |

## Interactions worth testing

- A direct solution still goes through executable validation and review. A passing predicate can be too weak. The verifier must examine what the check actually proves.
- A parent waiting for several findings regains control when each reaches an outcome. A dead end or a citation cannot be counted as an independently verified premise.
- An identical prerequisite requested by two researchers has one identity. A request that would introduce a cycle returns to its sender for correction. Distinct wording can create distinct problems. A researcher may instead [link existing work by ID](protocol.md#linking-existing-work).
- A correction should preserve valid work. A rejected check can be replaced while the candidate stays intact. The validator and any method subproblem receive the target without the retained witness. The engine can test that witness once a new method is ready.
- An invalid reply can be repaired while funds remain. The resource boundary still applies when the only remaining work is review.
- A paid reply is processed before another admission. If only the review remains, a newly authorized round resumes at that decision.
- The worklist has no research depth or trial cap. The trusted interpreter and file formats have finite input, execution and representation limits. A researcher may need to change methods when a proposed check falls outside them.

## Timing and discovery

A ready decision may start as soon as a compatible slot opens. A slow sibling does not block an unrelated review. The scheduler prioritizes verification. Within a role, each parent waiting for only this result adds one decision of priority. Waiting time in dispatched decisions breaks a tie. A new turn starts aging afresh. When two branches both need the same maximum, it can run ahead of a separate minimum. A repeated request for the maximum loses its wait credit. The priority measures waiting decisions. Execution times still need to be measured. A pending reservation can expire into a lower final charge. Wait for settlement before declaring a shortage, and finish processing already admitted replies before checkpointing.

An optional first-turn suggestion uses only the graph of the current run. Use `--no-peer-hints` for a control with explicit links still available. The researcher decides whether to add a dependency and why. Read the [Anthropic comparison](agent-coordination.md) for the design alternatives, an adverse result and offline measurements.

A [local memory selection and paired comparison](agent-coordination.md#can-marr-evaluate-its-own-coordination) can test when reuse helps. Disagreements generate review questions. They do not spend research funds or settle the underlying question.

## Changing these rules

Describe the desired behavior and a counterexample. First consider removing a constraint. Then test whether a general rule, in combination with the existing ones, produces the behavior. Encode an explicit procedure only where the simpler rule is insufficient. Account for prompt length and what the model actually has to see. Apply this design principle to the framework. Researchers retain control over their scientific methods.

See the [architecture](architecture.md), [executable tests](../tests/test_v1.py) and [protocol](protocol.md).
