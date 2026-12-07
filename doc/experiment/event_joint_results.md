[English](event_joint_results.md) | [中文](event_joint_results.zh-CN.md)

# Event oracle and risk model: final-epoch test results

The Event risk model completed all 40 tests: **25/40 official passes and 1,807,962 solver tokens**. Against historical Identity, the pass count is unchanged and tokens fall **35.76%**. Event oracle passes 28/40 with 1,846,363 tokens: the learned policy uses 2.08% fewer tokens but loses three passes. Equal total passes against Identity does not mean the same individual questions passed.

## Full 40-question cohort

| Method | Passed | Pass rate | Solver tokens |
| --- | ---: | ---: | ---: |
| Identity | 25/40 | 62.5% | 2,814,439 |
| State oracle | 30/40 | 75.0% | 1,903,138 |
| State + risk model | 27/40 | 67.5% | 1,911,515 |
| Event oracle | 28/40 | 70.0% | 1,846,363 |
| Event + risk model | 25/40 | 62.5% | 1,807,962 |

Evidence is reported below only on the established common 38-question cohort; an incomplete full-40 Evidence result is not filled in.

| Domain | Identity passed / tokens | Event oracle passed / tokens | Event + risk passed / tokens |
| --- | ---: | ---: | ---: |
| Filesystem | 4/10 / 464,880 | 4/10 / 433,568 | 3/10 / 415,895 |
| Vehicle | 3/10 / 485,879 | 6/10 / 442,962 | 5/10 / 437,106 |
| Trading | 9/10 / 1,475,847 | 9/10 / 636,599 | 9/10 / 625,483 |
| Travel | 9/10 / 387,833 | 9/10 / 333,234 | 8/10 / 329,478 |

## The branch's fixed matched 38 questions

Exclude questions 10 and 82 from every method, matching the pre-existing Evidence/State analysis. This is a cohort definition, not a filter for questions that passed.

| Method | Passed | Pass rate | Solver tokens | Saved vs. Identity |
| --- | ---: | ---: | ---: | ---: |
| Identity | 25/38 | 65.79% | 2,632,888 | 0.00% |
| Evidence oracle | 29/38 | 76.32% | 1,529,931 | 41.89% |
| Evidence + risk model | 22/38 | 57.89% | 1,611,599 | 38.79% |
| State oracle | 30/38 | 78.95% | 1,743,242 | 33.79% |
| State + risk model | 27/38 | 71.05% | 1,753,420 | 33.40% |
| Event oracle | 28/38 | 73.68% | 1,736,376 | 34.05% |
| Event + risk model | 25/38 | 65.79% | 1,707,940 | 35.13% |

See the [comparison, figure and per-question CSV](../../experiment/graph_risk/risk_model_training/evidence/analysis/matched_38/event_state_evidence/README.md). The 40- and 38-question totals must not be mixed.

## Training and evaluation

- Four domains, 200 families with the fixed 120/40/40 train/validation/test split, 30/10/10 per domain.
- Fresh **Qwen2.5-1.5B + rank-8 LoRA**, applied to q/v projections with a scalar risk head; 1,091,072 trainable parameters. One epoch, learning rate 1e-4 and decision-balanced BCE over all legal candidates.
- 4,744 training decisions and 118,696 candidates; 593 global updates at eight decisions per update. Eight RTX 2080 Ti cards in four paired replicas; formal training took **13,062.40 seconds (3 h 37 min 42 s)**, excluding preparation and prechecks.
- Fixed final-epoch checkpoint, SHA-256 `dc232bcfd974ce9f09eb6fd19835f8c365826d85ad5608900fb06f708369860f`. Validation and test outcomes did not select the checkpoint. Retained checkpoints comprise the latest five, permanent approximately 25%/50% snapshots, and final weights; weights and generated labels remain local.
- Eight independent single-GPU evaluation workers. GPT-4.1 solver, temperature 0, seed 42, single-tool calls. The learner enumerates every legal candidate from visible history/current input and public tool context, scores every candidate, applies exhaustive argmax with canonical tie-breaking, and uses the same executor as training. It does not read teacher options, future references or oracle labels.
- Full inputs, no truncation; maximum configured risk input 131,072 tokens. A 101,750-token training stress input passed single-GPU inference at 5.56 GiB peak allocated memory; the 1,444-candidate stress input also passed. Short-input inference logits exactly matched the trained two-GPU execution.

## Audits and accounting

All 403 solver requests were settled, with no unknown requests. The recorded reference API cost is **$2.253492**. The final audit checks all 40 summaries against official scores, delivered requests against paid records, and 24,553 finite candidate scores against exhaustive argmax. Solver token totals are audited from paid response usage, including failed completed questions.

Local risk inference separately consumed **220,487,671 input tokens** over 24,553 candidate scores and **1,767.56 seconds summed across workers**; this is neither solver token usage nor end-to-end wall time. [Machine-readable summary](results/event_joint_20261207.json), [audit and cost records](../../experiment/graph_risk/risk_model_training/evidence/analysis/matched_38/event_state_evidence/audit/).

This publication freezes the completed test result. Validation outcomes are not included and cannot change this final-epoch selection. No solver experiment is run by the plotting/readback commands.

## Interpretation limits

Historical Identity permits parallel tool calls; the graph experiments use single-tool calls. Teacher development previously consulted these test families, so this remains an exploratory comparison. The Event run measures the learned policy at its original argmax setting; no Event threshold sweep or new solver run at another threshold is claimed. The existing Evidence/State threshold plots retain their original meaning. Full paid trajectories, local caches, credentials and model weights are not committed.
