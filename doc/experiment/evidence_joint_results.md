[English](evidence_joint_results.md) | [中文](evidence_joint_results.zh-CN.md)

# Reduced Evidence across four domains

On the [same 38 questions](results/evidence_matched_38_20261220.csv), the updated Evidence system passed **26 instead of 22** while using **4.41% fewer solver tokens**. It passed 26 of 40 tests and 13 of 40 validation questions. The [run summary](results/evidence_joint_20261220.json) includes all 80 outcomes, training settings and audit totals.

## Comparing the two Evidence runs

| Cohort | Previous passes | Updated passes | Previous solver tokens | Updated solver tokens |
| --- | ---: | ---: | ---: | ---: |
| Fixed 38 | 22/38 | 26/38 | 1,611,599 | 1,540,570 |
| All 39 with a completed previous run | 22/39 | 26/39 | 1,666,778 | 1,595,395 |

The [branch comparison](../../experiment/graph_risk/risk_model_training/evidence/analysis/matched_38/event_state_evidence/README.md) excludes questions 10 and 82 across methods. The earlier full-cohort run timed out on 10 and completed 82. Both count in the new 40-question test.

On the fixed 38, questions 15, 39, 65, 96 and 193 changed from fail to pass. Question 34 changed from pass to fail. The gain was **10.53 percentage points**. Only six pairs changed outcome (two-sided exact McNemar p = 0.219). The local model scored 11,747 candidates, down from 160,137. Solver token totals include failed questions and exclude local scoring.

## Full results

| Domain | Test passes | Test oracle | Test solver tokens | Validation passes | Validation oracle |
| --- | ---: | ---: | ---: | ---: | ---: |
| Filesystem | 4/10 | 5/10 | 423,483 | 3/10 | 5/10 |
| Vehicle | 6/10 | 6/10 | 412,355 | 3/10 | 5/10 |
| Trading | 9/10 | 9/10 | 495,472 | 5/10 | 6/10 |
| Travel | 7/10 | 9/10 | 329,202 | 2/10 | 4/10 |
| **Total** | **26/40** | **29/40** | **1,660,512** | **13/40** | **20/40** |

Validation used 1,722,926 solver tokens. On the same 40 tests, [State](state_joint_results.md) passed 27 with 1,911,515 tokens and [Event](event_joint_results.md) passed 25 with 1,807,962. Historical Identity passed 25 with 2,814,439 tokens and allowed parallel tool calls.

## Training and evaluation

The updated policy filters edits by field and stage, executes single choices automatically and groups final cleanup under one finish action. With the same 120 training families, this reduced 11,239 decisions and 436,522 candidates to 5,898 decisions and 52,975 candidates. Replaying oracle choices reproduced the exact solver inputs for 872 historical requests.

We trained Qwen2.5-1.5B with rank-8 LoRA for one epoch on eight RTX 2080 Ti GPUs. Training took 3 h 04 min 29 s for 738 updates. We froze the final checkpoint before evaluation. GPT-4.1 ran once per question with temperature 0, seed 42 and single-tool calls. The audit reconciled all 855 requests with 3,383,438 solver tokens.

This comparison is exploratory. Teacher development used validation and test families. The runs also differ in training setup, so the observed change cannot be attributed to candidate filtering alone.
