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

## RTX 5080 follow-up with 120 training questions

We trained one Risk Model on all 30 training questions from each of the four domains for one epoch. The original 120/40/40 split defined the train, validation and test cohorts. This run skipped validation and froze the prespecified end-of-epoch checkpoint before testing. Supervised training ran on the RTX 5080. During testing, local code enumerated the legal edits, the local Risk Model selected edits by score, and GPT‑4.1 solved the tasks. Within each domain, one shared Evidence Oracle rule set supplied the training labels.

### Training and testing

- We initialized from Qwen2.5‑1.5B revision `8faed761d45a263340a0528343f099c05c9a4323` and used rank-8 LoRA, 0.05 dropout, AdamW, a learning rate of 0.0001, gradient accumulation over eight decisions, and seed `20261202`. Balanced binary cross-entropy used all legal candidates, with backpropagation through shared prefixes. The configured input limit was 131,072 tokens with truncation disabled.
- Training completed **11,239 editing decisions, 436,522 candidates and 1,405 optimizer updates**. The training timer recorded **18 hours 48 minutes 32 seconds**. The final cumulative mean weighted binary cross-entropy was **0.285436**. The 40-question run's value of 0.4010 describes a different training cohort.
- The official OpenAI API ran GPT‑4.1 with temperature 0, seed 42, up to 4,096 output tokens and parallel tool calls disabled. Official BFCL scoring completed for **39 of 40 test questions**. Filesystem question 10 reached the 1,800-second deadline and remained unscored. Vehicle question 82 completed in this run and is in the 39-question comparison.
- The 39 scored questions used **433 requests and 1,666,778 tokens**, costing **$2.395756**. Question 10 used **25 requests and 82,366 tokens**, costing **$0.112844**. The $15 budget recorded **458 settled requests, 1,749,144 tokens and $2.508600** in total, with no pending charges.

### Matched results on 39 scored questions

Each cell gives passes (pass rate), actual cumulative solver tokens and savings relative to Identity on the same questions. Completed failures contribute their actual usage. Identity and Evidence Oracle use archived results. Historical Identity allowed parallel tool calls.

| Domain | Identity | Evidence Oracle | Risk Model (120 train) |
| --- | ---: | ---: | ---: |
| Filesystem | 4/9 (44.4%) / 380,337 / 0.00% | 5/9 (55.6%) / 331,913 / 12.73% | 3/9 (33.3%) / 406,586 / −6.90% |
| Vehicle | 3/10 (30.0%) / 485,879 / 0.00% | 6/10 (60.0%) / 407,265 / 16.18% | 4/10 (40.0%) / 457,131 / 5.92% |
| Trading | 9/10 (90.0%) / 1,475,847 / 0.00% | 9/10 (90.0%) / 501,972 / 65.99% | 9/10 (90.0%) / 501,889 / 65.99% |
| Travel | 9/10 (90.0%) / 387,833 / 0.00% | 9/10 (90.0%) / 351,210 / 9.44% | 6/10 (60.0%) / 301,172 / 22.34% |
| **Total** | **25/39 (64.1%) / 2,729,896 / 0.00%** | **29/39 (74.4%) / 1,592,360 / 41.67%** | **22/39 (56.4%) / 1,666,778 / 38.94%** |

Scored question IDs by domain follow.

- Filesystem — 0, 8, 15, 19, 32, 34, 39, 43, 46.
- Vehicle — 50, 58, 60, 65, 69, 82, 84, 89, 93, 96.
- Trading — 100, 108, 110, 115, 119, 132, 134, 139, 143, 146.
- Travel — 150, 158, 160, 165, 169, 182, 184, 189, 193, 196.

### Matched results for both trained models

The paired comparison uses the 19 completed questions listed for the 40-question study above. Savings use the 40-question model's token count as the denominator.

