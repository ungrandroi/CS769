# Selected trading trajectories

On 2026-12-02, all **600 historical Identity runs** from Jiatong's
`jiato/trajectory-data` branch (`a93d2ec`) were imported and measured offline.
The [historical contributor README](https://github.com/ungrandroi/CS769/blob/a93d2ec/data/trading/README.md) describes the original experiment;
this document describes the new selection and export.

**86 representatives** qualify under the current rules: **85 Long Context and
1 Base** (Gemini, scenario 138). There is no per-model quota for this import.

| Model | Selected | Full tool-history tokens | Compaction-prefix tokens |
|---|---:|---:|---:|
| Qwen | 17 | 2,082–69,904 | 1,802–69,748 |
| Muse | 17 | 2,082–69,454 | 1,802–69,296 |
| GPT-5.1 | 17 | 2,037–69,474 | 1,835–69,294 |
| Gemini | 18 | 1,264–102,856 | 1,133–102,723 |
| Claude Sonnet 4.5 | 17 | 2,188–101,296 | 1,912–101,138 |

## Source-version boundary

Published on 2026-12-07 as the frozen selection prepared on 2026-12-02.
The [later corrected collection](https://github.com/ungrandroi/CS769/tree/jiato/trajectory-data/data/trading/final_corrected_20261203)
is a separate source version, now independently selected in [corrected-v2](../trading_corrected_v2/README.md). These 86 historical files remain unchanged; use the combined index for active version selection.
The original source archives remain available through [RESTORE.md](RESTORE.md).

## Selection

Each model supplied 40 Base/Long Context cases with three repetitions. A repeat
must have full tool history **>1,200 tokens**, **at least five executed calls**,
and **>1,000 tool-history tokens at the selected compaction boundary**. All 600
have a recorded `complete` termination; official success is not required.

Use the saved request containing the penultimate actual call, falling back to
the last call's saved request if the prefix is at most 1,000 tokens. Exclude the
repeat if the fallback is still at most 1,000. Preserve complete parallel batches;
never invent a request between calls. 85 selected boundaries leave two actual
calls and one leaves three. All selected prefixes exceed 1,000 tokens.

Among eligible repeats, choose longest full tool history, then most actual
calls, then lowest repeat number (1,2,3). **248 repeats qualify**, producing
86 unique model/task/condition representatives; 352 repeats fail one or more
criteria. Each selected JSON includes all three repeat measurements and scores.
This replaces the historical success-first reference selection and old
8,192-input/third-last-call boundaries for this export only.

## Files

- [index.csv](index.csv): the 86 selected trajectories and their compaction points.
- `BFCL/multi_turn/{qwen,muse,gpt51,gemini,claude}/BFCL_<scenario>_<condition>_<model>.json`:
  the same naming layout used by the travel and vehicle cohorts.
- [all-runs.csv](all-runs.csv): all 600 repeat measurements, eligibility and reasons.
- [selection-rules.json](selection-rules.json): machine-readable rules.
- `source_records/` (restore from the Release; not duplicated in Git): both original sanitized handoff packages extracted together,
  including all 600 full trajectories, actual requests/responses, official result
  metadata, recovery states, frozen source and historical graphs.
- `archives/` (download separately): both downloaded ZIPs, matching the published sizes and SHA-256.
- `manifest.json`, `verification.json`, `local-audit.json`: export and audit receipts.

The selected paths are also in the combined [current index](../current-selection/index.csv).
Search `compaction_before: true` or use
`records[compaction_point.request_index].request` for the visible compression input.
Zero-based request indices and one-based request/call numbers are explicitly stored.

## Measurement and provenance

The same pinned Qwen tokenizer/template as travel and vehicle measures visible
history minus that history with tool calls and observations removed. All 32
travel full-history and boundary counts were reproduced before this export.
System/tools/user/visible assistant text are common to both counts; private
reasoning is excluded. The stored numbers describe the **sanitized visible
text**, not original provider billing or cumulative charges. `tokenizer.json`
records the revision and file hashes.

The source handoff replaces some simulated credentials with shared placeholders.
These files are sanitized transmission copies, not byte-identical original logs.
Original environment states remain only in `source_records`, outside the visible
request. Scores are the existing official metadata; 34 historical scoring gaps
use the authoritative supplemental-official merged table. No new scoring or model
API requests were performed.

Standalone `requests/.../request.json` files are authoritative. Embedded event
request snapshots are not used because the source documents a shared-reference
bug. Successful retry receipts are matched by response ID. All 600 final visible
histories were checked against the actual saved requests, responses and tool
outputs, including causal prefix consistency between requests.

`request` is a Responses-compatible visible analysis view; `native_request` and
`raw_response` retain the sanitized provider representation. Source hashes and
paths identify the exact receipts. Parallel calls remain intact: 23 of the 86
selected trajectories contain multi-call responses. They have not been mechanically
split or relabeled as independent single-call decisions. Claude is Sonnet 4.5,
not Haiku. Native reasoning/provider/output settings are retained in each request.

For reproduction, use an environment with `tokenizers` and `jinja2`:

```bash
python scripts/workflows/export_trading_data.py --tokenizer-dir /path/to/pinned/tokenizer
python scripts/workflows/trajectory_inventory.py
```

Old graph/edit rewards are not associated with these newly selected boundaries.
