# Constrained state oracle and learned operation selection

## Question and method

Can an agent read less history while preserving task success? The pipeline turns completed user turns into a state graph, edits the graph's retained source evidence, and delivers the result with the current native user/tool interaction to GPT-4.1.

The v3 teacher uses a fixed operation grammar: delete a completed tool interaction, delete an assistant statement, project one return field, materialize a current-state checkpoint, or STOP. Legal shortening operations are enumerated from observed history. The teacher protects future reference dependencies, explicit requests for complete receipts, and observed state-changing or failed operations. It greedily chooses the shortest eligible source edit, then an eligible checkpoint, then STOP.

A checkpoint materializes inherited state, consolidates observed booking/cancellation/budget/session receipts, and preserves other retained observations. It reads existing evidence. Historical user text and the current native turn remain visible. The TravelAPI mappings are tool-level adapters shared across cases. Teacher selection has no per-question-number branches; offline reference-plan authoring can contain task-specific templates.

## Data and training

The dataset consists of 50 BFCL `multi_turn_long_context` travel families, numbered 150–199. A deterministic split with seed 20261202 assigns 30 to training, 10 to validation, and 10 to test; see the [exact split](../../experiment/graph_risk/risk_model/risk_model_training/travel_summary/executions/travel_fifty/metadata/splits.json). Failed identity cases are retained. Offline teacher labels were generated for all partitions; only training labels entered the optimizer.

The risk model is Qwen2.5-1.5B with rank-8 LoRA on `q_proj` and `v_proj`, alpha 16, dropout 0.05, and a trainable scalar classification head. Initialization uses the fresh base model. Learning rate is 0.0001 and gradient accumulation is eight decisions. The loss is binary cross entropy: the teacher's one selected operation is positive, all remaining operations are negative; positive and negative groups each receive half the decision weight. The training partition contains 210 observed stages, 1,430 decisions, and 14,182 candidate inputs.

The input contains exactly `information` and `operation`. Information contains the graph and current native interaction. Reward labels, reference plans, future turns, and task numbers are metadata. At learned inference, every legal candidate receives a model score, the highest score is selected, and the same executor applies it. Future-dependent teacher constraints do not filter online candidates. The classifier learns teacher agreement rather than calibrated task-failure risk.

The configured protocol originally allowed two epochs. Epoch one completed; the user stopped epoch two and adopted epoch one. The reported model was not selected by a completed two-epoch comparison.

## Completed results

All token totals below are actual cumulative solver input plus output, including failed cases and replayed prefixes.

| Test method | Official passes | Solver tokens |
| --- | ---: | ---: |
| Historical identity | 9/10 | 387,833 |
| Unedited state graph | 9/10 | 462,404 |
| Original constrained teacher | 6/10 | 361,635 |
| Selected v3 teacher | 9/10 | 312,978 |
| Original learned state policy | 6/10 | 349,386 |
| v3-trained risk model, epoch one | 9/10 | 329,169 |

The v3 risk model preserves exactly the identity passing cases, with only question 196 failing. Its solver tokens decrease 15.13% against historical identity and 28.81% against unedited state. The v3 teacher saves 19.30% against identity. On validation, identity and learned policy both pass the same three cases out of ten; tokens decrease from 425,410 to 370,647, or 12.87%.

Validation normally compares actual solver tokens with a fixed failure penalty of twice the identity-token 90th percentile. Test failure costs use actual consumption. Local risk inference is separate: 2,810 candidate scores, 10,740,358 model-input tokens, and 941.12 seconds for this test. Solver-token savings do not establish end-to-end latency or total-compute savings.

The [machine-readable summary](../../experiment/graph_risk/risk_model/risk_model_training/travel_summary/executions/travel_fifty/reports/results.json) links through its directory to per-question results, historical audits, and source-record hashes. It is a readback archive, not a resumable training run.

## Interpretation and boundaries

Teacher repair used the same ten test cases later reported here. These are exploratory results rather than an untouched holdout. The validation improvement provides additional small-sample evidence, but does not remove this test-design limitation. Historical identity allowed parallel tools; state groups used the single-tool protocol, making the latter the more direct comparison.

The learned test reused 33 previously paid responses from the first user turn across ten cases. All precede graph construction and contain no graph edits; full outgoing requests must match, tool results are re-executed, and all prefix tokens count. Subsequent graph-operation selection uses the trained risk model. Official scoring occurs after the trajectory and does not feed back into decisions.

The publication includes the selected state method and its required shared implementation. Four-category/200-case expansion and evidence/event studies are separate work; this branch makes no performance claim for them.
