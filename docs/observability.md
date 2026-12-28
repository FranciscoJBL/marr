# Observing a MARR run

## Live and recorded views

Every CLI research run announces a live link on stderr when the output is initialized, before the first dispatch. This includes `--brief --quiet`. JSON stays on stdout. Open the local file URI on the same computer, or select the authenticated link in a supported Cloud session. The command does not open a browser or bind a public port on its own.

```sh
python -m marr demo --quiet --out runs/current
```

The private file `runs/current/.marr/monitor.html` refreshes while work is running. If a managed browser blocks local file URLs, use the streaming viewer below. It remains available offline for replay. The final receipt includes `live` and `monitor`. Successful runs add `solution_pdf` and `solution_html`. Keep the solution files beside the private directory so the links continue to work.

For continuous streaming, start `python -m marr watch runs/current` before or during the run. It can wait for a new directory. Open the printed private loopback link, then start the research command in another terminal. The viewer follows ordered server-sent events and reconnects after a network interruption. It exposes only the monitor, stream and generated presentations. A completed archive without a private journal can display its final tree but cannot replay intermediate messages. Stop the viewer with Ctrl+C. Each new output uses its own viewer.

## Codex Cloud

The Cloud runtime authenticates the viewer using the environment owner's account. MARR does not collect account credentials. Use only a configured, owner-authenticated HTTP preview on a trusted Cloud machine. Binding a port and checking a Host header do not provide authentication by themselves. Never run the preview command on an exposed network or put it behind a public proxy.

The MARR skill directs the coordinator to discover the HTTP portal in `cloud_environment.environment_status`, start the viewer, and share the verified URL before dispatch. Example for an available configured port 3000, from the project checkout in Cloud:

```sh
# Set PORTAL_HOST to the exact hostname returned for this port, without https:// or a path.
export CODEX_PREVIEW_HOST="$PORTAL_HOST"
# Run in the foreground in a separate terminal, or use the Cloud preview launcher below.
python -m marr watch runs/current --preview --port 3000
```

For restart on wake, use this command **instead of** the foreground command when the Cloud launcher is available. Leave existing services alone. Only the viewer restarts.

```sh
/usr/bin/python3 -IS /run/codex/preview.py start 3000 python -m marr watch runs/current --preview --port 3000
```

Run the actual research command separately with the same `CODEX_PREVIEW_HOST` and directory. For example, use `python -m marr demo --quiet --out runs/current`. The CLI checks the viewer's run identity before announcing the preview. With no matching authenticated route it prints a local file link. A file URI on a remote machine only works on that machine. On intentional shutdown, stop the viewer and run `/usr/bin/python3 -IS /run/codex/preview.py forget 3000` if it was registered. Remote delivery for [other hosts](https://github.com/FranciscoJBL/marr/issues/36) is tracked separately.

The authenticated stream omits raw message bodies, prompts and unreviewed answer payloads. It shows routing, recorded actions, counters, task history and selected excerpts of explicit messages from full journals. **The tree, excerpts and solution can contain sensitive research content.** Share only with the intended owner. The local file and loopback viewer can show more detail. Use `--trace full` at launch only when storing full local protocol messages is appropriate. A metadata-only run cannot recover message bodies later. A reasoning token count is a usage measure. The monitor has no access to hidden thoughts.

## Reading the result

When the root problem is solved, the monitor brings the PDF to the foreground. The web version provides direct access to the executive summary, a plain-language explanation (ELI5), the answer and the method. The report draws on recorded checks, evidence and review. It never needs a new model call. A researcher can supply `summary`, `eli5` and `method` strings inside structured evidence when compatible with the test. These explanatory notes are distinct from the executable certificate.

A paused run with a proposed answer has a separate unverified-candidate indicator. Open the local report to inspect that answer and the reason for the pause. The shared status tree carries only the indicator. The accepted PDF and web version require final review.

Explanatory text can be supplied directly in structured evidence or under an `explanation` object. MARR reads only named fields from the checked public evidence. The report distinguishes consultations from reviewed premises and links the latter to their review bindings. Schedule and coverage charts use the data structure and verify the displayed calculations independently of the question language. Long charts continue across pages. The PDF embeds DejaVu Sans for supported Unicode glyphs. For missing glyphs or scripts requiring complex layout, use the HTML version.

The graph places each problem under its first parent. Additional links identify shared dependencies. Select an agent to inspect its activity, calls, tasks, messages and available usage. A request indicates work in progress until the reply or failure event. Animation illustrates routing and activity, not the percentage complete. Replay may stretch short transitions for readability. Elapsed time and token counts come from the journal.

## Shared work

In `report.json`, `usage.peer_hints` counts suggestions actually delivered during this round. The corresponding agent events record a `peer` ID. `usage.peer_links` counts explicit ID requests that became edges. The `link` events in `events.jsonl` identify the requesting node, source and source status at attachment. Links can also follow manual inspection of the graph. Neither count measures saved calls or proof quality. Existing edges and reviews persist across rounds.

## Message accounting

Inspect numbered messages by sender, receiver, problem and depth. The journal records requests, replies, dependency handoffs and enabled search traffic. Message counts differ from model invocations. Agent identities are separate from the calls they make. Dependency results return through the next parent context. Use the graph or select a conversation for details.

## Files and privacy

