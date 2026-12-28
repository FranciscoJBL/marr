# How can MARR find its next experiment?

A verifier read a 64-byte witness in four pages. Could a 64-byte window reduce decisions? MARR can propose that experiment using the witness size it observed. A new comparison can support the prediction, find a counterexample or leave it undecided.

`marr study` and `marr run` include an optional `experiments` list in their JSON summary. This costs no extra model turns. An ordinary direct answer with no signal has no additional field. The suggestion leaves the original research record, acceptance rule and spending authority intact.

## Inspect previous work

```sh
marr reflect RUN_A RUN_B --out plan.json
marr reflect RUN_A RUN_B --test CONTROL TRIAL --out assessment.json
```

Select trusted format 5 archives explicitly. Each archive is checked offline, including the graph, certificates, reviews and evidence files. The command reads no private conversation log and starts no study program, model, network request or new funding round. It prints JSON and optionally writes a new file. Keep the files private. Fingerprints and counts can still identify records.

The first command derives predictions. Inspect them **before** running the experiment. Each design names a single factor, its control and trial values, a primary measure and the measures that must not increase. `sources[].inputs` gives the one-based argument positions for each run fingerprint. A node ID locates the evidence in that run. The plan carries no shell command, local path, raw question, proposed answer or evidence body.

The second command replays the same discovery archives and two fresh results. It reconstructs the plan from evidence. Check that the experiment ID matches the saved design. Edited proposal text has no authority over scoring. A fingerprint identifies recorded content. It cannot prove when a study ran, authenticate a writer or guarantee independence.

## Where hypotheses come from

| Observation | Proposed experiment |
| --- | --- |
| Comparable runs differ in a single supported setting. | Repeat the observed change on a fresh pair. For each measure, the worst trial must be at least as good as the best control. At least one measure must strictly improve. Either direction can be proposed. |
| A reviewer explicitly read a candidate's evidence larger than the current window. | Compare the original window with `--evidence-bytes N` where N is the observed size within the supported range. A provider may still lack room to deliver the full witness. |
| A pinned leaf was solved repeatedly with the same answer and assumptions. A standalone source is available. | Use a fresh control without imports. Supply the designated prior archive with `--reuse RESULTS` only to the trial. Both runs require execution and independent review. |
| A run records enabled peer suggestions, measured decision bytes and hints without explicit links. | Test disabling suggestions. A hint could have helped without producing a link. This experiment requires a version supporting `--no-peer-hints`. |

The supported settings for paired discovery are the evidence window and, when recorded, the peer suggestion switch. The latter can be worth enabling on some questions and disabling on others. MARR never applies a proposed change. Hypotheses use bounded observations and rules. An accepted research answer does not establish that a proposed optimization works.

Identical archives count once. Resumed, unfinished, previously imported and unreconciled investigations stay visible in the source inventory and cannot seed predictions. A resumed investigation shares history with a preceding run. Using only its latest round would also undercount the work. Old archives lack page telemetry. A new verifier ticket records only the source size when the verifier actually reads the witness by ID.

## Try reuse offline

From a trusted checkout, use new output names. The shipped census study has a fixed question and two local programs.

```sh
python -m marr study problems/census-coverage --out runs/a --quiet
python -m marr study problems/census-coverage --out runs/b --quiet
python -m marr reflect runs/a runs/b --out runs/plan.json
```

For a reuse experiment, match `design.trial` to the source fingerprint in the inventory. This small example selects that directory without executing any content from the plan.

```sh
SOURCE=$(python - <<'PY'
import json
with open("runs/plan.json") as f:
    report = json.load(f)
trial = next(p["design"]["trial"] for p in report["experiments"] if p["design"]["factor"] == "reuse")
position = next(s["inputs"][0] for s in report["sources"] if s["run"] == trial)
print(["runs/a", "runs/b"][position - 1])
PY
)
python -m marr study problems/census-coverage --out runs/control --quiet
python -m marr study problems/census-coverage --reuse "$SOURCE" --out runs/trial --quiet
python -m marr reflect runs/a runs/b --test runs/control runs/trial --out runs/assessment.json
```

