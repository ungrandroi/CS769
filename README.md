# CS769 — Graph Memory for Tool-Using Agents

This project studies graph memory for tool-using agents in the Berkeley Function Calling Leaderboard (BFCL), using a locally hosted **Qwen3.8-27B-Q8_0** model. The completed studies cover 13 filesystem-only task families and 37 additional families combining filesystem tools with Twitter, messaging, ticketing, or mathematics tools. These are simulated APIs, not a real Bash shell. Four conditions per family give 200 task-condition instances; repeated seeds are repetitions, not additional task families.

## AppWorld transfer · final results on 80 tasks

Each graph uses its own frozen BFCL risk model. **State** passed three more tasks than full-history Identity and saved **21.70%** of online solver tokens. Savings in each column use the corresponding Identity total.

| Method | Normal pass | Tokens saved | Challenge pass | Tokens saved | Overall pass | Tokens saved |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Identity | 50.00% (20/40) | — | 42.50% (17/40) | — | 46.25% (37/80) | — |
| State + Risk | 52.50% (21/40) | 26.91% | 47.50% (19/40) | 18.41% | 50.00% (40/80) | 21.70% |
| Event + Risk + P0 | 50.00% (20/40) | 12.59% | 45.00% (18/40) | 7.67% | 47.50% (38/80) | 9.57% |
| Evidence + Risk + P0 | 55.00% (22/40) | 6.56% | 30.00% (12/40) | 18.31% | 42.50% (34/80) | 13.77% |

These are paired retests on previously inspected tasks. Event and Evidence also use pagination prompts and reversible deduplication (P0). Seven tasks helped diagnose those changes. The earlier AppWorld tables below document separate stages.

[Transfer procedure, experiments and verification](experiments/graph_risk/appworld_transfer_80/README.md) · [中文报告](experiments/graph_risk/appworld_transfer_80/README.zh-CN.md)

## AppWorld State transfer

With the frozen BFCL State risk model and a revised Python history view, the solver passed three more tasks than full-history Identity and used 1,491,988 fewer tokens on the same 80 tasks reviewed in phase 1. This is a paired retest.

| Split | Method | Passed | Pass rate | Online tokens | Savings vs. Identity |
| --- | --- | ---: | ---: | ---: | ---: |
| Train | Identity | 30/50 | 60.00% | 3,315,829 | — |
| Train | State v1 + Risk | 30/50 | 60.00% | 2,811,137 | 15.22% |
| Test | Identity | 37/80 | 46.25% | 6,876,091 | — |
| Test | State v1 + Risk | 40/80 | 50.00% | 5,384,103 | 21.70% |

[State workflow, Graph Only comparison and verification](experiments/graph_risk/appworld_state_v1/README.md) · [中文报告](experiments/graph_risk/appworld_state_v1/README.zh-CN.md)

## AppWorld phase 1 on 80 shared tasks

The three frozen BFCL risk models and the same full-history Identity baseline each ran on 40 Normal and 40 Challenge tasks. Actual online tokens include input and output on all attempts. Savings are relative to Identity.

| Method | Normal | Challenge | Passed | Pass rate | Actual online tokens | Savings vs. Identity |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Identity | 20/40 | 17/40 | 37/80 | 46.25% | 6,876,091 | — |
| State | 19/40 | 15/40 | 34/80 | 42.50% | 6,231,466 | 9.37% |
| Event | 20/40 | 17/40 | 37/80 | 46.25% | 6,675,402 | 2.92% |
| Evidence V2 | 22/40 | 11/40 | 33/80 | 41.25% | 6,716,821 | 2.32% |

[Study, task bundle and per-task results](experiments/graph_risk/appworld_phase1_80/README.md) · [中文报告](experiments/graph_risk/appworld_phase1_80/README.zh-CN.md)

## Frozen conversion baseline

Graph conversion optimization is frozen as of 2026-11-20. The final Qwen/Muse validation completed all 880 continuations. [Fixed variants, paired metrics and limitations](experiments/bfcl_identity/readout_optimization_v1/final/README.md) define the baseline for subsequent lossy graph editing. Event with and without a compact state index remain explicit variants; no universal capability or efficiency improvement is claimed.

## Start Here

