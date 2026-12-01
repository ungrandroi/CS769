# Vehicle trajectories: five historical execution models

This directory follows [data/travel](../travel/README.md)'s
`selected-trajectory-v1` format. It publishes **102 eligible representative
vehicle trajectories**, all **600 candidate runs** (40 Base/Long Context cases
× 3 repetitions × 5 models), and the complete previously collected raw archive.
The export performs no model inference and makes no new paid API calls.

| Execution model | Base | Long Context | Selected | Full tool-history tokens | Selected official passes |
|---|---:|---:|---:|---:|---:|
| GPT-5.1 | 0 | 20 | 20 | 4,428–14,308 | 8/20 |
| Muse | 0 | 20 | 20 | 4,525–14,160 | 11/20 |
| Qwen | 2 | 20 | 22 | 1,258–25,854 | 12/22 |
| Gemini 3 Flash Preview | 0 | 20 | 20 | 4,301–14,245 | 15/20 |
| Claude Sonnet 4.5 | 0 | 20 | 20 | 4,322–14,038 | 14/20 |
| Total | 2 | 100 | 102 | | 60/102 |

All eligible unique cases are retained, without a 15-case quota. These scores
describe the longest eligible repeats selected for compression research; they
are different from the original three-repeat cohort scores. The original
120-run official totals remain GPT 47, Muse 76, Qwen 57, Gemini 88 and Sonnet 80.

## Format and entry points

- [index.csv](index.csv) / [index.json](index.json): selected repeat, score,
  termination, full history length, actual calls and compaction boundary.
- `BFCL/multi_turn/{gpt51,muse,qwen,gemini,claude}/`: one JSON per selected case,
  named `BFCL_<scenario>_<base|long_context>_<model_key>.json`.
- [all-runs.csv](all-runs.csv): all 600 candidate repeats, including failures.
  Full machine-readable measurements are in [metadata/all_runs.json](metadata/all_runs.json).
- `source_records/<model>/<task>/repeat_{1,2,3}/`: all 600 unmodified original
  `identity.json.gz` files, source manifests and frozen official score objects.
  Selected bundles additionally contain decompressed `full.json` and a derived
  `api.json` view. Original source numbering 0–2 is mapped explicitly to 1–3.
- `source_records/raw_export/`: all 2,515 previously prepared raw data files,
  including 480 corrected and 480 pre-correction OpenRouter states, full API
  JSONL logs, recovery evidence, pilots, 160 old boundaries, 480 old graphs and
  rendered requests. Source hashes and lossless compression provenance are in
  [metadata/raw_export_manifest.json](metadata/raw_export_manifest.json).
- `source_records/gpt51_original_experiment/`: the tracked original GPT vehicle
  experiment, including its 120 training runs, 120 old graphs and historical
  screening evidence. All source files retain their bytes.
- [metadata/vehicle_graph_v1/](metadata/vehicle_graph_v1/): original comparison,
  request costs, integrity audit, frozen source and simulator-correction receipts.
- [verification.json](verification.json), [manifest.json](manifest.json):
  verification results and hashes of the exported files.

Search a selected JSON for `"compaction_before": true` to jump to the boundary.
`records[compaction_point.request_index].request` is the Responses-compatible
analysis view, with `input` and `tools`, as in the travel cohort.
**`native_request` preserves the execution model's original input items and
tool definitions**, including Chat Completions `messages` for OpenRouter.
The analysis view is not represented as an original Chat HTTP body. Private
reasoning is excluded from the analysis view and common token counter; original
collector state and raw responses remain in source records.

Chat provider envelopes come from the original OpenRouter request logs. The
historical GPT collector retained native output items and usage, rather than
the complete provider envelope; this limitation is recorded per response.
Source `api.json` is an explicitly derived view, not a newly recovered native
wire log. No response, observation, intermediate request or missing envelope
is fabricated. Native request fingerprints are checked against the collector.

## Selection and token measurement

Each model supplied the same 20 frozen vehicle families in Base and Long
Context forms, with three Identity repeats per case. A repeat qualifies when
its full tool history is **strictly greater than 1,200 tokens**, it executed
**at least 5 tools**, and it terminated normally or at a recorded budget.
Official failures can qualify. Output-limit terminations retain their original
failure labels; empty-response model failure is not a normal/budget termination.
All 102 selected representatives happen to be normally terminated runs.

