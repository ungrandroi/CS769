# Current selected trajectory inventory

Updated 2026-12-07: **353 unique model/task/condition representatives**.
Each retained trajectory has full tool history **>1,200 tokens**, at least **5
executed calls**, and tool history **>1,000 tokens at its compaction point**.
Use the request before the penultimate actual call; if its prefix is at most
1,000, fall back before the last actual call. Reject if still at most 1,000.
Official success is not an inclusion requirement.

- [index.csv](index.csv): active representatives and real compaction boundaries.
- [excluded.csv](excluded.csv): the 9 original representatives excluded for short prefixes.
- [superseded.csv](superseded.csv): 67 historical Trading representatives replaced in this index by eligible corrected-source representatives; original files are preserved.
- [summary.json](summary.json): counts, exact input index hashes and merge scope.
- [previous snapshot](snapshots/20261202/README.md): the earlier 336-record inventory.

| Execution model | BFCL filesystem | BFCL travel | BFCL vehicle | BFCL trading | AppWorld | Total |
|---|---:|---:|---:|---:|---:|---:|
| Qwen | 14 | 0 | 21 | 17 | 10 | 62 |
| Muse | 15 | 0 | 20 | 17 | 10 | 62 |
| GPT-5.1 | 14 | 15 | 19 | 17 | 10 | 75 |
| Gemini | 14 | 0 | 19 | 18 | 10 | 61 |
| Haiku 5.5 | 14 | 16 | 0 | 17 | 10 | 57 |
| Sonnet 4.5 (`claude`) | 0 | 0 | 19 | 17 | 0 | 36 |
| Total | 71 | 31 | 98 | 103 | 50 | 353 |

## Corrected Trading import

[Corrected-v2 selection](../trading_corrected_v2/README.md) examines all 600 source
runs, filters each repeat, and ranks eligible repeats by full tool-history tokens,
executed-call count, then ascending repeat number. It selects 84 representatives
without the contributor's 15-per-model quota or stricter prefix >1,200 rule.

67 overlap an existing model/task/condition: the corrected version becomes the
active representative, irrespective of pass/fail. 17 Haiku representatives are
new. Of the overlapping selections, 42 have the same saved response-ID sequence
as the old representative, while 25 select a different execution. Reused responses
are not counted as new independent samples; sanitized text may differ by version.
The [overlap table](../trading_corrected_v2/overlap.csv) records these distinctions.

Trading therefore contains 84 corrected-source representatives and 19 remaining
historical representatives: 17 Sonnet 4.5 cases, Gemini Base 138, and GPT-5.1 Long
Context 104. The last two have no eligible corrected representative and remain
explicitly historical. Haiku and Sonnet are distinct execution models.
All old files and indexes are preserved. This is version-aware integration, not a
new ranking over six pooled repetitions or a success-based replacement policy.

## Scope and use

These are Identity execution histories, not Oracle graph-edit trajectories.
353 entries do not mean 353 different tasks. Filesystem/AppWorld/travel/vehicle
retain the prior representative filtering without reselection or quota backfill.
The combined inventory includes historical multi-call executions. Corrected
Trading executes at most one tool per response; rejected proposals and their
feedback remain visible but count as zero actual calls. Mechanical split copies
are separate views and never increase the sample count.

Paths in the CSV are relative to the repository root. Preserve native batch
boundaries; do not invent interior compaction points. Read only the selected
request's visible input/tools when constructing compressor input. Future records,
scores and environment state are analysis/recovery data, not prompt content.
Token counts refer to each source's documented sanitized visible text under the
pinned Qwen template; they are not provider billing. AppWorld plaintext is restored
from the official encrypted bundle as described in [data README](../README.md).

Reproduce with `python scripts/workflows/trajectory_inventory.py`.
