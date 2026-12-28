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

Objects require exactly the listed fields at every depth. A one-item list repeats its item zero or more times. Longer lists describe fixed rows. Leaves can be `int`, `str`, `bool`, `null`, `fraction` or `quantity`. JSON booleans and null are exact values in data and answers. A direct Python predicate sees the original types, including inside lists. A claim projects a top-level boolean value to 1 or 0 **after** the schema check. Write `isbool(x)` and `isnull(x)` to branch on the type.

Represent a fraction as a reduced integer pair with positive denominator, such as `[-3,4]`. A quantity has a fraction and a nonblank unit, for example `{"value":[-3,4],"unit":"m"}`. Check the required unit and any conversion in the rule. For a fixed precision another option is to give exact counts of a named unit, such as cents. Use `null` for a missing observation. Floating point values are excluded.

Three explicit forms add structure while keeping existing objects closed.

| Requirement | Schema |
| --- | --- |
| Exactly one integer | `{"$type":"list","items":"int","min":1,"max":1}`. Either bound may be omitted. |
| An integer and an optional note | `{"$type":"object","required":{"n":"int"},"optional":{"note":"str"}}` |
| A reading or an explicit absence | `{"$type":"variant","tag":"status","cases":{"read":{"x":"quantity"},"absent":{}}}`. The absent answer is `{"status":"absent"}`. |

Without a fixed schema a validator can propose `contract.answer_schema` on a direct rule. Supply the schema on the target when asking a dependency for a method. Calibration tests the method itself. The benchmark applies declared schemas before scoring each arm. A format error fails the answer but cannot substitute for a semantic negative control. Each named adapter checks the structural requirements of its own witnesses even without a separate schema. MARR never infers fields from free text or the first candidate.

## What may be reused

A successful result records `validation_scope` separately from the rule's origin and the target fingerprint.

| Scope | Evidence | Permitted use |
| --- | --- | --- |
| `witness` | The reviewed answer passed. A new direct design supports that answer alone. | Replay or offer the same witness for a fresh check and review. |
| `validator` | A distinct valid alternative also passed and a relevant negative failed. | Offer the rule on the same target. A new candidate still needs a check and review. |

For new agent designs, a control chosen after seeing a solution can challenge that witness but cannot establish independent calibration for reuse. Seek a calibrated method through a validation dependency. Pinned rules and the historical study interface retain their alternative-control protocol. When providing an alternative, the verifier explains why the second answer is valid. The engine substitutes that answer with identical evidence, assumptions, data and rule. It records a failed alternative as a limit on reuse. A malformed control or execution error returns to the author for correction. Reviewers should reject a method outright if the failed alternative undermines the original proof. The engine can test how a predicate behaves. The independent reviewer judges whether the alternative preserves the original criterion.

For a calibration, promotion needs two distinct passing examples and a rejected example on the actual target data within its declared schema. A claim example must be presentable with nonempty evidence and a list of known references. Distinct accepted values plus a different rejected value suffice. Two different proofs of the same value count when a negative with that value and the same references demonstrates that changing evidence alone can cause rejection. Changing only reference labels earns no extra coverage. Other examples can inform the review but cannot earn promotion. Earlier archives remain available as evidence. Archives without scope records cannot supply standalone validators. Passing these finite tests does not establish correctness on every possible input.

## Executable methods

Every contract has a `kind` and a nonempty `format`. A level-zero `python` contract also has a restricted boolean `predicate` on `data` and `answer`. The author sees a compact grammar when proposing a new method. Detailed limits, adapters and witness types are available through `{"read":"formats"}`. For instance, write `isint(answer) and answer * answer == data['area']` to test a square root of an exact square. The predicate language excludes imports, attributes, `isinstance` and exponentiation.

A wide top-level `and` or `or` keeps the original grouping and short-circuit order. The parser checks every branch, including unreachable ones. The complete rule must reference `answer`. An individual clause can check data alone. Every clause and calibration case shares one interpreter counter.

Use `in` or `not in` for list membership, text substrings, range membership and object keys. Membership distinguishes `true` from `1` inside collections. A generator can bind multiple names from one fixed-width JSON row. For example, `sum(x * n for x,n in data['rows']) == answer` charges for each binding. A malformed row is inconclusive. All names are local to the generator.

The `distinct` aggregate checks integer or text keys in a single pass. In a schedule with player numbers in `range(data['players'])`, this clause rules out a repeated unordered pair.

```python
distinct(a * data['players'] + b
         for round_ in answer for group in round_
         for a in group for b in group if a < b)
```

Check group sizes, ID ranges and uniqueness within each round separately. Each visited item and key consumes work. The [interpreter tests](../tests/test_relaxed_kernel.py) include a complete rule and a repeated pair.

Higher levels use `calibration` contracts containing cases with `data`, `answer` and boolean `expected`. Both outcomes must occur. The contract byte budget and shared work budget govern the batch size. Identical pairs with contradictory outcomes are invalid. Matching duplicates are evaluated once and reported in `calibration.duplicates`. The certificate counts distinct positive and negative pairs and the subset matching the target data. These counts describe the submitted examples. The scope check separately validates alternatives and provenance. Nested calibration can test methods as answers.

