# Paired research benchmark for MARR 1.0

From a trusted checkout, inspect the two programs here, then run the following.

```sh
python -m marr benchmark evaluation/v1/cases/*.json --study evaluation/v1 --repeat 2 --out runs/paired
```

Each file has a public `goal` and a separate `oracle` over the original data and raw answer (Boolean 0 or 1). The scoring predicate stays out of the decision protocol. Local Python programs are trusted and unsandboxed, so keep private test cases outside their environment for blinded evaluation. The oracle can be wrong. An accepted answer rejected by the oracle is flagged for inspection. A scoring error is ungradable. All rows stay in the denominator.

| Arm | Intervention |
| --- | --- |
| direct | One researcher request with the same protocol. Score its proposal offline. It never becomes a verified archive. |
| reviewed | One researcher proposal, execution and a separate verifier. No decomposition or researcher retry. |
| cold | Full research, including repair and dependency discovery. |
| warm | Offer that repetition's solved cold archive and recheck any matching witness. On cold failure the warm run starts empty. |

The five deterministic controls cover negative balances, disagreement, missing evidence, partitioning and finite optimization. The packing study uses dynamic programming and an independent exhaustive reviewer. The missing observation has no defensible numeric answer. The split policy explicitly requests subtotals. Differences on these controls test the mechanism and cannot estimate model capability.

`rows.jsonl` records time including import and excluding post-run scoring, decision counts and bytes, measured tokens, reported USD cost when available, repairs, preparation, reuse and the result of each run. `summary.json` separates marginal cost from the preparation needed for the reused archives. Preparation is already in the cold arm. Never charge it twice when computing the campaign total. The run folders contain private data.

For a model evaluation replace `--study evaluation/v1` with `--config PRIVATE.json --total-tokens N`. This explicitly authorizes up to four per-case rounds per repetition. Use a private chat or token-only plan configuration with the same token ceiling for every arm. The command checks the aggregate ceiling before any dispatch and stops on missing usage or provider overrun. CLI overhead can exceed one reservation. Percentage budgets require manual rounds. Web retrieval is disabled. Keep cases held out, vary order between campaigns, report failed trials and compare reviewed successes per token across repetitions. No threshold on these five examples establishes generalization.
