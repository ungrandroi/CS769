# Corrected Trading trajectories

Imported on 2026-12-07 from Jiatong's frozen
[corrected-v2 release](https://github.com/ungrandroi/CS769/releases/tag/jiato-trading-corrected-v2-20261203)
and branch commit `9c1f59d6a195851a6da80cb0224c9a936c928bd8`.
All **600 Identity runs** were checked and remeasured with the team's pinned Qwen
tokenizer/template. **236 repeats qualify**, yielding **84 representatives**, all
Long Context. No model calls, environment replay or new official scoring occurred.

| Model key | Selected | Compaction-prefix tool tokens | Actual calls |
|---|---:|---:|---:|
| qwen | 17 | 1,802–69,135 | 5–10 |
| muse | 17 | 1,802–69,296 | 5–11 |
| gpt51 | 16 | 1,718–39,783 | 5–8 |
| gemini | 17 | 1,870–71,025 | 6–14 |
| haiku55 | 17 | 1,802–69,675 | 5–9 |

## Selection and compaction

Full tool history must exceed 1,200 tokens; at least 5 actual calls must execute.
Select the request before the penultimate actual call; if the tool prefix is at
most 1,000 tokens, use the last actual call's request. Reject if that prefix is
still at most 1,000. Within each model/task/condition's three repeats, choose the
eligible run with longest full tool history, then most actual calls, then lowest
repeat number. Success is not required. There is no quota, so this differs from
the source's 75 exported representatives and prefix >1,200 selection.

600 runs contain 6,465 requests and 80 protocol-rejected responses. Rejected
multi-tool proposals get feedback but execute zero calls. Their visible messages
remain in history; they cannot satisfy the actual-call minimum or define a
compaction boundary. Actual execution is single-tool throughout this batch.
Original model and reasoning settings are preserved in `native_request` rather
than inferred from display names.

The source combines 233 corrected reruns with 367 historical compatible runs.
Our 84 selected representatives contain 38 reruns and 46 reused runs. Haiku 5.5
is newly collected; it is not a relabeling of Sonnet 4.5. All 600 source official
outcomes are retained (411 pass, 189 fail). Scores describe original executions;
the sanitized shares were not independently re-scored.

## Integration and files

[overlap.csv](overlap.csv) maps these selections to the old Trading cohort:
67 overlapping model/task/conditions replace the old active representatives,
while 17 Haiku cases are new. 42 overlapping selections retain the same saved
response-ID sequence; 25 use a different selected execution. This is not a
byte-equivalence claim about sanitized data. Original files remain preserved.
The [combined inventory](../current-selection/README.md) now contains **353**
representatives; old-only eligible cases remain explicitly historical.

- `BFCL/multi_turn/<model>/BFCL_<scenario>_<condition>_<model>.json`: complete visible request/response records and observations, original sanitized native requests and raw responses, selected repeat, all-three-repeat measurements/outcomes, source hashes and one `compaction_before` marker.
- [index.csv](index.csv), [index.json](index.json): selected metadata and compaction positions.
- [all-runs.csv](all-runs.csv): all 600 repeat measurements and exclusion reasons.
- [selection-rules.json](selection-rules.json), [tokenizer.json](tokenizer.json): reproducible rules and pinned measurement files.
- [manifest.json](manifest.json), [verification.json](verification.json), [local-audit.json](local-audit.json): exported hashes and checks.
- [ARTIFACTS.json](ARTIFACTS.json): the two Release asset URLs, exact sizes and hashes.

The full archives and extracted source copies are retained locally under
`archives/` and `source_records/`, excluded from Git because the same artifacts
are already public Release assets. Follow [RESTORE.md](RESTORE.md) to restore.
Source environment/RNG state stays in the source archive; selected prompt inputs
never include those states or hidden ground truth.

Only the saved request at `compaction_point.request_index` is visible to the
compressor. Later trajectory records and scores must not be included. The
Responses-style `request` is a visible analysis view; `native_request` preserves
what was actually sent in the sanitized source. Private reasoning is excluded
from the analysis view and token measurement. All counted tokens refer to the
sanitized visible text, not original provider bills.

## Reproduction

The source package includes three pinned tokenizer/template files; their hashes
match the existing travel counter, calibrated on all 32 travel trajectories.
After restoring the archives, with `tokenizers` and `jinja2` installed:

```bash
python scripts/workflows/export_trading_corrected_data.py
python scripts/workflows/trajectory_inventory.py
python -m unittest discover -s tests -p test_trading_corrected_selection.py
```

Exporter audit: full call/observation pairing, all 6,465 standalone request and
response hashes, causal request prefixes, final visible histories and source
summary outcomes. No embedded event-request snapshot is used as authoritative.
The source package's 15,595 file hashes were also verified on import.
