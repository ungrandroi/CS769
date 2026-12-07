# Mechanically split travel trajectories

These **32 derived trajectories** present each tool call next to its observation,
with at most one call per record. They are derived from [the frozen travel
cohort](../travel/README.md). No model inference or environment execution was run.

| Model | Trajectories | Originally single-call | Containing split batches |
|---|---:|---:|---:|
| GPT-5.1 | 15 | 10 | 5 |
| Haiku 5.5 | 17 | 4 | 13 |

The original 344 response records become 381 records, containing the same 244
executed calls. There are 31 original multi-call responses. The 137 text-only
responses remain present, including end-of-turn answers.

## What the transformation does

An original `call A, call B → observation A, observation B` becomes two records:

1. `call A → observation A`
2. `call B → observation B`

The second record's reconstructed input includes the first call and observation.
Previous batches in subsequent request histories are interleaved the same way.
Original call IDs, names, argument strings, observations (including errors), and
assistant text are preserved. Attached text is kept once in its original output
order, rather than duplicated for every call. Fixed request fields are retained.

**This changes the representation, not how the original model made decisions.**
Call B was selected together with A; it was not generated after observing A's
result. All `request` fields are derived views, not new API request receipts.
`provenance.source_request_index` identifies the original response, and
`synthetic_boundary: true` identifies an inserted boundary within that response.
Original API IDs, usage, raw response envelopes, and scores are not duplicated
as if they belonged to multiple new requests. Refer to the source JSON for them.

## Compaction points and measurements

`records[compaction_point.request_index]` is marked `compaction_before: true`.
The original compaction boundary is retained and its record index remapped; no
new compaction point is selected inside a batch. Consequently GPT-5.1 LC162
still has three remaining calls at its boundary. In that example the boundary
response contains **two** calls, followed by one call in a later response.

The source scores and token measurements are under `source_evaluation` and
apply only to the original execution. Derived history token counts are `null`
until remeasured: changing the message order can change template token counts.
The old prefix count is explicitly named `source_history_tokens`. This export
does not reapply selection thresholds or establish new performance results.

## Files and reproduction

- `BFCL/multi_turn/{gpt51,haiku55}/`: all 32 derived JSON files.
- `index.csv`: source and derived record counts and remapped compaction points.
- `verification.json`: preservation checks and aggregate counts.
- `manifest.json`: generated file hashes and generator hash.

From the repository root:

```bash
python scripts/workflows/split_travel_calls.py
python -m unittest discover -s tests -p test_split_travel_calls.py
```

The exporter reads `data/travel/`, writes this separate directory, and refuses
to overwrite conflicting files. Original trajectories remain unchanged.