For a compact answer with a separate witness use `claim`. MARR passes the checker a bounded object containing `value`, `evidence` and `refs`. See the [factor example](protocol.md#researcher). Large files can support independent review by reference. A predicate that checks only a reference cannot establish the contents of that file. The certificate format admits levels 0 through 12, with separate syntax, payload and computation bounds. Ordinary problem nesting is independent of these limits.

### Choosing the scope of a check

Ask which relevant failure could pass. For a minimum, a feasible route excludes impossibility but still allows a longer route. A matching lower bound rules out a shorter route. An arithmetic comparison with the proposed number alone explains neither. A fixed instance can have a sound proof without accepting altered inputs. A syntactic requirement to mention `data` would miss that distinction.

If the answer is sound but its test is inadequate, reject with `invalid_method` and explain the gap. Repair the contract directly or investigate validation as a dependency. MARR enforces execution and separate review. The verifier still judges mathematical relevance. A passing execution cannot settle that judgment.

### Sizing the evidence

The [delivery window](protocol.md#correction-and-retrieval) governs communication. The 16 KiB default can carry a modest source file in one decision while keeping large collections out of routine prompts. Tune it for the model and allowance. These are separate boundaries.

| Boundary | Scope | When it is reached |
| --- | --- | --- |
| Working window or admission headroom | Supporting bytes in the current decision | Keep the reference and fetch a range if needed. |
| Attachments | Configured decoded bytes across the archive | Check the remaining allowance. A preauthorized local file can travel by digest when a transport cannot carry the bytes. |
| Trusted interpreter | 16384 characters per string, JSON depth below 32, 4096 bits per integer, 8192 predicate characters, 300000 shared evaluation steps | Supply a compact witness or investigate a different proof. |
| Contract and certificate | 160000 and 512000 compact UTF-8 bytes respectively | Keep the material needed for executable checks in the certificate and preserve supplementary material by reference. |

Nesting bounds recursive traversal. Per-scalar bounds limit the cost of individual string operations and integer arithmetic. The interpreter checks integer growth during computation. A process timeout limits wall time separately.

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

When the question allows an unreachable outcome, add `"allow_unreachable":true` to the contract before solving. An alternative witness `{"unreachable":[0,2]}` lists a nonempty set of distinct vertices containing every origin and no destination. For each edge starting in the set, its endpoint must also be in the set. By induction every reachable vertex stays inside, so no route reaches a destination.

The [integration tests](../tests/test_validation.py) compute minimum transfers on the published Santiago Metro line graph. They check a route against an invalid bound and a changed network, then exercise nested calibration. Separate coverage tests recover a reviewed method after budget exhaustion and two checked subcases after a weak parent rule fails.

## Extending the trusted checker

The installed [registry](../marr/validation.py) maps a fixed name to a description, `validate(spec)` and `check(machine, spec, data, answer)`. Validate structure, bound the work and return a boolean for a definite verdict. Raise `Invalid` for malformed input or an inconclusive check. Test positive and negative cases, errors, calibration and replay. A new adapter requires a reviewed package change. An agent can propose an implementation as an inert artifact.

The compiler embeds trusted local source only. The verifier regenerates the bytes before running the isolated process. A contract cannot supply a command, module path or executable attachment. For historical certificates the package retains frozen sources and reproduces the earlier bytes. Preserve the exact MARR revision used for a study. The package ships no Lean toolchain or general simulator. Domain assumptions, measurement validity and external replication require separate evidence.

New certificates return `accepted`, a brief `reason`, a stable `code`, a structured `path` and the number of charged `steps`. Paths use zero-based positions and full field names. For instance, `["cases",2,"answer","distance"]` points to the third example. A failed predicate identifies the first false conjunct or the entire failed disjunction. Only `rejected` indicates a definite semantic negative at level zero. A calibration disagreement is `case_mismatch`. Format errors, operational errors and resource exhaustion have separate codes. The compatibility reader translates the former two-field verdict only after reproducing the original certificate.

## Additional bounded witnesses

These contracts accept `kind` and `format`, with an optional output setting for linear simulations. They work as direct checks and as answers to calibration problems. Ask for `{"read":"formats"}` for the witness shapes. The compiler includes the additional implementations only when required. Malformed adapter answers are inconclusive even for an expected negative.

| Kind | Input and answer | Limit of the conclusion |
| --- | --- | --- |
| `paired_sign` | `differences` contains up to 1,024 signed integer pairs' differences. Return `positive`, `negative` and `p` as a reduced numerator-denominator pair. | Exact two-sided sign test, excluding zeros. A fair, independent sign model is an assumption for the reviewer. All ties are inconclusive. |
| `linear_trace` | Provide a square integer `matrix`, an `initial` vector and nonnegative `steps`. Return every state including the initial one, or declare `"output":"final"` and return the final vector only. | Both modes recalculate transitions. The shared budget charges dimension squared per step. Each resulting component must fit 4096 bits. This cannot establish model fit to real observations. |
| `evidence_table` | Each row in `sources` has a distinct `id`, a `group` and a `stance` of support, oppose or unclear. Return each group's sorted distinct stances. | Checks a supplied coding table, preserving dissent. Source authenticity, independence, coding and external validity remain review questions. This cannot produce a literature consensus by itself. |
| `integer_expression` | `data.expression` is a signed integer or an object with `op` of sum or product and recursive `terms`. Empty sum and product are 0 and 1. | All ordered intermediate results must fit 4096 bits. Only the natural-number method has a Lean exporter. |
| `natural_fold` | Provide `op` of sum or product and 1–64 integer `terms` between 0 and 1,000,000. Return an integer. | Computes the closed expression. A separate Lean 4 theorem can check the equality. |

### Lean 4 cross-check

After solving a question with a pinned `natural_fold` contract, run the following.

```sh
marr lean problem.json runs/result --out Result.lean
lean Result.lean
```

The exporter replays the result and emits only bounded decimal literals, natural-number operations and a fixed proof. The generic archive reader never executes Lean code. Export alone returns `lean_checked=false`. The separate Lean process must succeed to claim a formal cross-check. CI runs `python tools/check_lean.py` with a pinned Lean toolchain on both operations and requires both false equalities to fail. This covers closed arithmetic, not arbitrary theorem proving. No external tool is required for ordinary Python replay.
