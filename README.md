# MARR · Multi-Agent Recursive Research

[Design principle](docs/coordination.md) · Every restriction must earn its place. Remove unjustified limits. Keep spending, privacy, independent review, safe execution and evidence integrity enforceable.

**A problem is the unit of research.** Give MARR a question, a success criterion, data and a token budget. A fresh validator commits a discriminating test before any search for an answer.

The test may decide the question directly. Otherwise a researcher seeks evidence against the same criterion. A missing test or fact can become another problem with the same cycle. An independent verifier challenges passing evidence. Either polarity counts. A failed search leaves the question open. See [choosing a test](docs/architecture.md#choosing-a-test).

**Python 3.11+ · MIT · Standard-library core**

[Architecture](docs/architecture.md) · [Protocol](docs/protocol.md) · [Validation](docs/validation.md) · [Monitor](docs/observability.md) · [Budget](docs/subscriptions.md) · [Contribute](CONTRIBUTING.md) · [Studies](problems/README.md) · [Benchmark](evaluation/v1/README.md)

## Try it offline

From a trusted checkout, run the included Chilean census study.

```sh
python -m marr demo --out runs/census
python -m marr replay runs/census/problem.json runs/census
```

Two local programs compute and independently check regional population coverage. Follow the live progress link printed at launch. Open `runs/census/solution.pdf` or `runs/census/solution.html` for the result and `runs/census/.marr/monitor.html` to replay it. The demo makes zero model calls. Running `python -m marr` without arguments prints help.

Install with `python -m pip install .` in a virtual environment to use the `marr` command anywhere. Install the shared instructions for Codex, Claude Code and Gemini CLI in a trusted project with `marr skill --install .`. Reinstalling updates the previous stock instructions and preserves custom edits. Gemini can coordinate local work or an approved API. Native subscription accounting covers Codex and Claude Code.

## Find the next experiment

Use `marr reflect RUN_A RUN_B` to look for repeated work and single-setting differences in selected archives. Each proposal includes evidence, a prediction and a control. Evaluate a fresh pair with `marr reflect RUN_A RUN_B --test CONTROL TRIAL`. A run can also surface a proposal automatically when reviewing evidence takes multiple reads. MARR leaves the experiment and any policy changes to the operator. [Try the offline example](docs/reflection.md).

## Ask a question

From a coding assistant, keep the chat as coordinator. Pass only your question, criterion, data and constraints. Start independent workers with `marr run`. Ask for `--brief --quiet` to keep the conversation small. Use [host-managed workers](docs/protocol.md#host-managed-workers) only when a trusted host supplies separate agents and handles their costs. A demo or a pair of local programs cannot demonstrate model behavior.

Run `marr run` interactively or provide JSON.

```json
{
  "problem": "Is 18274 prime?",
  "success": "Establish primality or exhibit a proper divisor.",
  "data": {"n": 18274}
}
```

A validator can specify how to check a proper divisor. A researcher can then return `false` with the factor 2 and quotient 9137. A separate verifier examines the evidence. No intermediate problem is necessary.

Before sending data to a provider, review the [account setup](docs/subscriptions.md). This command deliberately pauses with zero spending authority and exit code 5. Use a fresh directory each time.

```sh
marr run --goal "Is 18274 prime?" --success "Give a proof either way" \
  --provider codex --max-tokens 0 --out runs/first
marr audit runs/first
marr findings runs/first
```

The receipt separates model calls, host decisions and offline work. It reports available tokens, the stop reason and verification status. A model researcher needs a second judgment to abandon the main question. A feasible next step continues under the same allowance. To approve a solution, the verifier must also supply a plausible wrong answer that fails the same check. To develop a reusable method, the validator can request a separate calibration problem.

Use [`answer_schema`](docs/validation.md#answer-structure) to enforce exact fields and types independently of the proof. A `witness` supports the reviewed answer. For new agent designs, reusable `validator` scope requires an independently reviewed method problem with prior calibration on the target. Only the latter can be exported as a method. See [scope and reuse](docs/validation.md#what-may-be-reused).

To resume, inspect the previous record and explicitly authorize a new allowance. The following shell variables stand for ceilings you have approved.

```sh
marr run --resume runs/first --out runs/second --provider codex \
  --max-tokens "$TOKENS"
```

Use `--provider claude` for Claude Code. Tokens are the sole default budget. Supply `--plan-percent` only for a separate account restriction. A CLI call can exceed the remaining allowance. MARR retains the reply and blocks further spending. Use provider controls for hard billing limits.

For a chat endpoint, adapt [config/chat.json](config/chat.json) privately and use `marr run problem.json --config provider.json`. For trusted local programs use `marr study DIRECTORY` with [two separate implementations](docs/protocol.md#local-programs). Inspect all code and dependencies before execution.

## Read a result

The live monitor shows the committed hypothesis, falsifier and scope. A failed check can be repaired without regenerating the candidate. MARR delivers relevant evidence within the available budget and keeps larger material readable by reference. See [evidence delivery](docs/protocol.md#correction-and-retrieval) and [what a certificate proves](docs/validation.md#choosing-the-scope-of-a-check).

Every CLI research run prints a [live monitor link](docs/observability.md) on stderr, even with `--brief --quiet`. Select an agent to inspect work, recorded messages and usage. A solved run opens on its PDF, with a web explanation, executive summary and plain-language version. Use `marr watch runs/first` for streaming or an [owner-only Codex Cloud preview](docs/observability.md#codex-cloud). Shared problems have multiple incoming links. Each problem has one report and its own attachments.

| Result | Meaning | Exit |
| --- | --- | --- |
| `solved` | The executable check passed and the verifier accepted the answer for the stated criterion. Inspect its origin and assumptions. | 0 |
| `known` | Retrieved literature passed the separate consensus review. | 2 |
| `dead_end` | The current approach has stopped. Other approaches may still succeed. | 3 |
| `paused` | Inspect the reason, completed findings and pending decision before continuing. | 5 |

Use `marr replay PROBLEM_JSON RESULTS` for a solved question. Use `marr findings RESULTS` to recheck a partial archive. A replay establishes the recorded computation. Human review still matters for the question, data, chosen test and interpretation.

A researcher can [link existing work by ID](docs/protocol.md#linking-existing-work) even while another branch is investigating it. Ready reviews can overlap unrelated work. See the [design comparison and offline measurements](docs/agent-coordination.md) for the costs, limits and archive compatibility.

## Test whether reuse helped

From the repository root, use fresh output names. These commands run offline.

```sh
python -m marr study problems/census-coverage --out runs/cold
python -m marr memory runs/cold --out runs/selection.json
python -m marr study problems/census-coverage --memory runs/selection.json --out runs/warm
python -m marr compare runs/cold runs/warm --out runs/comparison
python -m marr replay runs/comparison/problem.json runs/comparison
```

The second study repeats the check and review. The comparison is a separate, replayable research problem. It compares recorded resource use across all rounds and keeps an unfinished or unmatched pair inconclusive. [Read the measurements and limits](docs/agent-coordination.md#can-marr-evaluate-its-own-coordination) before interpreting the result.

## Upgrade to 1.0

- Keep `problem`, `success`, optional `data`, `answer_schema` and `contract`. Model roles are now `researcher` and `verifier`. Use `from marr.engine import Research` for the Python entry point.
- Set `limits.max_tokens` explicitly for model work. Keep resource limits for agent identities, concurrency, output and timeouts. Remove trial, repair, role-call, hypothesis, depth and subdivision ceilings. See the [migration table](docs/protocol.md#configuration).
- All new investigations use the two-role engine and archive format 5. Resume requires a v1 archive. The three published examples can be recomputed from their original inputs with `marr study`. Their answers are independently checked under the current protocol.
- Use `marr replay` and `marr findings` to inspect archives in formats 2–4. For exact historical execution, check out the revision that produced the archive. The [original evaluation](evaluation/README.md) is pinned to its own versions.
- Keep private `.marr/` and older `.lighthouse/` traces out of contributions. Review every exported file. Submit one investigation per `research/<slug>` branch with a human-readable PR.

## Development

Run `python -m unittest discover -s tests -v`. The suite exercises the compiler, separate verification subprocess, local computations, budget ledger, shared dependencies, checkpoint integrity and historical replay. See the [coordination principles](docs/coordination.md) and [contribution guide](CONTRIBUTING.md).