- [Four-domain graph risk models](experiments/graph_risk/joint_20261220/README.md) covers training, the 40-question test and the paired Evidence update. [中文](experiments/graph_risk/joint_20261220/README.zh-CN.md)

- [G9 Evidence Graph integration](docs/g9-memory.md): full-evidence graph replacement, offline example and tests; [118-condition GPT-4.1 comparison](experiments/bfcl_identity/reports/g9-event-matched118-results.md).

- [Experiment index](experiments/bfcl_identity/README.md): main results, historical baselines, development evidence, and exact record locations.
- [Combined 417-prefix results](experiments/bfcl_identity/combined_work1000/README.md): seven paired methods, source-study strata, input metrics, and links to original runs.
- [Filesystem optimization results](experiments/bfcl_identity/lossless_encoding_v1/RESULTS.md): completed and independently audited.
- [Mixed-tool expansion results](experiments/bfcl_identity/mixed_tool_expansion/independent_audit/final.md): completed and independently audited, including the Dedup regression and actual mixed-history subgroup.

The primary research directions are Identity and the selected State-Transition and Event encodings with short outer instructions. Keep their original-format controls and original Event Graph-Dedup for comparison. The newly optimized Dedup encoding remains a negative result, not the recommended default. No experiment is deleted because its score is unfavorable.

## Memory Methods

| Method | Historical ID | Representation |
|---|---|---|
| Identity | `identity` | Original message history |
| State-Transition Graph | `v1-compact` | State snapshot nodes connected by tool-call transition edges |
| Event Graph | `v2-compact` | Execution events, shared objects, and versioned facts |
| Evidence Graph (G9) | `graph-record-view-full` | Complete visible evidence blocks, payload trees and typed ID-reference links; no compression |
| Event Graph-Dedup | `v2-dedup` | Lossless deduplication of repeated provenance relationships; individual tool calls remain distinct |

The graph methods use compact serialization. “Compact” means a more concise encoding of the full graph; it does not guarantee fewer tokens than the original message history. Historical IDs remain unchanged in stored artifacts for reproducibility.

## Experiments

| Experiment | Protocol | Status and results |
|---|---|---|
| Early baseline | Share the first Qwen-generated user turn, then replace history before the second user turn | 26 tasks per method. Official passes: Identity **18/26**, State-Transition Graph **14/26**, Event Graph **17/26** |
| Provenance deduplication: offline | Encode existing Event Graph memories and verify exact reconstruction | Offline serialization and token measurements; no model inference |
| Provenance deduplication: continuation | Continue from the same first-turn checkpoints using Event Graph-Dedup | Official passes: **15/26** |
| History threshold | Replace history when accumulated tool-call and return content reaches 1,000 tokens, excluding tool definitions | **prepared_not_run**: 9 tasks reach the threshold and 17 do not. No continuation scores yet |
| Working-history representation study | Convert once when native working input exceeds 1,000 tokens; select explanations on development histories | Completed precursor in `work1000_research/`; establishes the original-format controls for the next study |
| Lossless encoding optimization | Share Identity history; convert once when native working input exceeds 1,000 tokens, excluding fixed system/tool overhead | **Completed and independently audited.** Of 156 Identity repetitions, 120 trigger conversion. Paired successes: Identity **51/120**, optimized State **51/120**, Event **51/120**, Dedup **49/120**. [Results and limitations](experiments/bfcl_identity/lossless_encoding_v1/RESULTS.md) |
| Mixed-tool expansion | Freeze selected encodings; compare original and optimized formats over the same adapted semantic graphs | **Completed and independently audited.** 37 additional families, 148 conditions, 444 Identity repetitions, 297 triggered prefixes. Identity **120/297**; original → optimized: State **119 → 117**, Event **120 → 125**, Dedup **117 → 101**. [Audit and subgroup results](experiments/bfcl_identity/mixed_tool_expansion/independent_audit/final.md) |

The early baseline and deduplication continuation have one run per task condition. The newer lossless study uses repeated seeds and exact payload restoration, without pruning, semantic merging or summarization. Its optimized per-request inputs remain larger than Identity; equal aggregate successes do not prove equivalent ability. These earlier studies evaluated graph construction and serialization. The separate four-domain study linked above evaluates learned editing policies.

