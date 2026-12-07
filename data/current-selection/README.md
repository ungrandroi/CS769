# Current selected trajectory inventory

## Published snapshot and source versions

Published on 2026-12-07 from the selection prepared on 2026-12-02.
The 336 entries are the frozen imported selection, not a claim that every
contributor's latest collection has been incorporated. In particular, the 86
Trading entries use Jiatong's 2026-12-01 source release and include Sonnet 4.5.
His [2026-12-03 corrected collection](https://github.com/ungrandroi/CS769/tree/jiato/trajectory-data/data/trading/final_corrected_20261203)
uses new/reused runs and Haiku 5.5 and has not been reselected into this inventory.
Do not substitute that release for the source hashes recorded here.

These are Identity execution histories with annotated compaction boundaries,
not Oracle graph-edit trajectories. Success is not an inclusion requirement.

Updated 2026-12-02: a trajectory is excluded if its tool history before the last
actual call's saved request is still **at most 1,000 tokens** after fallback.
The original full-history requirement (>1,200 tokens) and executed-call minimum
(5) remain in effect. Official success is not an inclusion requirement.

- `index.csv`: **336** retained representatives, including 86 newly selected trading trajectories.
- `excluded.csv`: **9** excluded representatives and their measured prefix lengths.
- `summary.json`: counts, scope, rule, and source index hashes.

| Execution model | BFCL filesystem | BFCL travel | BFCL vehicle | BFCL trading | AppWorld | Total |
|---|---:|---:|---:|---:|---:|---:|
| Qwen | 14 | 0 | 21 | 17 | 10 | 62 |
| Muse | 15 | 0 | 20 | 17 | 10 | 62 |
| GPT-5.1 | 14 | 15 | 19 | 17 | 10 | 75 |
| Gemini | 14 | 0 | 19 | 18 | 10 | 61 |
| Haiku 5.5 | 14 | 16 | 0 | 0 | 10 | 40 |
| Sonnet 4.5 (`claude`) | 0 | 0 | 19 | 17 | 0 | 36 |
| Total | 71 | 31 | 98 | 86 | 50 | 336 |

These are model/task/condition representatives, not 336 different tasks.
The 259 original exports and their published indexes are preserved as historical
receipts. This inventory filters those representatives without reselecting other
repeats or filling quotas. Trading adds 86 representatives chosen from 600 runs
by filtering each repeat with the new prefix rule before ranking eligible repeats.
Its 352 ineligible repeats and eligible nonwinning repeats remain documented in
`data/trading/all-runs.csv`; they are not included in the 9 previously excluded
representatives. See [trading selection](../trading/SELECTED.md).
It includes both originally single-call and historical
multi-call executions; mechanical split copies are not additional trajectories.
Parallel batches use their existing real request boundary, even if the last and
penultimate calls share that request. No synthetic boundary is used to rescue a
short prefix. Token counts retain each cohort's documented tokenizer provenance.

Paths in the CSV are relative to the repository root. Local AppWorld JSON files
require unpacking the official encrypted bundle as described in `data/README.md`.

Reproduce with `python scripts/workflows/trajectory_inventory.py`.