| Domain | 40 train passes (rate) / tokens | 120 train passes (rate) / tokens | Token savings |
| --- | ---: | ---: | ---: |
| Filesystem | 2/5 (40.0%) / 261,204 | 1/5 (20.0%) / 232,681 | 10.92% |
| Vehicle | 2/4 (50.0%) / 154,859 | 2/4 (50.0%) / 140,651 | 9.17% |
| Trading | 4/5 (80.0%) / 201,437 | 4/5 (80.0%) / 217,692 | −8.07% |
| Travel | 3/5 (60.0%) / 113,259 | 3/5 (60.0%) / 100,567 | 11.21% |
| **Total** | **11/19 (57.9%) / 730,759** | **10/19 (52.6%) / 691,591** | **5.36%** |

The model trained on 120 questions used 39,168 fewer tokens and passed one fewer question on this paired set. Filesystem question 39 was the only pass-status change. In user turn 3, both solvers saw `ls` return `styles.css → index.html → script.js` and correctly named the second file. The 120-question run's solver added an alphabetical interpretation. Before turn 4, both policies removed the prior ordered tool result from the delivered context and retained their respective assistant replies. The 40-question run listed the directory again and read `styles.css`, returning the expected `Hello World!`. The 120-question run directly read `index.html`, returned `Hi World!`, and received `multi_turn:execution_response_mismatch` from BFCL. These trajectories identify the tool call that lost the point. The independent effect of the graph edits on that choice remains uncertain.

### Run records

The 5080 run resides at `experiment/graph_risk/risk_model_training/evidence/executions/joint_shared_prefix_120_40_5080` in ToolCallMemory. Its entry point was `scripts/risk_model_training.py joint-run`. The effective configuration and cohorts are in `metadata/config.json` and `metadata/cohorts.json`. The training, frozen checkpoint, BFCL outcomes and API settlement were verified against `reports/training_progress.json`, `reports/frozen_selection.json`, `reports/test_complete.json` and `metadata/live_budget.json`. Each run stores question 39's edits, solver calls and score under `domains/filesystem/evaluations/test/epoch_1/learned_operations/question_39/`. All comparisons use existing records.

## Reproduce the experiment

This branch pins the [ToolCallMemory implementation](../../vendor/toolcallmemory) used for the joint Evidence method. Access to the ToolCallMemory repository is required to initialize it. Run these commands from CS769. The [reproduction guide](https://github.com/AtheavenMa/ToolCallMemory/blob/edd551c05f87a4d1433a497a1c2b623535fd744e/doc/experiment/joint_evidence_reproduction.md) lists the two Python environments and the pinned Qwen snapshot.

```bash
git submodule update --init --recursive vendor/toolcallmemory
"$EVAL_PYTHON" -m pip install ./vendor/toolcallmemory/third_party/gorilla/berkeley-function-call-leaderboard 'transformers==4.57.3' 'tiktoken==0.14.0'
export TIKTOKEN_CACHE_DIR="$PWD/.conda/tiktoken_cache"
"$EVAL_PYTHON" -c 'import tiktoken; tiktoken.get_encoding("o200k_base")'
"$TRAIN_PYTHON" -B scripts/evidence_risk.py restore
RUN="$PWD/experiment/graph_risk/risk_model_training/evidence/executions/joint_reproduction"
"$TRAIN_PYTHON" -B scripts/evidence_risk.py joint-prepare --root "$RUN" \
  --model-path "$MODEL_SNAPSHOT" --evaluation-python "$EVAL_PYTHON" \
  --credentials "$HOME/.openai_cs769_env" --new-budget-usd 15
"$TRAIN_PYTHON" -B scripts/evidence_risk.py joint-precheck --root "$RUN"
"$TRAIN_PYTHON" -u -B scripts/evidence_risk.py joint-train --root "$RUN"
```

The following command authorizes paid GPT‑4.1 testing of the frozen checkpoint.

```bash
"$TRAIN_PYTHON" -u -B scripts/evidence_risk.py joint-test --root "$RUN" --authorize-api
"$TRAIN_PYTHON" -B scripts/evidence_risk.py status --root "$RUN"
```
