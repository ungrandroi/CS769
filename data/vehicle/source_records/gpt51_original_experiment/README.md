# GPT-5.1 vehicle graph-edit preparation (steps 1–3)

This directory publishes the vehicle-control portion of the BFCL v4 graph-edit
experiment through protocol steps 1–3. The frozen training split is complete and
independently checked. The five held-out scenario families remain untouched.

This is preparation evidence, not a graph-compression result: the graphs here
are deliberately unedited. Protocol steps 4–7 (editing, continuation scoring,
risk-model training, and held-out evaluation) have not been run.

## Scope and frozen split

The screening pass ran GPT-5.1 on all 50 vehicle scenario families in both BFCL
forms, for 100 complete trajectories. Families were ranked by the maximum
visible tool-history tokens in the Long Context form. The top 25 families were
kept, then a fixed-seed (`20261128`) sample assigned 20 paired families to
training and five paired families to final validation. Base and Long Context
forms of a family always share a split.

- Training: `52, 59, 62, 63, 67, 68, 69, 72, 73, 74, 80, 81, 84, 86, 88, 89, 90, 96, 98, 99`
- Held-out final: `65, 70, 71, 82, 92`

The exact ranking, split, and source hashes are in [selection.csv](selection.csv)
and [manifest.json](manifest.json). The original planning table is preserved at
[inputs/bfcl-v4-planned-400.csv](inputs/bfcl-v4-planned-400.csv).

## Screening result

`provider_input_tokens` comes from OpenAI API usage and is the authoritative
complete-request count. Component counts use `o200k_base` over canonical JSON
and are intended for distribution comparisons. Tool history includes visible
tool calls and returns only; user task text and tool schemas are separate.

| Form | n | Tool-history P25 | P50 | P75 | P90 | P95 | Max |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Base | 50 | 1,009.8 | 1,313 | 1,533.8 | 1,662.7 | 1,769.5 | 2,082 |
| Long Context | 50 | 2,665.5 | 4,707 | 6,256.2 | 8,951 | 9,772.8 | 14,980 |

The client sent no explicit system/developer text in this BFCL adapter, so the
observable system-content count is zero for every request. That does not expose
or estimate any provider-internal prompt. Tool schemas are substantial: their
median is 5,445 local tokens and P95 is 6,394.

![Base and Long Context tool-history distributions](screening/reports/tool_history_distribution.png)

See [the screening report](screening/reports/summary.md), request-level counts
in `screening/reports/requests.csv`, trajectory-level counts in
`screening/reports/trajectories.csv`, and the 100 frozen source trajectories in
`screening/trajectories/`.

## Completed protocol work

1. **Identity reference selection.** Each of the 40 training use cases has three
   full-history Identity trajectories (120 total). Screening trajectories are
   repetition 0; repetitions 1 and 2 are fresh calls. The official BFCL checker
   passes 28/60 Base and 19/60 Long Context repetitions. The first passing
   repetition in frozen order is selected; when all three fail, repetition 0 is
   retained. Selected repetitions are `rep0=33`, `rep1=5`, and `rep2=2`.
2. **Compaction boundary.** Thirteen use cases select the point before the first
   request exceeding 8,192 provider input tokens. The other 27 select the request
   containing the reference trajectory's third-last tool call, without splitting
   a parallel call batch. Independent environment replay matched every frozen
   call result for all 40 boundaries.
3. **Unedited graph construction.** The same frozen tool history at each boundary
   is converted into State-Transition, Event, and Evidence graphs. All 120 graphs
   and all 120 complete rendered requests are retained. Each rendered request
   carries the original system field, original tools, graph-reading instruction,
   ordered task text, and graph payload.

Across the Identity runs, all 1,418 provider requests include usage accounting.
The independent audit found 120/120 Identity files, 40/40 boundaries, 120/120
graphs, 120/120 rendered requests, and no API-key occurrence outside the private
credential file. Its machine-readable conclusion is
[results/validation.json](results/validation.json).

## Runtime identity

- Requested model: `gpt-5.1`
- Provider-returned snapshot for fresh repetitions: `gpt-5.1-2025-11-13`
- API surface: OpenAI Responses API at the official platform endpoint
- BFCL source commit: `6ea57973c7a6097fd7c5915698c54c17c5b1b6c8`
- Local component tokenizer: `o200k_base`

No API credential is stored in this repository. Frozen records retain endpoint,
model, response IDs, and a short one-way key fingerprint as run provenance.
Synthetic credentials that appear inside BFCL simulated tool state are benchmark
data, not external account credentials.

## Evidence map

- [results/summary.md](results/summary.md): concise Chinese status report.
- [results/per_question_index.md](results/per_question_index.md): one paired
  result file for every training scenario family.
- `records/identity/<entry_id>/rep_{0,1,2}.json.gz`: all 120 Identity trajectories.
- `records/steps_1_3/<entry_id>/result.json`: one detailed result for each of the
  40 Base/Long Context use cases.
- `records/steps_1_3/<entry_id>/boundary.json.gz`: frozen compaction boundary,
  source input, component counts, and replay evidence.
- `records/steps_1_3/<entry_id>/{state_transition,event,evidence}_unedited.json.gz`:
  the three unedited graphs.
- `records/steps_1_3/<entry_id>/*_unedited_request.json.gz`: complete rendered
  model requests for the three graphs.
- `source_code/`: exact collection and audit scripts used for this run.
- [PROTOCOL.md](PROTOCOL.md): the broader seven-step experimental design supplied
  for this task; only steps 1–3 are represented as complete here.

Generated records intentionally preserve original-machine absolute paths as
provenance strings. Repository-relative locations above are the published copies;
the absolute strings are not active dependencies. Frozen `.json.gz` files should
not be rewritten because result records and the audit retain their SHA-256 hashes.
