# Finding a way to check a claim

A validation method answers a question about evidence. How would a program distinguish a valid answer from a plausible failure? A fresh validator specifies the method before solution search or requests another problem to find it. A method problem can ask for its own validation. At each level, commit the calibration before designing the method it will assess.

A calibration tests a proposed method on positive cases and relevant negatives. Exceptions are inconclusive. Passing examples alone cannot prove the method captures the original question. The independent verifier must judge scope, assumptions and false positives. Each accepted method survives as a finding even if the parent never finishes.

## Inspect a run

```sh
marr findings RESULTS
marr replay PROBLEM_JSON RESULTS
marr pin PROBLEM_JSON RESULTS NEW_PROBLEM_JSON
```

Findings include completed witnesses and reviewed method problems across the graph. Replay requires a solved root. Pin exports only a rule with a reviewed alternative and a rejected negative control. Inspect it before a separate run. Each solution records how its rule was obtained. An input rule is fixed. A proposed, imported or dependency-derived rule warrants particular scrutiny. A solved status reports the passing computation and independent acceptance within that scope.

## Use earlier work

- `--resume RESULTS` restores a paused or abandoned investigation under a fresh allowance. The previous archive stays intact.
- `marr memory RESULTS ... --out runs/memory.json` saves a local list of selected format 5 archives under the file’s parent directory. `--memory runs/memory.json` loads them for a study or run. Each source is replayed and checked against its fingerprint. Select only archives approved for the destination provider. Keep the list private. The file contains relative paths and fingerprints.
- `--reuse RESULTS` imports replayed witnesses for matching problems and methods. Each use receives a new check and independent decision. V1 inputs include original evidence by digest.
- `--reuse-methods RESULTS` offers replayed validators from direct answers or calibrated method problems on the same target. A recorded failure on an equivalent alternative in any selected archive withholds the same rule for that target. A fixed input rule always wins.
- `--regressions-from RESULTS/regressions.json` rechecks known false positives. Inspect the records first. Use `--dispute ID` to request independent reconsideration of a specific imported judgment. An unresolved negative blocks the proposed method.

When multiple imports disagree, MARR withholds the affected witnesses. It compares declared assumptions and answers under the same question, data, criterion and rule. For opposite Boolean answers it also checks across methods for the same question. Multiple valid witnesses can exist. Review the source IDs from `marr memory` before choosing a narrower set. A new investigation can compute its own answer independently. Conflicting imported methods also fall back to fresh work. Explicit method and regression imports remain separate choices.

## Answer structure

Declare a closed `answer_schema` at the top of a problem when the response format matters. It remains fixed across repairs, imports, dependencies on validation and replay. This example accepts an integer and a variable-length list of integer triples.

```json
{
  "answer_schema": {
    "extra": "int",
    "policy": [["int", "int", "int"]]
  }
}
```

Objects require exactly the listed fields at every depth. A one-item list repeats its item zero or more times. Longer lists describe fixed rows. The leaves are `int` and `str`. A top-level `bool` is available for claims. The standalone certificate checks the original type before converting a Boolean claim to 1 or 0. Use the mathematical rule for value ranges, nonempty routes, relationships between fields and the objective.

Without a fixed schema a validator can propose `contract.answer_schema` on a direct rule. Supply the schema on the target when asking a dependency for a method. Calibration tests the method itself. The benchmark applies declared schemas before scoring each arm. A format error fails the answer but cannot substitute for a semantic negative control. Existing questions without a schema retain their previous behavior. MARR never infers fields from free text or the first candidate.

## What may be reused

A successful result records `validation_scope` separately from the rule's origin and the target fingerprint.

| Scope | Evidence | Permitted use |
| --- | --- | --- |
| `witness` | The reviewed answer passed. A new direct design supports that answer alone. | Replay or offer the same witness for a fresh check and review. |
| `validator` | A distinct valid alternative also passed and a relevant negative failed. | Offer the rule on the same target. A new candidate still needs a check and review. |