- `tree.json` carries only task structure, timing, state and counts. The final `graph.json` includes all problem IDs, parents, dependencies, hypotheses, statuses and references. A researcher can request this graph with `{"read":"tree"}` or one record by ID.
- `findings.json` lists completed work. Use [marr findings](validation.md#inspect-a-run) to recheck the archive. Keep the prior round for its own trace.
- `report.json` records `usage.repairs` and, on native chat and subscription runs, the total `instruction_chars` and `context_chars` across dispatches. They count the MARR message text before transport. Provider instructions, framing and model output are outside those character counts. Use the token ledger and quota readings for consumption.
- `.marr/trace.jsonl` contains ordered run, tree, message and end events. Each message has a sequence, elapsed milliseconds, task, depth, channel, call, sender, receiver and payload. The log records explicit application data. HTTP authorization, hidden model reasoning and attachment bytes have no place in the payload.
- `.marr/monitor.html` embeds the private journal for offline use. Git ignores both this directory and older `.lighthouse/` journals. The submission check rejects tracked files in it. Never attach an unreviewed transcript to a public PR.
- `--trace metadata` keeps routing, state and counts. It omits message bodies and descriptive tree fields in the journal. Full journals also exclude repair copies and raw resource pages from requests. Repair drafts stay in private storage. The engine strips reserved private reasoning and credential fields from candidate evidence before validation.
- `export.json` lists core files and fingerprints of derived views. The evidence bundle still contains research content, including unverified proposals, failed trials, `knowledge/`, attachments, events and reports. Inspect every listed file, the programs and the manuscript. The export check can detect some credential patterns and private fields. It cannot identify every sensitive passage or decode arbitrary binary attachments.
- Replay checks the scientific record independently of renderer changes. The PR and submission checks also regenerate the event log, tree, HTML and applicable PDF views of current runs. Inspect earlier archives with the corresponding release if their presentation differs.

## Search and evidence

Web access is opt-in per run. Add `--web-config config/web.json` for [Crossref](https://www.crossref.org/documentation/retrieve-metadata/rest-api/) bibliographic search and DOI lookups. Use `--web-config config/brave.json` for [Brave Web Search](https://api-dashboard.search.brave.com/documentation/services/web-search) with a key in `BRAVE_SEARCH_API_KEY`. The same policy object can be supplied as `web` in a private provider configuration. Review the example registries for your subject. They are starting points, not endorsements of every paper.

A validator sends `search` with `hypothesis`, `falsifier` and `scope` before the first lookup. A matching synthesis and independent support can go directly to literature review. Follow-ups and researcher queries use `{"search":"public query"}`. The engine sends the query to the configured endpoint. The next invocation of the same role receives `web.results` containing groups of records with IDs, titles, publishers or hosts, URLs and available snippets. An exact DOI requests its Crossref record. No agent can select an arbitrary network endpoint. Never include private data in a query. Results change over time. Each search decision consumes the shared token budget. An optional explicit `max_searches` protects a separately metered web account. Redesign receives only prior design searches. Web service billing is separate.

Request a further page with `{"search":{"query":"public query","page":2}}`. Pages start at one. Each page consumes another search. A Crossref DOI lookup has one page. The providers are asked for six results per page. Every usable row in the response retains its original position in its ID and the full available text. The 3 MB download guard bounds each untrusted response. A provider may itself return only a snippet. Exploratory records cannot support a prior solution.

The final response may include `known_solution` with `claim`, `consensus` and `support`. The last two fields identify retrieved results from this call sequence. The engine assesses evidence on an ordinal scale. The score is not a probability.

| Score | Evidence requirement |
| --- | --- |
| 0 | No usable references or a flagged record. |
| 1 | A source was found. Additional review requirements have not been met. |
| 2 | Two distinct records with text from separate approved organizations qualify for independent review in any language. |
| 3 | An independent review accepts the exact claim, scope, evidence of consensus, independent corroboration and absence of material conflict. Both supporting passages match the retrieved records. Only this level earns Known. |

The trusted registry maps exact Crossref publisher names or Brave hostnames to organization IDs. Assign aliases the same ID. Two publishers can report the same underlying research. The reviewer must reject that as independent support. Citation counts and the presence of a keyword cannot certify consensus. Insufficient text, uncertainty, conflicts or missing checks prevent the high rating. A high score is an auditable assessment. It cannot guarantee scientific truth, detect every retraction or replace expert review.

In phase `literature` the verifier gets the goal and candidate sources. A local reviewer program must explicitly handle this phase when the study proposes eligible evidence. Return `accept`, `scope_matches`, `consensus`, `independent_support` and `no_conflict` as booleans, a `reason`, and `consensus_excerpt` and `support_excerpt` as substantive matching passages. A distinct reviewer invocation can use the same underlying model. Use `distinct_reviewer_model` for additional separation. Offline inspection checks source IDs, eligibility under the recorded registry, all five judgments and exact quotations against saved search results. Humans still need to assess scope, independence and consensus.

## Compare two runs offline

`marr compare BEFORE AFTER --out NEW_DIRECTORY` checks the two format 5 archives and produces a third research record. Its input contains counts and fingerprints. Reproduce the comparison from the source archives to check extraction. Replay the output to check the classification on those measurements.

Each admission records `decision_bytes` for the role guidance and canonical JSON decision context. This measures protocol input, even if a local program uses only part of it. Transports, completion text, execution time, archive loading and billing are outside this count. `usage.withheld` counts opportunities where conflicting prior work prevented automatic reuse in this round. Each `withheld` event includes the review question. `usage.reused` counts nodes still carrying a prior witness across the graph, including restored work.