This example measures the marginal cost of using a result that already exists. Include the cost of preparing and replaying the source when deciding whether to create a collection. A paid experiment needs separate approval for each arm.

## Interpret the result

| Status | Meaning |
| --- | --- |
| `untested` | An observation motivated a prediction. No fresh pair has been supplied. |
| `supported` | On this pair the primary measure fell and no other listed measure rose. |
| `not_supported` | A comparable pair failed the prediction. Ties and tradeoffs count here. |
| `inconclusive` | A run overlaps discovery, failed to finish, has missing usage, used an unexpected import or differs from the planned conditions. Keep these trials in the record. |

The check holds the initial goal and data, root method, reviewed answer, declared assumption set, regression inventory and other recorded settings fixed. The treatment may change only the designated setting or add the selected source. Results report trial minus control for role decisions, provider tokens and web searches, plus decision input bytes when available. A corrupt archive fails before scoring. To compare additional pairs, retain each assessment separately, including failures.

Costs exclude elapsed time and billing. Local studies fingerprint both programs. Custom in-process adapters may lack implementation fingerprints, and live providers may change behind a stable model name. Hold those factors fixed independently. One pair cannot establish generality, causal attribution or scientific correctness. Human review controls any change to the framework.

## Check the negative control

```sh
python -m unittest discover -s tests -p 'test_reflection.py' -v
```

The finite sum in [the tests](../tests/test_reflection.py) required six decisions with a 32-byte window and three with 64 bytes. A reviewer requesting fixed 16-byte pages required six in both arms. The same prediction received opposite assessments. A separate test derived an intermediate 48-byte window from earlier observations and tested it on a new pair.

## Retain experiments, including negative results

Keep a private, single-writer journal above the run directories. To save a tested design and later consult it, use the following.

```sh
marr reflect runs/a runs/b --test runs/control runs/trial --history runs/experiments.jsonl --record
marr reflect runs/a runs/b --history runs/experiments.jsonl
```

Use `--id ID` if several designs exist. Without `--record`, reflection is read-only. The journal stores relative locations, predictions, controls, measured differences and evidence references. It replays the archives on read, rejects modified observations and refuses a repeated control or trial for the same design. Preserve the archives. Locations and fingerprints can be identifying information.

A negative result lowers priority. Conflicting results ask for investigation, and inconclusive ones call for checking controls. One favorable pair invites replication. Two favorable pairs with no contrary verdict flag a change for human review. These are scheduling suggestions, not significance tests. Only identical designs share a history. MARR never writes an adopted policy from the journal.

## Dispatch a bounded experiment

After making the two census archives above, run the following with trusted local programs.

```sh
marr experiment runs/a runs/b --study problems/census-coverage --history runs/experiments.jsonl --out runs/pairs --pairs 2
```

This authorizes two fresh pairs. The command selects an untested prediction or pending replication from the selected archives. Use `--id` to pick a particular design, including one with adverse history. MARR saves `prediction.json` before dispatch, alternates the execution order, replays both arms, records the results and writes `assessment.json`. A proposal for independent review never modifies configuration. Review unfavorable and inconclusive outcomes alongside favorable ones.

Each comparison changes a single setting. In addition to the evidence window, peer suggestions and importing a selected donor, fresh observations can motivate a change to the verification deadline, local study deadline or worker slots, or chat concurrency or output reservation. Match the backend, all remaining controls and spending authority. A change to two settings or a different reviewed result cannot establish the effect. An unchanged or adverse outcome still belongs in the journal. The operator supplies the programs or provider settings. No commands, endpoints or credential locations are loaded from reports. For remote trials use an explicit matching `--config` and aggregate `--total-tokens` as in the [benchmark](../evaluation/v1/README.md). Inspect the selected questions and any donor evidence before sending them to that provider. Provider endpoints are private and cannot be matched from public archives. Web-enabled trials, percentage budgets and imported counterexamples require manual review. If dispatch stops mid-pair, preserve its archives and investigate the cause before retrying.
