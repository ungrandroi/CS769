# Selected long-history trajectories

Start with the [combined selected inventory](current-selection/README.md): **353**
representatives across filesystem, travel, vehicle, trading and AppWorld, under
the revised compaction-prefix rule. The 125-record cohort below is the original
historical publication. [Selection protocol](../docs/trajectory-selection.md).


This cohort contains 15 BFCL and 10 AppWorld trajectories for each of five models, totaling 125. The [index](index.csv) gives the selected repeat, full tool-history length, actual call count, official score, termination, and compaction boundary. The [selection protocol](../docs/trajectory-selection.md) defines the thresholds and naming rules.

The [verification receipt](verification.json) records the checks on all 125 exported files. The cohort uses 117 penultimate-call boundaries and 8 last-call fallbacks. Four fallback boundaries have at most 1,000 tool-history tokens. Six selected AppWorld trajectories stopped at the decision budget. These records satisfy the agreed eligibility rules and retain their termination labels.

The 75 BFCL trajectories are available directly under `BFCL/multi_turn/MODEL/`. The 50 AppWorld trajectories are distributed in [AppWorld.bundle](AppWorld.bundle), using AppWorld's official encrypted bundle format to meet its [redistribution requirement](AppWorld-LICENSE.txt). With AppWorld installed, run the following command from the repository root to restore `data/AppWorld/named_tools/MODEL/`.

```bash
python data/unpack_appworld.py
```

The script uses the bundle constants and unpacking function supplied by AppWorld, verifies the archive and every extracted file, and checks any existing destination before restoring it. The unencrypted AppWorld directory is ignored by Git. [Official AppWorld project](https://github.com/StonyBrookNLP/appworld)

Each trajectory JSON includes the original request/response records and paired observations, the results of all three repeats, and hashes of the source files. `records[compaction_point.request_index].request` is the exact request at the compaction boundary. Subsequent records and final scores are retained for analysis. The API passwords and account tokens appearing inside AppWorld observations belong to its simulated environment.

Search a trajectory for `"compaction_before": true` to jump directly to the marked record. Compaction happens before sending that record's model request. The top-level `compaction_point` supplies its zero-based `request_index`, one-based `request_number` and `before_actual_call_number`, preceding history tokens, and remaining actual calls. The index CSV also includes `cp_request_number`, `cp_before_actual_call_number`, and `cp_completed_actual_calls`. These annotations sit outside the original model request and response. The `metrics` object retains historical measurements from the collection stage.

The unpacking script can upgrade an existing AppWorld file whose hash matches a recorded previous publication. It preserves locally modified files by reporting a conflict before restoring any files.

The [all-runs table](all-runs.csv) summarizes 867 candidate repeats. The selected JSON files contain the full records for the 125 exported trajectories. Historical source paths in the metadata identify the local collection workspace. [Machine-readable rules](selection-rules.json) preserve the candidate order, quotas and tie-breaking rules. [Tokenizer provenance](tokenizer.json) records the common offline Qwen tokenizer and template used to measure tool history. The [file manifest](manifest.json) contains hashes for all 125 trajectory files and the AppWorld bundle.

The local collection environment used AppWorld 0.1.3.post1 and Python 3.12 to create and restore the bundle.

## Additional travel trajectories

The separate [travel cohort](travel/README.md) adds 15 GPT-5.1 and 17 Claude Haiku 5.5 historical BFCL trajectories, with their own index, all-repeat measurements, compaction boundaries and provenance. Its original multi-call execution, 2,048-token output budget and one shared-batch boundary differ from the original single-tool cohort above; the existing 125-file selection and split remain unchanged.

## Vehicle trajectories

The separate [vehicle cohort](vehicle/README.md) publishes 102 eligible
representative trajectories across GPT-5.1, Muse, Qwen, Gemini and Claude
Sonnet 4.5, following the travel format. All 600 candidate runs, native source
states, original/corrected API data, earlier graph artifacts and checksums are
retained. The pinned common tokenizer reproduces all 32 travel measurements.
Original multi-call collection and complete request batches are preserved;
there are no new model API calls or changes to the existing cohort/splits.

## Trading selection and derived views

The [Trading export](trading/SELECTED.md) adds 86 representatives from the
2026-12-01 sanitized source release, including complete request/response records,
compaction annotations and all-three-repeat measurements. This is a frozen
historical selection; the contributor's later corrected release is linked there
and is now separately selected in [corrected-v2](trading_corrected_v2/README.md). The combined index prefers eligible corrected representatives for overlapping model/task/conditions; all old files remain preserved.

[Mechanically split travel views](travel_single_call/README.md) retain all 32
original travel records as a separate derived format. They are not fresh
single-tool model runs and do not add entries to the combined inventory.
