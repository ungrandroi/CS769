# Travel trajectories: GPT-5.1 and Claude Haiku 5.5

This separate historical travel cohort contains **32 BFCL trajectories**: all **15** eligible GPT-5.1 cases and all **17** eligible Claude Haiku 5.5 cases. Each model supplied 40 Base/Long Context cases with three Identity repeats (240 candidate runs). The original cohort in `data/` is retained as published.

| Model | Base | Long Context | Total | Full tool-history tokens |
|---|---:|---:|---:|---:|
| GPT-5.1 | 1 | 14 | 15 | 1,343–4,193 |
| Claude Haiku 5.5 | 2 | 15 | 17 | 1,368–6,811 |

## Files and use

- `index.csv` / `index.json`: selected repeat, scores, lengths, termination and compaction boundaries.
- `BFCL/multi_turn/{gpt51,haiku55}/`: the 32 trajectory JSON files, following the repository's selected-trajectory-v1 layout with additional travel provenance.
- `all-runs.csv`: all 240 candidate repeat measurements and scores.
- `source_records/`: exact manifest/api/full/score files for the 32 selected repeats. Full official logs retain tool observations and actual environment states.
- `metadata/`: selection receipts, original source protocols and full candidate measurement tables.
- `verification.json`, `manifest.json`: verification results and SHA-256 digests.

For a selected JSON, `records[compaction_point.request_index].request` gives the saved request at the boundary, including its visible `input` and `tools`. Search for `"compaction_before": true` to jump to it. `request_index` starts at zero; `request_number` and `before_actual_call_number` start at one. `completed_actual_calls` counts actual calls before that request. Observations are paired from the official execution logs. The added annotations sit outside the original request/response objects; original API files remain byte-identical under `source_records/`.

## Selection and compaction

A repeat qualifies when full tool history is **strictly greater than 1,200 tokens** and it executed **at least 5 tool calls**. Executed calls returning errors count; unexecuted proposals do not. Official passes and failures are both eligible. Among eligible repeats of a case, choose longest tool history, then most actual calls, then lowest repeat number. Order case representatives by history length, actual calls and task ID. All eligible cases are included here; the user explicitly requested 17 Haiku cases instead of applying the original 15-case cap.

The default boundary is the saved model request containing the penultimate actual call. If its prefix tool history is at most1,000 tokens, use the last actual call's request. Histories are measured with pinned official Qwen/Qwen3.8-27B tokenizer and chat template revision 37561816e66b5b9153b1b64c10968c18c1e6f4a0: full visible-message template tokens minus the template tokens after removing tool calls and observations. Thinking and historical-thinking preservation are disabled. The tokenizer provenance and file hashes are in `tokenizer.json`; no model inference or new API calls were made for this export.

## Differences from the original cohort

The reference protocol is retained under `reference/trajectory-selection.md`. These are previously collected **multi-call** travel executions with a 2,048-token output budget. The original repository's single-tool rejection protocol and 4,096-token output budget were not retroactively applied. This directory applies its selection criteria and real-request boundary method to historical travel data, rather than claiming a new single-tool collection.

The original external GGUF tokenizer/template was unavailable, so this export pins official Hugging Face tokenizer files and template; byte-for-byte equivalence with the external GGUF backend is not asserted.

Of 32 boundaries, **28** leave two actual calls, **3** leave one, and **1** leaves three. The exception is GPT-5.1 `multi_turn_long_context_162`, repeat 1: calls 6–8 share one request, so a real boundary before call 7 cannot split that batch. Its request index is7 (request 8), with 1,459 prefix tokens. This is retained and explicitly recorded in `boundary_exceptions.json`; no intermediate request was fabricated.

This historical cohort is separate from the original repository split. `repository_split_overlap.json` lists matching held-out scenario numbers, and the original split is unchanged. These exposed trajectories do not establish fresh held-out validation.

Only the boundary request's visible input belongs in a compressor or continuing agent. Later trajectory records, scores and other repeats are offline analysis material. Existing graph-edit rewards were measured at different boundaries and are not transferred to these new compaction points.