For each case, select longest eligible tool history, then most actual calls,
then lowest repeat number. Rank representatives by length, calls and task ID.
No case is omitted because it is officially unsuccessful. Unexecuted proposals
do not count as actual calls; execution errors from recognized tools do count.

The tokenizer, template, revision and all five tokenizer-file SHA-256 hashes
match [the travel export](../travel/tokenizer.json): official
`Qwen/Qwen3.8-27B` revision `37561816e66b5b9153b1b64c10968c18c1e6f4a0`.
The counter uses template tokens for full visible messages minus tokens after
removing tool calls and observations, with tools empty and thinking/preserved
thinking disabled. Assistant visible text is common to both calculations.
All 32 travel full-history counts and all 32 boundary counts were reproduced
exactly before this export; see [the calibration receipt](metadata/travel_counter_calibration.json).
No model weights were downloaded or loaded.

These counts include template overhead and differ from the older vehicle
plots' `o200k_base` JSON proxy. They are neither native provider billing counts
nor the sum of repeated per-request input charges.

## Compaction boundary

The default boundary is the saved model request containing the penultimate
actual tool call. If that request's prefix is at most 1,000 tool-history tokens,
use the last actual call's saved request. A short fallback remains included.

Parallel batches remain intact. If the last calls share a request, no fictional
between-call request is created, and moving to the last call may select the
same real request. `before_actual_call_number` names the first actual call in
the preserved batch; `nominal_before_actual_call_number` records the nominal
penultimate/last call. Model request indices start at 0, while request numbers
and actual-call numbers start at 1.

Of 102 boundaries, 87 leave two actual calls, 2 leave one, 12 leave three and
1 leaves four. Five use the last-call fallback. Four prefixes remain at most
1,000 tokens. There are 14 unique boundary exceptions, including overlap
between batch and short-prefix cases; see [boundary_exceptions.json](boundary_exceptions.json).

Only the boundary's visible request belongs in a compressor or continuing
agent. Subsequent records, future user turns, final scores and other repeats
are offline analysis material. Existing graph artifacts use the earlier
8,192-input/third-last-call boundaries. Their graph scores/rewards are not
transferred to these new boundaries; new graph-history continuations are unrun.

## Provenance, models and split

Model IDs remain exactly `gpt-5.1`, `meta/muse-glimmer-30b`, `qwen/qwen3.8-27b`,
`google/gemini-3-flash-preview`, and `anthropic/claude-sonnet-4.5`. The `claude`
folder is Sonnet 4.5; Haiku was not substituted. GPT records are existing data,
with no new GPT/OpenAI calls.

Historical GPT uses Responses with unspecified output limit/temperature;
OpenRouter uses Chat Completions, output cap 4,096 and requested temperature 0,
with two documented Muse temperature-fallback retries. Original parallel
execution was retained, rather than retroactively claiming the single-tool
protocol in [reference/trajectory-selection.md](reference/trajectory-selection.md).

All candidates use training families
`52,59,62,63,67,68,69,72,73,74,80,81,84,86,88,89,90,96,98,99`.
No selected case overlaps the five final-validation families
`65,70,71,82,92`; the original split is unchanged. The preserved original
50-family GPT screening is historical selection evidence, not a fresh held-out
evaluation. [Split receipt](repository_split_overlap.json).

The canonical four-model cohort includes the previously documented runtime
Twitter default-list isolation fix. Its 28 corrected suffixes and all original
pre-correction attempts are preserved. Costs include superseded replies and
failures: the original experiment spent $14.232144282; this export adds $0.
Private credential files, model weights, caches and raw account-limit receipts
are excluded. BFCL access tokens inside simulated tool state are benchmark data.

## Verify without inference

From the repository root, using Python 3.10+:

```bash
python3 scripts/workflows/verify_vehicle_data.py
```

For an independent full-history and boundary recount, install the pinned
tokenizer files outside the checkout and use an environment with `tokenizers`
and `jinja2`, then add `--tokenizer-dir /path/to/pinned/tokenizer`.
The tokenizer hashes are checked before use. Export and counter source are in
`scripts/workflows/export_vehicle_data.py` and `vehicle_history_counter.py`;
the frozen generator copy is under [metadata/export_source/](metadata/export_source/).
Both export and verification are offline and contain no model API transport.