Only 81 of the expansion's 297 converted prefixes actually contain non-filesystem calls. All three optimized methods have fewer successes than their own controls in that subgroup; the overall Event gain does not establish better mixed-history handling. Expansion to wholly non-filesystem task families remains future work.

## Repository Layout

- `scripts/manage.py`: unified CLI for running experiments, auditing records, preparing checkpoints, probing codecs, and rendering reports.
- `scripts/workflows/`: experiment-specific workflows.
- `scripts/core/`: shared graph builders, codecs, model transport, scoring, batch scheduling, and frozen-source loading.
- `tests/`: unit tests and batch-safety checks.
- `experiments/bfcl_identity/qwen27b_experiment/`: complete early baseline records for 26 tasks and three methods.
- `experiments/bfcl_identity/v2_provenance_dedup_probe/`: offline Event Graph provenance-deduplication study.
- `experiments/bfcl_identity/qwen27b_dedup_eval/`: 26 evaluated Event Graph-Dedup continuations.
- `experiments/bfcl_identity/history1000_eval/`: prepared checkpoints for the pure 1,000-token history threshold.
- `experiments/bfcl_identity/lossless_encoding_v1/`: completed repeated-seed encoding study, frozen candidates, request-level reports and independent audit.
- `experiments/bfcl_identity/mixed_tool_expansion/`: completed mixed-tool evaluation, semantic adapters, frozen records and independent final audit.
- `experiments/bfcl_identity/reports/`: historical-baseline reports using the current method names; newer studies keep their own `reports/` directories.
- `visualization/`: user-maintained memory replay interface, including source files and a standalone `index.html`.

## Setup

Clone the repository and its pinned BFCL submodule:

```bash
git clone --recurse-submodules https://github.com/ungrandroi/CS769.git
cd CS769
```

`vendor/gorilla` is pinned to the upstream commit used in the experiments. Exact Python environment records are provided in `experiments/bfcl_identity/conda-explicit.txt` and `experiments/bfcl_identity/requirements.lock.txt`. On a compatible Linux system:

```bash
conda create --prefix "$PWD/.conda/bfcl" --file experiments/bfcl_identity/conda-explicit.txt
scripts/bfcl_python.sh -m pip install -r experiments/bfcl_identity/requirements.lock.txt
```

Lockfiles, frozen scripts, and runtime configurations may contain absolute paths from the original machine; adjust them when migrating to another system. BFCL source code is under `vendor/gorilla/berkeley-function-call-leaderboard/`. Follow its installation instructions to configure a local editable installation.

Model weights, inference-server binaries, the conda environment, and native tokenizer libraries are not included. Tokenizer versions and SHA-256 records are stored in `vendor/qwen-tokenizer-631109b34/`. Exact token counting and full validation require the matching native libraries and GGUF model path. Inference-server configurations are recorded in each experiment's `runtime/` directory. API credentials are excluded from the repository.

## Usage

```bash
# Show available commands
scripts/bfcl_python.sh scripts/manage.py --help

# Audit the existing baseline without model inference
scripts/bfcl_python.sh scripts/manage.py audit baseline

# Prepare a new history-threshold batch without model inference
scripts/bfcl_python.sh scripts/manage.py run history1000 --prepare-only --output /tmp/history-check

# Check CLI routes in the BFCL runtime environment
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=scripts scripts/bfcl_python.sh -m unittest discover -s tests -p 'test_cli.py'

# Check lossless codecs in a Python environment with pytest
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=scripts python3 -m pytest -q tests/test_lossless_state.py tests/test_lossless_event.py
```

See the [CLI guide](scripts/README.md), [experiment usage notes](experiments/bfcl_identity/USAGE.txt), and [active experiment scope](experiments/bfcl_identity/ACTIVE_SCOPE.txt) for details. Some supporting documents remain in Chinese.

Download and open [the visualization page](visualization/index.html) in a browser to explore the saved results without calling a model. Dependencies for regenerating it are documented in the [visualization README](visualization/README.md).

## Reproducibility

The `source_code/` directories inside historical experiments contain frozen implementation snapshots. Preserve them together with their original records. Audit commands load these snapshots and write rebuilt reports separately, allowing active code to evolve without overwriting historical evidence.

Upstream BFCL code and tokenizer headers remain subject to their respective licenses.
