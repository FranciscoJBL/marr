# MARR 1.0 protocol

## Problems and decisions

Input has nonempty `problem` and `success` strings, optional bounded `data`, an optional [answer schema](validation.md#answer-structure) named `answer_schema` and an optional pinned `contract`. Each role returns one JSON object. The [decision instructions](../marr/decisions.py) describe the current decision. When proposing a check, the validator sees the kernel vocabulary immediately. Request extended syntax and representation limits with `{"read":"formats"}`. A supplied input contract stays pinned.

Problem and success text have no character quota. Use `marr run question.json --data-file table.json` to attach JSON data explicitly to a fresh question without inline data. MARR writes the expanded `problem.json` into the run for replay. A path inside a question never causes a file read. Avoid sensitive content in input and evidence. Duplicate object keys and nonfinite numbers fail before dispatch. The executable check still has [interpreter limits](validation.md) and the request must fit the authorized budget.

### Validator

The first model or host decision on an unpinned question designs the test. A reviewed imported method can already fill this role. A validator sees the question, its own design prerequisites and any blind revision guidance. It cannot request the tree, parent solution or searcher's evidence. For the README question a one-sided test could be

```json
{
  "hypothesis": "The input is prime.",
  "falsifier": "An integer strictly between 1 and n divides n.",
  "scope": "A proper factor proves compositeness. Failure to find one leaves primality open.",
  "contract": {
    "kind": "claim",
    "format": "A negative verdict with a proper factor",
    "predicate": "answer['value'] == 0 and 1 < answer['evidence']['factor'] < data['n'] and data['n'] % answer['evidence']['factor'] == 0"
  }
}
```

A direct observation can replace `contract` with `"measure":"sum(data['counts'])"` for a question about a total. The expression may also return a bounded string, list or object. Boolean results use a `bool` goal schema. MARR records the design, evaluates the restricted data-only expression, checks the result and requests independent review without a researcher call. A decision combining design and answer is rejected. An inconclusive measurement returns for redesign. A method problem uses calibration instead.

For a direct measurement, MARR can derive the hypothesis from the success criterion, the scope from the supplied question and the falsifier from disagreement with the declared calculation. Supply any of those strings to override the defaults before evaluation. A contract still needs all three. Optional `method_notes` can record `units`, `assumptions` and `limitations` as text. These notes and design references are context only.

A design request may combine `need` with an `obstacle` string or an object containing `category` and `reason`. Use `spec:PARENT_ID` to read the public specification. A validator may establish a second retrieval criterion by adding `"exploratory":true` to a search with all three criteria. Subsequent exploratory searches keep that flag. Exploratory results are listed separately and cannot certify a known result. Both paths charge the same search allowance.

### Researcher

Use the committed rule. A researcher can expose a gap with `{"invalid_method":"explain the gap"}` or give the evidence.

```json
{"answer":false,"evidence":{"factor":2,"quotient":9137}}
```

Keep the decision in structured fields of `answer` and supporting prose in its sibling `evidence`. A nonempty string inside `answer` could contradict every computed value and still pass a length check. The `claim` adapter gives the restricted predicate a dictionary containing `value`, `evidence` and `refs`. Boolean verdicts are represented as 1 and 0 in that dictionary. The report preserves the original JSON answer. A `python` predicate instead checks the raw bounded answer. A proposed one-sided method may establish a negative answer by exhibiting a factor. It cannot certify primality on failure.

Evidence can be nonempty text, an object, a list, or a list of existing digest strings under `refs`. List assumptions separately under `assumptions`. Only the legacy offline interface accepts the answer before the method. An `evidence` update alone keeps the answer, assumptions and refs unless explicitly replaced. A new `answer` requires its own evidence or references. Superseded witnesses remain available by digest. The researcher may also supply a `hypothesis`, a textual `test` and an executable prediction `check` over the original answer. A failing prediction never substitutes for a verified negative answer.

### Testing a strategy

When the next decision hinges on a prediction, return a separate decision before starting exploratory work. Give a neutral measurement that can succeed regardless of the prediction. For example, when choosing a route, first measure the carrying capacity of a bridge.

```json
{
  "hypothesis": "The bridge can carry the full shipment in one trip.",
  "test": {
    "problem": "What is the current load rating of the bridge in the supplied inspection data?",
    "success": "Return an integer number of kilograms and identify the applicable inspection."
  },
  "check": "answer >= data['shipment_kg']"
}
```

The object-valued `test` is an ordinary problem with its own success criterion, inherited or explicit data and its own validation design. Its identity, cycle checks, spending and review work like any other dependency. The child receives the question without the parent's proposed answer or predicate in its instructions. A measurement may itself require another test. Use ordinary `need` for prerequisites without a prediction.

The engine applies `check` to the child's reviewed answer and data (boolean answers become 1 or 0). It records the subject ID, result and review binding before the next parent decision. A failed predicate refutes only the prediction. Errors, unsupported checks at evaluation time and missing reviewed answers are inconclusive. An invalid proposal goes back for repair before any child is created. The parent still needs its own evidence and independent review. The original text-valued `test` continues to describe a prediction about the final answer.

For a measurement, accept a valid observation on either side of a target in the data unless the measurement itself requires meeting it. In the bridge example a reviewed load rating below the shipment weight answers the question and refutes the prediction.

The child can return an integer or an object such as `{"value":850,"inspection":"A"}`. In a prediction only, a direct comparison of `answer` with an integer or string can use an explicit `value` field of the same type. Other uses still see the whole answer, including `answer['inspection']`. The engine never guesses a field or parses a number from text. Boolean comparisons with 1 or 0 using `==` and `!=` are also supported. Use the boolean expression directly when possible. Certificate predicates keep their strict types.

A textual `test` with a `check` predicts the answer to the current problem. The engine evaluates it after independent acceptance. The report records the verdict and explains any conversions. Replay checks both against the accepted answer. A hypothesis without a check carries no verdict.

MARR records `Prediction v3` and the validated method when it receives a new check. A [wide conjunction](validation.md) can remain one expression. Its clauses run in order with one shared step counter, stopping at the first failure. Replay and resume retain the original rules for earlier checks, including direct predictions that recorded only the verdict.

For agent decisions, `stage` distinguishes choosing a direction from measuring an assigned question. A direct answer can finish after a test is committed. Dispatch each host decision in isolation. The engine controls transitions between replies. It cannot inspect a worker's private reasoning or enforce when a worker yields. If an unpinned certificate exhausts the interpreter or times out, the method is withdrawn and the witness retained. A cheaper equivalent method can be supplied or investigated. Input checks stay pinned.

A prediction may compare the result to a constant. An agent-authored certificate must do more. The runtime returns direct equality checks against literal labels (including combinations of those comparisons) for correction. The guard applies to new proposals, including proposed answers to method problems. It leaves user-supplied checks and historical archives intact. This narrow diagnostic cannot detect every weak predicate. The independent verifier must still examine the method and its scope.

### Prerequisites

```json
{
  "need": [
    {"problem": "Find a feasible route.", "success": "Return an admissible path and cost.", "why": "Establish an upper bound."},
    {"problem": "Find a matching lower bound.", "success": "Give a feasible potential.", "why": "Prove minimality."}
  ]
}
```

A child inherits the supplied data unless the request sets `data`. A live parent cannot supply the child's test. The parent receives summaries and can inspect a complete record by ID. During design, for a validation problem use `{"need":[{"purpose":"validation","why":"Optimality needs a test."}]}`. A validation child receives the original target without a proposed solution. Its validator commits calibration cases before its researcher proposes a method. A reviewed method can check a retained candidate without another parent decision. It can in turn request validation of that calibration. See [validation](validation.md).

If evidence excludes only the current approach, ask for the smallest remaining prerequisite with `need` as soon as it is clear. Give its constraint and the evidence in `why`. For example, if every route using a particular bridge exceeds the load limit, the remaining question might be whether another crossing can carry the load. A single failed route is insufficient to establish that condition. Resolve directly when possible.

A researcher sending both `dead_end` and `need` reports a blocked approach and requests work in the current round. The engine includes the obstacle in each request's `why` and applies the ordinary dependency checks, including cycle checks. Invalid requests go back for repair. The parent receives the rationale when the evidence window permits and can always read its own node by ID. A rationale is context, never a verified premise. No new time, tokens or agents are granted.

Return `{"dead_end":"The available observations cannot distinguish the alternatives."}` alone when there is no feasible next step. A parent receives the explanation. On a model or host run, a root stop first enters `assessing`. The verifier sees the obstacle and recent work. Return `{"accept":false,"reason":"...","next_step":"..."}` to continue in the current round, or `{"accept":true,"reason":"...","missing":"..."}` to record an unresolved blocker. A pause while assessing preserves the pending review. A reviewed dead end may be reopened with new resources. The token budget is a ceiling. Remaining funds alone do not establish a viable next step.

### Linking existing work

A researcher can request an existing ordinary problem in this investigation by its ID. Explain how the result would affect the current decision.

```json
{"need":[{"id":"P1","why":"Subtract the largest count from the total to compute the remainder."}]}
```

The shortcut requires identical input data. Use only `id` and `why`. It preserves the source's complete question, criterion and any fixed method. The runtime expands the request into an ordinary edge, checks the whole batch before adding edges, and rejects unknown, repeated, circular or cross-scope links. Method problems use the exact-target validation request. An explicit new problem may still supply different data.

On a first research decision the optional `peer` object identifies one earlier question on the same data. It carries `id`, `status`, `problem`, `success` and a boolean `pinned`. It contains no proposed answer, proof, review or private messages. Inspect `{"read":"P1"}` for details or `{"read":"tree"}` to find other work. Hints are untrusted. Check units, domain, quantifiers and assumptions before using a result. The hint is omitted during review and when higher-priority evidence or the provider envelope leaves insufficient space.

An active dependency is awaited. A solved dependency returns its summary, with `scope.success` and `scope.assumptions` when they fit. Missing scope can be retrieved by ID. A dead end or a known result can inform a decision, but neither enters the list of solved premises. The parent still needs its own check and independent review. See the [design comparison and controls](agent-coordination.md).

### Verifier

A passing computation triggers a separate decision with the question, contract, candidate, evidence references, validation result, attachments and dependency summaries. Read more evidence as needed. Explain which relevant failure the method excludes. Challenge a check that merely restates the proposed answer, even if the answer happens to be correct. Return `{"accept":true,"reason":"..."}` or reject with a concrete objection. On rejection, `invalid_method: true` withdraws an unpinned rule and requests a fresh blind design. An acceptance cannot also flag a method as invalid or submit a counterexample. A `counterexample` must actually pass the challenged check to be retained as a false positive. Treat imported negatives as claims subject to inspection. To overrule disputed negatives, list all their IDs in order under `resolve` and explain the decision. The separate literature phase uses the [consensus protocol](observability.md#search-and-evidence).

When `require_control` is true, acceptance also requires `negative_control`. Recompute the result independently and change a relevant value in the answer. Preserve its type and object keys. MARR substitutes the changed answer into the same contract with the original evidence. Only an explicit failed clause counts. A timeout, an exception, an unchanged answer or another passing value requires correction. Explain why the change should fail. A check that admits a genuinely wrong answer should be rejected. The accepted control is bound to the review and checked again on replay. Earlier archives and local study interfaces remain readable.

For a structured answer (list or object) when `require_control` is true and there is no direct `design`, supply a distinct valid `positive_control` with `positive_reason`, or explain in `no_alternative` why no equivalent witness is available. A scalar answer may omit this pair. A positive control always requires a negative one. Preserve the top-level type and object keys, and keep the evidence unchanged. For example, permuting independent rows of an unordered decomposition preserves its sum. Adjusting a summand without compensating elsewhere can break it.

```json
{
  "accept": true,
  "reason": "Subtracting the first summand from 13 gives the second. The negative sums to 12.",
  "negative_control": {"rows": [[6, "first"], [6, "second"]]},
  "positive_control": {"rows": [[7, "second"], [6, "first"]]},
  "positive_reason": "The two labelled rows are unchanged and their order is immaterial."
}
```

A new direct design supports the reviewed witness even if optional alternative controls pass. To qualify a new method for reuse, precommit its calibration in a validation subproblem. The engine assigns [validation scope](validation.md#what-may-be-reused). In the audit receipt, `positive_control` is true, false or null according to whether the alternative passed, failed or was absent. The archive records the actual alternative, its justification and the observed result. Replay checks the binding and reruns the controls. A review of a method problem uses its calibration cases instead of submitting additional controls.

A reviewer can reject and include a text `missing_check`. Only the investigator decides whether to request work. For disputed negatives, `resolve` accepts the exact set of IDs in any order, either as a list sharing the review reason or as an object mapping each ID to its justification. Duplicates, omissions and unexpected IDs fail. Stored resolutions follow the dispute order and are bound to the review.

The verifier records a diagnostic code, field path, step count and calibration statistics where applicable. A deadline or exhausted interpreter is inconclusive. The engine preserves the witness, keeps pinned checks fixed and can replace an inconclusive check. A rejected dependency rule is identified by content so a different reviewed rule is eligible. The configured verification deadline applies to counterexamples as well as ordinary checks.

With `--resume OLD_RUN --reopen P2` you can retry a blocked dependency after providing new resources. Repeat `--reopen` to select several IDs. The Python equivalent is `Research(resume=old_run, reopen=["P2"])`. Affected ancestors require reassessment and previous reviews remain in the history. A request with `"optional":true` allows the parent to proceed without waiting for that consultation. A previously rejected validation approach can be revisited with a `revision` describing the changed test.

### Correction and retrieval

A malformed response returns a diagnostic in `repair` to its author. If the contract alone failed, `rejected` focuses on that contract and any pending request. Keep the original criterion. Each model call uses the ordinary allowance. Repeated identical work pauses an unmetered deterministic program.

MARR stores evidence by digest. The working window controls how much supporting material accompanies one decision. It never truncates stored evidence. Recent reads, the rejected field, candidate evidence and dependency answers share the window. The runtime also checks the actual request reservation, including escaped data, instructions and output. Optional material that cannot fit stays accessible by reference. The question, current answer, contract and other required context still need to fit the round budget.

- Read the graph with `{"read":"tree"}`, a problem with `{"read":"P1"}`, or evidence by SHA-256 ID. Use `offset` and optional positive `length` in bytes. A request returns a `resource` with ID, offset, total size, `next_offset` and UTF-8 text or base64. Stop when `next_offset == size`. A page may shrink to fit the remaining allowance.
- A read can fill the window. Request a shorter `length` for adjacent pages. Recent pages appear in `previous_resources` while they fit. Include a `note` to carry key observations. Set `priority` to `answers`, `scope`, `evidence` or `requests` to choose which supporting material follows the explicit read.
- When optional history, references, dependencies or search results prevent dispatch, their visible projection may become a `{"read":"context:…","bytes":N}` pointer. Page it like evidence, in the same role, task and round. These temporary pages stay out of the shared evidence store. The original question, active test, candidate answer and review controls must still fit.
- Add `"artifacts":[{"name":"calculation.txt","text":"..."}]` or use `base64` for binary content. Use distinct portable basenames. Files stay inert. Check `artifact_budget.remaining_bytes` before sending the sum of UTF-8 or decoded file lengths. Repeated files count towards the total and resuming retains prior charges.
- To authorize local files, set `attachment_directory` to a dedicated directory containing only approved regular files named by their lowercase SHA-256. Supply `{"name":"table.csv","sha256":"…"}` in the artifact list. A matching digest imports the file without including its contents in the decision. Anyone authorized to use this directory can import a file whose digest they know.
- Search is opt-in. Send `{"search":"public query"}` by itself. See [retrieval and privacy](observability.md).

## Host-managed workers

Use `marr handoff problem.json --out RUN --brief --quiet` for a trusted host that can start fresh, isolated agents and manage its own usage. This opt-in transport starts no provider, allows no web retrieval and waits serially. It cannot enforce a provider token or subscription ceiling. Use `marr run` when those controls are required.

1. Watch `RUN/.marr/handoff/pending.json` for a new request ID and role. Dispatch a fresh worker with only that ID's `request.json`, instructions for returning a decision and the resources permitted for that task. Never forward the host conversation.
2. The worker reads `RUN/.marr/handoff/ID/request.json` and atomically renames a completed file to `response.json` beside it. Return `{"request":"ID","worker":"unique-worker-ID","reply":{...}}`. The inner object follows the normal decision protocol. Keep the mailbox private.
3. Repeat for each new request until the process exits. A stale ID, reuse across responsibilities or an explicitly configured transport timeout (`--wait-seconds`) pauses work. There is no provider fallback. The same worker can continue its own read or repair for the same task, role and phase. An optional `Handoff(..., verify_worker=callback)` can verify the worker, request ID and response envelope. Host labels alone cannot prove isolation. Authorization, worker lifecycle and metering belong to the host. Unknown costs and tokens remain null.

While a writer holds its private OS lock, `marr audit RUN` reports `running`, a null stop reason and the path to the live tree. A second process cannot resume a live run. Exiting releases the lock even after an abrupt termination. An unfinished run with a recoverable snapshot then reports `paused` and `interrupted`. Checkpoint files alone cannot establish liveness in older releases.

After dispatch, `role_requests` counts attempted calls and `role_decisions` counts decoded replies by role, including decisions later sent back for correction. Timeouts and malformed envelopes can incur charges without producing a decision. Older serial handoffs retain a reply count. Older runs without enough information report null for decisions.

Use `marr audit RUN` to recheck the saved record and see the stop reason, pending stage, roles, provider calls, remaining allowance and any reviewed blocker. Large answers and assumption lists are available by reference. Use `marr replay problem.json RUN` to also compare a successful result to an external copy of its question. Keep private traces local.

## Local programs

Place `problem.json`, `researcher.py` and `verifier.py` in a trusted directory. Run `marr study DIRECTORY --out NEW_RESULTS`. Each program runs in its own Python process with one JSON context on stdin and one JSON decision on stdout. Use `--study-seconds N` for a per-decision deadline. Zero disables the deadline for trusted local code. Stderr is excluded from the report. Programs have normal user privileges. Inspect their source before running. The engine fingerprints both programs and checks for changes.

Common context fields include `id`, `goal`, `level`, `dependencies` and available `contract` or `candidate`. Level counts method nesting. A method problem includes `target`. Researchers receive recent diagnostics and requests. Verifiers receive a `phase` of `validation` or `literature`. Examples of separate algorithms are in [the v1 tests](../tests/test_v1.py).

The Python API accepts a trusted offline object declaring `offline = True` and implementing `ask(role, model, context)`. Use `await Research(agents=programs, output=directory).run(problem)`. Custom code is responsible for its own independence and any external activity. The native chat and plan adapters meter model calls.

## Configuration

| Field | v1 behavior |
| --- | --- |
| `models`, `roles` | Allowlisted model IDs and optional `validator`, `researcher` and `verifier` assignments. Validator defaults to the researcher model in a separate context. |
| `distinct_reviewer_model` | Require distinct model IDs for author and verifier. |
| `limits.max_tokens` | Required for model work, shared across the round. Zero blocks model calls. |
| `limits.attachment_bytes` | Authorized decoded attachment bytes for the whole archive. Defaults to 16 MiB. Zero disables nonempty attachments. Use `--attachment-bytes N` on `replay` or `findings` to authorize larger local reads. Earlier archives retain their original per-file and per-response limits. |
| `limits.evidence_bytes` | Shared supporting material window. Any positive byte count. Default 16384. |
| `limits.reserve_tokens` | Optional headroom withheld from subscription admission, also set by `--reserve-tokens`. Default zero. The CLI reports after execution and may exceed the remaining balance. |
| `limits.response_bytes` | Pre-decode memory guard for HTTP or handoff responses. Default 2000000 bytes. Set it explicitly for larger envelopes. |
| `limits.study_seconds` | Per-decision local study deadline. Default 90 seconds. JSON null disables it. |
| `limits.max_agents` | Only for legacy offline programs. Model decisions have no worker-count budget. |
| `limits.max_parallel` | Maximum concurrent decisions. Default 3 for chat and offline work, 1 for subscription runs. |
| `limits.max_output_tokens` | Chat output reservation. The last reply can shrink to fit. Native subscription CLIs cannot enforce it and reject this setting before dispatch. |
| `limits.request_seconds`, `limits.verify_seconds` | Optional transport timeout and 5-second isolated proof timeout. |
| `plan_budget` | Defaults to tokens only. An explicit `{"percent":N}` adds an account restriction. |

Remove `max_depth`, `max_meta_depth`, `max_subdivisions`, `max_hypotheses`, `max_retries`, `max_repairs` and `max_subagents` from old configurations. The old `--mode` and trial limit flags are retired. The chat endpoint must accept non-streaming messages and `max_completion_tokens` and return exactly one choice with `message.content` and `usage`. Content can be a string or a sequence of text parts. A single JSON fence is optional. Ambiguous objects and duplicate terminal receipts cannot establish a decision. A CLI failure preserves its sanitized category and receipt status. Unreconciled usage stops dispatch. Supply a private `key_env` for credentials and optional `prices` per million tokens by model.

## Migrating local studies

Trusted offline studies retain two programs. Combine proposal, planning and construction in `researcher.py`. Move independent checks and challenges into `verifier.py`. Each program receives its current decision context. A partial pair or identical program files will fail before execution.

The original census, clock and Metro studies predate this interface. A small input adapter recognizes their exact input and program fingerprints. It passes the published data to the original builder and the candidate answer and data to the original reviewer. The current engine still compiles and validates the result and writes format 5. Changes to a question or program require the current two-file protocol.

For archives in formats 2–4, `marr replay` and `marr findings` check the existing record without running the original research programs. Use the historical revision to reproduce the old sequence of roles and costs. The [archived evaluation](../evaluation/README.md) deliberately loads its pinned code in separate processes.

## Archive and resume

Format 5 stores the root report at `tasks/REPORT.md` and one directory per shared problem under `tasks/subcases/Pn/`. Reports link dependencies with their reasons and local `artifacts/`. The flat directory layout avoids duplicating shared work. Logical relationships are recorded in `graph.json`. The complete checkpoint is `report.json` together with `knowledge/`, `proofs/`, task files and indexes.

Use `marr run --resume RESULTS` with a fresh provider and budget authorization, or `marr study DIRECTORY --resume RESULTS` for trusted programs. A new destination is required. The original problem, pending decisions, completed findings and prior usage survive. The previous directory retains its private conversation log. Preserve each round. Archive checks detect inconsistency and recompute certificates. They cannot authenticate authorship.

### Review compatibility

An attempt lists solved dependencies available for consultation in `consulted`. A researcher may declare a subset in `premises`. By default, solved required dependencies support the conclusion. A method supplied by a dependency is always included. The attempt stores those IDs in `dependencies` and their accepted review bindings in `premises`. Only these premises propagate assumptions. The parent's review covers that map. The reader checks both the dependency list and those bindings. This protects the recorded relationship against inconsistent edits. A malicious writer able to replace every file can recompute hashes.

New edges preserve the ordered list of requested IDs in `dependency_order`. This keeps P9 followed by P10 in the original order even though canonical JSON sorts object keys lexically. Archive inspection checks that the list contains every dependency exactly once. Original records without a list retain their previous handling.

Original format 5 records without the map still replay using their original binding. Resuming an old pending review adds the map when the reviewer decides. Earlier readers cannot validate the extended binding on new multi-problem results. Use this revision or later to exchange them. Earlier certificates are checked against the exact bundled implementation that created them. Current checks use compact UTF-8 for transport and payload sizes. Canonical identifiers retain the historical encoding.

### Controls across rounds

Each new report includes a random run ID. Copies retain it, independent trials can share the same timing, and older reports fall back to their content fingerprint. This does not authenticate independence. Search IDs continue across rounds while the search allowance resets. Boolean claim predictions see the same integer encoding as the certificate (1 or 0).

Pending candidates face the current counterexamples before another review. Reauthorize any dispute explicitly with its regression file and ID. A previously accepted dependency that now fails a control requires a new investigation. Replay also checks accepted answers against the archived controls, including explicit resolutions. This can reject previously accepted inconsistent reports. Review historical runs before reuse.

### Unexpected process exit

`marr run` and `marr study` publish a private checkpoint before dispatch. Use the ordinary `--resume ORIGINAL_DIRECTORY --out NEW_DIRECTORY` after confirming the original process has stopped. The new round requires its own explicit provider authorization. Check the account before authorizing another round. An interrupted call may be billed, pending decisions can run again and the previous remote token total stays unknown. The framework does not promise exactly-once dispatch. A present but invalid final report fails validation.

A private generation under `.marr/checkpoints` records pending tasks, completed certificates and the current graph. Unchanged evidence and proofs use hard links where available, with copying as a fallback. The latest pointer changes only after the generation is complete. Recovery runs the ordinary archive checks, including negative controls. Successful completion publishes the final report last and removes the temporary generations. These are process interruption checkpoints. They do not guarantee persistence across power loss or disk failure. Do not share the private directory.

Use `--no-checkpoints` to avoid this extra local I/O. Python callers opt in with `Research(..., checkpoints=True)`. Benchmarks and experiment pairs leave the feature off so a partially recovered trial never masquerades as fresh evidence.