For new agent designs, a control chosen after seeing a solution can challenge that witness but cannot establish independent calibration for reuse. Seek a calibrated method through a validation dependency. Pinned rules and the historical study interface retain their alternative-control protocol. When providing an alternative, the verifier explains why the second answer is valid. The engine substitutes that answer with identical evidence, assumptions, data and rule. It records a failed alternative as a limit on reuse. A malformed control or execution error returns to the author for correction. Reviewers should reject a method outright if the failed alternative undermines the original proof. The engine can test how a predicate behaves. The independent reviewer judges whether the alternative preserves the original criterion.

For a calibration, promotion needs two distinct passing examples and a rejected example on the actual target data within its declared schema. Other examples can inform the review but cannot earn promotion. Earlier archives remain available as evidence. Archives without scope records cannot supply standalone validators. Passing these finite tests does not establish correctness on every possible input.

## Executable methods

A wide top-level conjunction can be checked one clause at a time. MARR preserves the original predicate and short-circuit order. Each independent clause must pass the same restricted grammar, reference the answer and fit the interpreter's syntax bound. All clauses share the same execution counter. Disjunctions and nested expressions keep their original grouping. Ordinary checks retain their byte-for-byte certificate format.

Every contract has a `kind` and a nonempty `format`. A level-zero `python` contract also has a restricted boolean `predicate` on `data` and `answer`. The author sees a compact grammar when proposing a new method. Detailed limits, adapters and witness types are available through `{"read":"formats"}`. For instance, write `isint(answer) and answer * answer == data['area']` to test an integer square root of an exact square. The predicate language has `isint` and multiplication. It excludes `isinstance` and exponentiation. Higher levels use `calibration` contracts containing 2 to 24 cases with `data`, `answer` and boolean `expected`. Both outcomes must occur. Nested calibration can test methods as answers.

