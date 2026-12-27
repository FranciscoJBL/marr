# How should two researchers share an unfinished result?

**Design review · 27 December 2026 · baseline [3c6e7ae](https://github.com/FranciscoJBL/marr/commit/3c6e7aeca51a1a6bd7eb49f8dcd18c2771fccb06)**

Keep the problem as the unit of work. Make a question discoverable as soon as it exists. Let another researcher explain why it matters and wait on that same question. Let unrelated work continue. Only a reviewed result can become a certified premise. The [second iteration](#can-marr-evaluate-its-own-coordination) tests memory and compares the resulting investigations.

In the [census control](#what-changed-in-the-census-controls), two branches used different words for the population of the largest region. One link eliminated a second calculation and a second review. When the researcher ignored the hint, the same design spent more input bytes. That tradeoff shapes the recommendation below.

## Which Anthropic system?

Three descriptions are useful for different questions. The public documents describe behavior and selected experiments. They do not expose the source of the internal scheduler, the full prompts or its cost policy.

| Evidence | What it supports | Limits on the comparison |
| --- | --- | --- |
| [Anthropic on its Research product](https://www.anthropic.com/research/multi-agent-research-system) | A lead agent divides a broad search, workers investigate in separate contexts, and large outputs can travel by reference. | A synthesis product can use citations and a final narrative. MARR needs an executable check for a computed finding. The reported token ratios belong to that product. |
| [METR alignment assessment](https://metr.org/blog/2026-12-22-anthropic-alignment-assessment/), sections on human delegation and gaps in production access | In the main compartment, a team has a coordinator, workers, shared state and access to other teams through a board. Some roles have dedicated checkers. Teams can start teams. | METR's main compartment excluded pretraining and fine-tuning. It learned of a separate autonomous experiment system late and did not inspect its traffic. The internal fleet and the experiment system are different populations. |
| [Anthropic team scaling study](https://www.anthropic.com/institute/scaling-agents), figures 9–12 | Extra agents helped at different rates across 14 tests. In one mathematical test a team built a queue for missing lemmas to reduce duplicated work. | A fitted speed exponent of 0.38–0.91 measures time to a score in those tests. It cannot predict cost per accepted MARR answer. The queue is one observed solution. |

### Why each mechanism exists

The first column describes reported mechanisms. The explanations in the middle column are design inferences. The last column applies them to a framework whose expensive resources include researcher context, verifier attention and the authorized round.

| Mechanism | Problem it can solve, and how it can fail | MARR decision |
| --- | --- | --- |
| One coordinator represents a team | People can state a goal without routing every message. A single coordinator can also become a serial relay or lose qualifications in summaries. | A researcher owns a problem and can request prerequisites. Its descendants do the same. Keep two decision roles. A graph edge routes the original result. |
| Separate worker contexts and shared project memory | Workers get room to explore conflicting hypotheses. Persistent state keeps discoveries alive across context resets. Copying all messages back into every context destroys the separation. | Use a graph of questions, immutable evidence by digest and paged reads. Researchers discover questions before receiving answers. Existing archive imports still require explicit selection and replay. |
| Communication across teams | Teams can discover common needs before duplicating experiments. A public answer can anchor other researchers or drown out contrary evidence. | Show at most one relevant question on the first research turn. Keep the verifier outside automatic discovery. A researcher must request the edge and justify it. |
| Specialists, checkers and verifiers | Early diagnostics help correct a small mistake before it spreads. A monitor and an author can still share a blind spot. | Keep syntax checks, calibration, regression cases and repair local. Use a separate decision after execution to assess scientific relevance. A valid calculation can be an inadequate test. |
| Concurrent experiments and shared infrastructure | Independent branches can overlap. A shared GPU, review slot or account can still serialize the critical path. More workers can also waste resources on duplicate tasks. | Release slots on completion. Preserve one verifier identity and the ledger. Wait for reservations to settle before treating a shortfall as final. Subscription dispatch stays serial. |
| Project boundaries and oversight | Access to more tools raises the cost of a bad decision. In its [control assessment](https://metr.org/blog/2026-12-22-anthropic-control-assessment/), METR tested whether controls could fail under an assumed motive. | Keep artifacts inert, checks restricted and allowances external to the agent. Trusted study programs run with user privileges. The peer filter controls relevance, not authorization. |
| Agents improving their own coordination | A repeated pattern can justify a new tool. The system also needs stable evaluation criteria to distinguish improvement from reward seeking. | Test changes on the same input and criterion, record adverse cases and replay. Keep changes to the runtime and acceptance rules subject to human review. |

A useful counterweight is Anthropic's [study of group errors](https://www.anthropic.com/research/multiagent-systems). Agents sometimes converge on shared but misleading information while failing to incorporate decisive private facts. A popular result can be a single mistake with many descendants. The [December account of research automation](https://www.anthropic.com/research/ai-changing-ai-research) also separates carrying out experiments from deciding which ideas deserve investment. Neither message volume nor how many agents a system starts measures scientific progress.

## What was already possible?

The baseline already merged identical requests using level, goal (including data and any pinned contract) and validation target. It allowed several parents, returned terminal outcomes, exposed the graph through `read`, kept negative evidence and replayed explicitly imported work. A model could read the graph, fetch a node and reconstruct its exact request. Removing a ban would achieve little because no such ban existed. Reconstructing the request costs turns and small wording differences create separate work.

The second bottleneck was a real constraint. The scheduler awaited an entire batch before admitting more work. An unrelated slow researcher could thus delay a ready review. A concurrent reservation could also make the remaining allowance appear insufficient even though most of that reservation would soon be released.

### One example, two independent decisions

A parent asks for the largest regional count and the population outside that region. The second investigator notices that the first question supplies the quantity it needs. It can ask for that result while the first investigator is still working.

```mermaid
flowchart TD
    A["Population split"] --> B["P1 · largest count"]
    A --> C["P2 · other regions"]
    C -->|"need with ID and reason"| B
    B --> D["Check maximum"]
    D --> E["Review maximum"]
    E -->|"Accepted input"| F["Compute remainder"]
    E -->|"Objection"| B
    F --> G["Check and review remainder"]
    G --> H["Check and review split"]
    E --> H
```

Each arrow that adds a prerequisite is explicit. The diagram shows the successful path and one objection. If P1 stops, P2 receives the reason and can calculate the answer another way. If P1 is `known`, its literature remains distinguishable from a computation. P1 can never accept P2 on its own authority.

## Changes by layer

| Layer | Mechanism | Invariant or counterexample |
| --- | --- | --- |
| Conceptual | The graph doubles as a directory of open questions and completed work. | Similar text may mean different units, populations or quantifiers. The engine never infers equivalence from similarity. |
| Heuristic | [Peers](../marr/peers.py) compares adjacent case-folded word pairs in an earlier question with the current question and criterion. It ranks by intersection over union, preferring a solved item on a tie, then a stable ID. | Restrict automatic hints to ordinary problems with identical canonical data. Exclude self, ancestors and existing direct dependencies. Looking backward reduces reciprocal suggestions. Single words, paraphrases and languages without word boundaries can be missed. |
| Protocol | [Researchers](../marr/decisions.py) use `need` with ID and reason. The engine expands the saved question, criterion and pinned check before normal cycle and identity checks. | No patches on links, no relabeling a method, no cross-input shortcut. An invalid item prevents the whole edge batch. The exact-target validation path remains available. |
| Delivery | [Delivery](../marr/delivery.py) sends reads and evidence first, then the scope and assumptions of solved dependencies when space permits, then the optional peer. | Check both source bytes and the serialized request including conditional instructions. Leave out an optional object if it cannot fit. Full records remain readable by ID. |
| Execution | [Research.schedule](../marr/engine.py) tracks active problems and occupied identities, and refills a slot when a decision finishes. [Round.invoke](../marr/rounds.py) waits out temporary contention. | No concurrent turns for a single problem or identity. Reviews have priority. No preemption. The same author handles corrections in the round. A stop drains admitted work before checkpointing. |
| Evidence | Each new parent attempt with solved prerequisites carries their review bindings. [Replay](../marr/archive.py) verifies the references and checks every certificate. | A reused node counts once. Swapping a premise while retaining the original parent review fails. Digests detect inconsistencies. They do not authenticate authorship or prove that the cited lemma implies the conclusion. |
| Observability | `usage.peer_hints` counts delivered hints, `usage.peer_links` counts explicit ID edges. A `link` event identifies the source and its state. | A link can come from reading the tree. Neither metric estimates calls saved. Multiple parents are visible in the existing monitor. |

There is a deliberate asymmetry. Discovery can be approximate and cheap. Committing a dependency is exact and auditable. A researcher can decline the hint, read a different question, request the same work in full or solve the task directly. Read permission within one graph already covered all nodes. Private work requiring separate access policy belongs in separate investigations.

### Scheduling and the critical path

If a slow branch takes time S, a fast one takes F, and the first review takes V, a batch barrier can delay that review until time max(S, F). When F is smaller, a free verifier can start at F and overlap up to min(V, S − F) with the slow branch. Actual savings depend on readiness and the remaining critical path. One worker, a saturated verifier, synchronous certificate execution or a serial plan can remove the opportunity.

The scheduler never spends against an anticipated refund. When another request holds a reservation and the next request cannot fit, the waiting turn retries delivery after settlement. If usage is missing, no new request is admitted. When the actual allowance is exhausted the round pauses. A CLI estimate still cannot serve as a hard provider billing limit. A waiting decision occupies a slot, and this implementation does not optimize packing of requests into the remaining allowance.

## What changed in the census controls?

These are finite offline exercises using the [published Chilean census counts](../problems/census-coverage/problem.json). The programs compute the answer and a verifier recalculates from sorted counts. Each result passed archive replay. Calls include research and verification decisions. Input bytes sum canonical JSON context plus role guidance encoded as UTF-8. They exclude transport, model output, and private traces. No conversion to tokens or money is justified.

| Serial control | Calls before → after | Certificates | Input bytes before → after | Interpretation |
| --- | ---: | ---: | ---: | --- |
| Original census question | 2 → 2 | 1 → 1 | 5,418 → 5,418 | No direct-path overhead |
| Largest minus smallest | 7 → 7 | 3 → 3 | 11,149 → 11,393 | Independent tasks. Additional scope cost 244 bytes. |
| Reworded maximum, link when available | 10 → 8 | 4 → 3 | 15,084 → 13,226 | One shared calculation. Answer [7,400,741, 11,079,691] preserved. |
| Same question, ignore the hint | 10 → 10 | 4 → 4 | 15,084 → 15,964 | Hints and scope add 880 bytes without saving a call. |

The control deliberately uses a decision policy that recognizes the exact maximum question and success criterion. It tests the mechanism. It cannot estimate how frequently a model will select the correct link, nor whether an LLM would have decomposed this small task in the first place. The simple direct solution is preferable for these data. In the linked comparison with the baseline, the decrease was 20% in calls and 12.3% in input bytes. Counting only successful links would hide the cost of unused information.

Separately, [dispatch tests](../tests/test_dispatch.py) synchronize a slow researcher with a ready review. They also exercise real envelope checks with local transport and specified usage fixtures. The original scheduler paused on both the overlap probe and the temporary-reservation probe. The new one completed both. This establishes an ordering property and correct settlement, not a wall-clock estimate.

### Reproduction

From the changed checkout on a POSIX shell, with the base commit available locally, run the same control code against both packages. A temporary directory holds the original package. No provider or network access is required.

```sh
base=$(mktemp -d)
git archive 3c6e7aeca51a1a6bd7eb49f8dcd18c2771fccb06 | tar -x -C "$base"
PYTHONPATH="$base" python tests/measure_coordination.py
PYTHONPATH="$PWD" python tests/measure_coordination.py
python -m unittest discover -s tests -v
```

A separate 13-node Fibonacci check exposed a pre-existing replay failure. The writer emitted an array with P9 before P10, then the reader rebuilt it from object keys ordered P10 before P9. The updated reader validates and restores the recorded order. The [round-trip test](../tests/test_v1.py) pauses before consuming the affected pair, resumes and replays F(12) = 144.

The [peer tests](../tests/test_peers.py) cover live and completed links, invalid batches, conflicting criteria, method isolation, dead ends, replay after tampering, resumption and tight admission. The funding tests use local transport only. No provider model, subscription or benchmark campaign was run.

## What would change the design?

- **Too many ignored hints.** Compare matched runs with automatic hints enabled and suppressed, keeping explicit ID links available in both. Track reviewed answers, duplicated work, input and output tokens, latency, and incorrect scope transfers. If hints lose on verified answers per token, leave discovery on demand.
- **One verifier becomes the bottleneck.** Measure ready-to-review wait time separately from time spent computing checks. Only consider additional review slots if this wait dominates, with distinct identities and unchanged admission rules.
- **A shared mistake spreads.** Test near matches with changed units, a missing qualifier, a contradictory source and a weak passing check. Require the parent verifier to assess the implication. Multiple paths through one proof supply one source of support.
- **Long investigations lose relevant work.** Measure missed links before adding a search service. A better ranker can replace the lexical one without changing what a link means. Unrestricted messaging, automatic cross-run imports and a standing planning agent would all introduce costs and trust assumptions the current evidence does not justify.

Human review should focus on whether the first-turn hint earns its input cost in real model runs, and whether users of prior readers can upgrade before exchanging new multi-problem archives. See the [wire protocol](protocol.md#linking-existing-work) for compatibility details.

## Can MARR evaluate its own coordination?

The first paired study caught a real failure. Reusing a whole population split reduced the recorded work from eight decisions to one. The comparison returned `inconclusive`. Only the maximum problem had stated that the supplied census boundaries applied. The original root omitted the qualification, and importing its answer alone lost that information.

The correction collects assumptions from reviewed premises in dependency order. A shared premise contributes each assumption once. The new verifier sees the collected set. With the same comparison rule, the replayed answer and assumptions now match. The [regression test](../tests/test_memory.py) also checks the next generation of reuse.

### Three changes that can be tested separately

1. A selected set of archives becomes persistent memory. A manifest points to immutable runs a researcher chose. Repeated use replays those sources. There is no automatic search over unrelated files. The receiving investigation still needs the exact obligation, including the check, and a new independent review. A candidate carries its evidence and explicit references. The previous run remains the source for the original dependency graph.
2. Disagreement becomes a question. Two distinct regional counts can both satisfy a request for any region. Even opposite Boolean answers can be valid if each author may choose a different region before testing whether it exceeds the mean. The memory index suppresses automatic transfer and identifies the sources to inspect. The next researcher retains responsibility for the answer. Follow-up work needs its own authorization.
3. Scheduling uses the number of parents waiting for just one result. Each such parent adds the equivalent of one waiting decision. Older work wins ties within a role. [Two order tests](../tests/test_priority.py) cover both early release and a shared researcher requesting another read while a sibling waits. Neither establishes a latency gain.

### Paired census controls

Run the same current engine on both sides. This isolates the suggestion from the other changes between the main branch and this PR. Automatic suggestions are controlled with `--no-peer-hints` or `Research(..., peer_hints=False)`. The researcher remains free to link existing nodes by ID.

```sh
PYTHONPATH="$PWD" python tests/measure_coordination.py --pairs
```

| Intervention | Decisions | Decision input bytes | Paired verdict |
| --- | ---: | ---: | --- |
| Enable a suggestion the researcher follows | 10 → 8 | 15,670 → 13,226 | Lower |
| Enable the same suggestion when ignored | 10 → 10 | 15,670 → 15,964 | Higher |
| Reuse an existing maximum with suggestions on | 8 → 7 | 13,226 → 12,566 | Lower |
| Reuse the complete prior answer | 8 → 1 | 13,226 → 2,115 | Lower |

Both the direct and the split exercises use local programs with zero provider tokens and zero web requests. The policies deliberately exercise the two responses to a hint. Real model behavior remains unmeasured. Preparing the maximum alone cost two calls and 2,616 bytes. Preparing it solely for one use therefore costs nine calls and 15,182 bytes in total. At the observed marginal rates, three uses are needed to save calls and four to save input bytes. Archive replay and comparison also take local compute. Repeating the complete answer measures retrieval and renewed review of the exact same result.

### What the comparison establishes

[The comparison](../marr/comparison/__init__.py) checks both archives and requires the same initial question, criterion, input data and any fixed rule. It sums each investigation’s recorded calls, decision bytes, reported tokens and searches across its funding rounds. The comparison has its own fixed predicate, separate local [researcher](../marr/comparison/researcher.py) and [verifier](../marr/comparison/verifier.py), evidence, report and replayable certificate. It cannot modify the engine, change a budget or merge a proposal.

- `lower` or `higher` requires a strict change in at least one coordinate with none going the other way. `mixed` records a tradeoff. `equal` records a tie.
- `inconclusive` preserves incomplete work, missing measurements and changes in the answer, root check, set of assumptions or recorded settings profiles. The suggestion switch is the deliberate exception to settings equality. A missing cost is represented by -1. Older versions without decision byte counts therefore cannot establish a gain.
- The report describes the observed pair. Inputs and programs behind a custom Python adapter, provider changes, the cost of creating earlier archives, time, financial cost and correctness outside the checked scope still need separate examination. An identical answer can still be wrong. The archive digest detects changes relative to a trusted fingerprint. It does not establish authorship.

Use the [offline walkthrough](../README.md#test-whether-reuse-helped) to retain a comparison for inspection. To evaluate a proposed policy, hold the programs and data fixed, include unsolved trials and record the cost of building memory separately. A collection of successful pairs alone will overstate usefulness.
