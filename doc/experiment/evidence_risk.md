[English](evidence_risk.md) | [中文](evidence_risk.zh-CN.md)

# Four-domain Evidence Oracle and Risk Model evaluation

We trained one Risk Model on 40 BFCL long-context task families on an RTX 5080. After one epoch, we froze the checkpoint and completed 19 GPT‑4.1 tests. The experiment measures whether learned graph edits reduce solver tokens while preserving task success. Evidence Oracle applies one shared rule set per domain to choose edits from the evidence for each question.

## Data and training

We used the existing 30/10/10 family split within each domain. We sampled ten families from each training split with seed `20261202` and five from each original test split with seed `20261204`. Vehicle question 82 was stopped during testing. The table lists the completed test questions.

| Domain | Training questions | Completed test questions |
| --- | --- | --- |
| Filesystem | 1, 7, 11, 13, 16, 25, 26, 28, 33, 36 | 0, 8, 32, 39, 43 |
| Vehicle | 51, 57, 61, 63, 66, 75, 76, 78, 83, 86 | 50, 58, 89, 93 |
| Trading | 101, 107, 111, 113, 116, 125, 126, 128, 133, 136 | 100, 108, 132, 139, 143 |
| Travel | 151, 157, 161, 163, 166, 175, 176, 178, 183, 186 | 150, 158, 182, 189, 193 |

The 40 training families produced 3,389 editing decisions and 104,143 legal candidates. Each candidate input contained the current graph information and the candidate operation. The rule-selected operation received label 1, and all other candidates received label 0. Binary cross-entropy assigned half the decision weight to the positive example and half to the negatives. A sole positive candidate received the full weight. The shared-prefix implementation computed the common context once per candidate group and backpropagated through it.

We started from Qwen2.5-1.5B, revision `8faed761d45a263340a0528343f099c05c9a4323`, and used rank-8 LoRA, 0.05 dropout and AdamW with a learning rate of 0.0001. We accumulated gradients over eight decisions per update. The single epoch took about 3 hours 57 minutes, with 424 optimizer updates and a final mean weighted binary cross-entropy of 0.4010. The protocol fixed checkpoint selection to the end of the first epoch. Testing began after the weights were frozen. This run skipped validation.

## Testing and accounting

Each domain's executor enumerated legal operations. The frozen local Risk Model scored every candidate and selected the graph edit. GPT‑4.1 solved the BFCL tasks using the edited context through the official OpenAI API, with temperature 0, seed 42 and parallel calls disabled. Official BFCL scoring determined task success.

Vehicle question 82 was stopped because local candidate enumeration and scoring took too long. Its 59,175 tokens and $0.083652 count toward run expenditure. The 19 completed questions cost $1.159274. The settled total including question 82 was $1.242926.

## Matched results on 19 completed questions

Each cell reports passes and pass rate, cumulative GPT‑4.1 input plus output tokens, and savings relative to Identity on the same questions. Negative savings indicate higher token use. All completed test trajectories contribute their actual tokens, including failures.

| Domain | Identity | Evidence Oracle | Risk Model |
| --- | ---: | ---: | ---: |
| Filesystem | 1/5 (20.0%) / 253,238 / 0.00% | 2/5 (40.0%) / 213,256 / 15.79% | 2/5 (40.0%) / 261,204 / -3.15% |
| Vehicle | 2/4 (50.0%) / 191,003 / 0.00% | 2/4 (50.0%) / 143,215 / 25.02% | 2/4 (50.0%) / 154,859 / 18.92% |
| Trading | 4/5 (80.0%) / 483,031 / 0.00% | 4/5 (80.0%) / 228,234 / 52.75% | 4/5 (80.0%) / 201,437 / 58.30% |
| Travel | 5/5 (100.0%) / 141,781 / 0.00% | 5/5 (100.0%) / 132,040 / 6.87% | 3/5 (60.0%) / 113,259 / 20.12% |
| **Total** | **12/19 (63.2%) / 1,069,053 / 0.00%** | **13/19 (68.4%) / 716,745 / 32.96%** | **11/19 (57.9%) / 730,759 / 31.64%** |

Identity and Evidence Oracle use archived results. The Risk Model column comes from the new 5080 run. Historical Identity allowed parallel tool calls, and Evidence Oracle and Risk Model used the single-tool protocol. Earlier feedback informed selection of the shared rule sets. The table describes performance on these 19 matched questions.

The [State Risk study](state_risk.md) and its existing execution entry points cover the separate travel state-graph experiment. The 5080 weights, raw traces and machine configuration are retained with the original run.