For a compact answer with a separate witness use `claim`. MARR passes the checker a bounded object containing `value`, `evidence` and `refs`. See the [factor example](protocol.md#researcher). Large files can support independent review by reference. A predicate that checks only a reference cannot establish the contents of that file. The frozen certificate format admits levels 0 through 12, with separate syntax, payload and computation bounds. Ordinary problem nesting is independent of these limits.

### Choosing the scope of a check

Ask which relevant failure could pass. For a minimum, a feasible route excludes impossibility but still allows a longer route. A matching lower bound rules out a shorter route. An arithmetic comparison with the proposed number alone explains neither. A fixed instance can have a sound proof without accepting altered inputs. A syntactic requirement to mention `data` would miss that distinction.

If the answer is sound but its test is inadequate, reject with `invalid_method` and explain the gap. Repair the contract directly or investigate validation as a dependency. MARR enforces execution and separate review. The verifier still judges mathematical relevance. A passing execution cannot settle that judgment.

### Sizing the evidence

The [delivery window](protocol.md#correction-and-retrieval) governs communication. The 16 KiB default can carry a modest source file in one decision while keeping large collections out of routine prompts. Tune it for the model and allowance. These are separate boundaries.

| Boundary | Scope | When it is reached |
| --- | --- | --- |
| Working window or admission headroom | Supporting bytes in the current decision | Keep the reference and fetch a range if needed. |
| Agent reply | 512000 encoded JSON bytes | Split supporting files across decisions and reuse their IDs. |
| Trusted interpreter | 16384 characters per witness string, 8192 predicate characters, 1200 syntax nodes per independent top-level `and` clause, 300000 shared evaluation steps | Supply a compact witness or investigate a different proof. |
| Contract and certificate | 160000 and 512000 encoded bytes respectively | Keep the material needed for executable checks in the certificate and preserve supplementary material by reference. |

A 100 KiB trace may be valuable for review. Keep it as an artifact and pass a small witness to the predicate. A digest identifies a file. The predicate can establish facts about its contents only through actual checked data.

### Finite directed graphs

The graph method is `{"kind":"shortest_path","format":"Route and integer lower bound"}`. Its scope is a finite directed graph with nonnegative integer weights.

| Field | Meaning |
| --- | --- |
| `data.vertices` | Number of vertices from 1 through 100,000, indexed from zero |
| `data.edges` | List of triples `[u, v, weight]`. Parallel arcs use the smallest weight. |
| `data.starts`, `data.ends` | Nonempty lists of admissible origins and destinations |
| `answer.distance`, `answer.path` | Total cost and a nonempty list of vertices connecting an origin to a destination |
| `answer.potential` | One integer per vertex giving a lower bound |

The path must cost exactly the reported distance. The potential must be at most zero at every origin and at least the claimed distance at every destination. Each edge may increase the potential by at most its cost. Summing along any admissible path shows it must cost at least the claimed distance. Together these checks establish optimality on the supplied graph. They cannot establish that the graph matches a real network.

The [integration tests](../tests/test_validation.py) compute minimum transfers on the published Santiago Metro line graph. They check a route against an invalid bound and a changed network, then exercise nested calibration. Separate coverage tests recover a reviewed method after budget exhaustion and two checked subcases after a weak parent rule fails.

## Extending the trusted checker

The installed [registry](../marr/validation.py) maps a fixed name to a description, `validate(spec)` and `check(machine, spec, data, answer)`. Validate structure, bound the work and return a boolean for a definite verdict. Raise `Invalid` for malformed input or an inconclusive check. Test positive and negative cases, errors, calibration and replay. A new adapter requires a reviewed package change. An agent can propose an implementation as an inert artifact.

The compiler embeds trusted local source only. The verifier regenerates the bytes before running the isolated process. A contract cannot supply a command, module path or executable attachment. Python-only certificates retain the original kernel bytes. Changes to embedded implementations can affect reproducibility, so preserve the exact MARR revision used for a study. The package ships no Lean toolchain or general simulator. Domain assumptions, measurement validity and external replication require separate evidence.

## Additional bounded witnesses

These contracts accept only `kind` and `format`. They work as direct checks and as answers to calibration problems. Ask for `{"read":"formats"}` for the witness shapes. The compiler includes the additional implementations only when required. Original Python and shortest-path certificates keep their existing byte representation.

| Kind | Input and answer | Limit of the conclusion |
| --- | --- | --- |
| `paired_sign` | `differences` contains up to 1,024 signed integer pairs' differences. Return `positive`, `negative` and `p` as a reduced numerator-denominator pair. | Exact two-sided sign test, excluding zeros. A fair, independent sign model is an assumption for the reviewer. All ties are inconclusive. |
| `linear_trace` | Provide a square integer `matrix`, an `initial` vector and `steps`. Return every state including the initial one. | Verifies the deterministic recurrence, up to 32 dimensions and 256 transitions. It cannot establish model fit to real observations. |
| `evidence_table` | Each row in `sources` has a distinct `id`, a `group` and a `stance` of support, oppose or unclear. Return each group's sorted distinct stances. | Checks a supplied coding table, preserving dissent. Source authenticity, independence, coding and external validity remain review questions. This cannot produce a literature consensus by itself. |
| `natural_fold` | Provide `op` of sum or product and 1–64 integer `terms` between 0 and 1,000,000. Return an integer. | Computes the closed expression. A separate Lean 4 theorem can check the equality. |

### Lean 4 cross-check

After solving a question with a pinned `natural_fold` contract, run the following.

```sh
marr lean problem.json runs/result --out Result.lean
lean Result.lean
```

The exporter replays the result and emits only bounded decimal literals, natural-number operations and a fixed proof. The generic archive reader never executes Lean code. Export alone returns `lean_checked=false`. The separate Lean process must succeed to claim a formal cross-check. CI runs `python tools/check_lean.py` with a pinned Lean toolchain on both operations and requires both false equalities to fail. This covers closed arithmetic, not arbitrary theorem proving. No external tool is required for ordinary Python replay.
