[English](README.md) | [中文](README.zh-CN.md)

# Transferring BFCL risk models to AppWorld · final results on 80 tasks

**Start with the State workflow on the next dataset.** Test whether the solver can work from the graph alone, then add the matching frozen BFCL model. State alone met both targets on this sample, matching or beating Identity on passes while saving at least 10% of online tokens. Event gained one pass and saved 9.57%. Evidence gained two passes on Normal and lost five on Challenge.

| Method | Normal pass | Tokens saved | Challenge pass | Tokens saved | Overall pass | Tokens saved |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Identity | 50.00% (20/40) | — | 42.50% (17/40) | — | 46.25% (37/80) | — |
| State + Risk | 52.50% (21/40) | 26.91% | 47.50% (19/40) | 18.41% | 50.00% (40/80) | 21.70% |
| Event + Risk + P0 | 50.00% (20/40) | 12.59% | 45.00% (18/40) | 7.67% | 47.50% (38/80) | 9.57% |
| Evidence + Risk + P0 | 55.00% (22/40) | 6.56% | 30.00% (12/40) | 18.31% | 42.50% (34/80) | 13.77% |

| Method | Normal tokens | Challenge tokens | Total tokens | Wins / losses vs Identity |
| --- | ---: | ---: | ---: | ---: |
| Identity | 2,658,168 | 4,217,923 | 6,876,091 | — |
| State + Risk | 1,942,857 | 3,441,246 | 5,384,103 | 8 / 5 |
| Event + Risk + P0 | 2,323,579 | 3,894,565 | 6,218,144 | 12 / 11 |
| Evidence + Risk + P0 | 2,483,821 | 3,445,694 | 5,929,515 | 11 / 14 |

**Scope.** These are the selected configurations on the same tasks reviewed in [phase 1](../appworld_phase1_80/README.md). Seven tasks also informed the P0 changes. Event and Evidence received additional prompt changes that Identity and State did not. We lack matched Graph Only runs across all 80 tasks. The table measures each complete system. Isolating the contribution of Risk, the graph view or prompts requires additional controls. Generalization needs an unseen sample.

## What stayed fixed

- **Weights.** Each graph used its own frozen epoch 1 checkpoint from [joint training across four BFCL domains](../joint_20261220/README.md). No AppWorld training, fine-tuning or online oracle guidance. The [phase 1 protocol](../appworld_phase1_80/protocol.json) records the three checkpoint hashes, available operations and sampling settings.
- **Inputs.** Identity keeps full history. Before each solver request, graph methods update memory from observed Python code and execution results, keeping the latest exchange verbatim. Graph Only shows the unedited graph. With Risk, the frozen scorer chooses among allowed edits and stopping, subject to dependency protection. The solver sees the resulting view. When adapting this view, keep the meaning of the operations scored by Risk stable.
- **Measurement.** We sampled 40 scenarios per split, one variant per scenario. GPT-4.1-2025-04-14 ran at temperature 0 with seed 42, at most 45 requests per task and 4,096 generated tokens per request. We used official AppWorld success on one trajectory per method and task. Only identical consecutive request prefixes were reused. Online solving continued from the first difference. Savings equal `1 − total method tokens / total Identity tokens` within each group. Count inputs, outputs, cache hits, reused requests and failures. Exclude local scoring. A shorter request can change later actions and increase the number of requests.

## Three experiments

### State · make the current value easy to find

[State v1](../appworld_state_v1/README.md) kept the Python adapter, graph structure and edit space. From request 3, `repl_state_v1` changed only what the solver saw. It paired code and results in execution order, placed each variable's last reported summary and source step at the end, and kept older changes at their original steps. A fixed legend distinguished unexecuted code, observed results and unknowns. A completed call alone does not establish that a write succeeded.

On the first 25 Train tasks Graph Only passed 15 against Identity's 16. Both passed 14 of the next 25. Graph Only reached 29/50 with 15.03% savings. Adding frozen Risk matched Identity at 30/50 with 15.22% savings. Against Graph Only, Risk gained eight passes, lost seven and saved another 6,357 tokens. **The graph view already accounted for most Train savings.** This revision went directly to the paired Test retest without a separate Dev run. Original State + Risk passed 34/80 with 9.37% savings. The revision passed 40/80 with 21.70% savings.

### Event · indexing past events did not improve the pass count

All five Graph Only experiments on Train started showing history on request 3. The first paired code, status, results and variable changes in time order. The others varied how this history was presented.

| Graph Only | Change | Passed | Savings vs Identity |
| --- | --- | ---: | ---: |
| v1 | Chronological events | 26/50 | 16.48% |
| v2 | Variable shapes, possible sources and previous matching errors | 26/50 | 10.87% |
| v3 | Only the latest changed container shapes added to v1 | 24/50 | 14.45% |
| v4 | Index of last reported variable bindings by source event | 25/50 | 16.66% |
| v5 | Query parameters and observed scope | 25/50 | 16.32% |

v2 recovered five of the ten tasks v1 lost against Identity, yet its total stayed flat. Check whether the solver can locate the current value and inspect new losses alongside recoveries. **The final Event configuration retained the phase 1 default graph**, starting on request 2, with BFCL Event weights and all three P0 changes. It followed a separate path from these five Train variants.

### Evidence · check provenance and inspect what compression removes

**The final table** uses phase 1 Evidence V2 (`observed_repl`, reduced candidates and coverage hints), starting on request 3 with all three P0 changes. **Train v2** below refers to a different view, `repl_evidence_v2`.

Train v1 paired code with observed outputs and variable changes. v2 identified documentation of potentially state-changing APIs as descriptions of capabilities, without inferring permission or execution. They passed 28/50 and 29/50. v7 marked coverage as uncertain under conditions including a collection request and a result reaching the documented default page size. It tied v2 at 29/50 and saved 8.36% compared with v2's 8.92%, both relative to Identity.

On 20 deliberately selected Train tasks, v1 passed 11 and v2 passed 12. Adopting State's ordering and variable summaries (v3) passed 8, adding provenance and operation labels (v4) passed 10, showing query scope (v5) passed 9, keeping two raw exchanges (v6) passed 10, and v7 passed 12. Only those 20 were run for v3–v6. Extra context did not consistently help.

| Train v2 experiment | Passed | Savings vs Identity |
| --- | ---: | ---: |
| Graph Only | 29/50 | 8.92% |
| Add BFCL Risk | 25/50 | 7.78% |
| Protect tool result fields | 27/50 | 18.27% |
| Also require 2% savings | 30/50 | 16.61% |
| Also protect while loops | 32/50 | 16.06% |

At the first edit that would change a request, the last variant fell back to Graph Only for the task if the full input shrank by less than 2% or the edit removed code containing a `while` loop. These runtime rules left weights frozen. It passed 17/30 on the first Dev sample (Identity 15) and 8/20 on the extension (Identity 10), tying at 25/50 with 18.59% savings. Compression actually changed inputs on only 3 and 7 tasks respectively. Test reached 31/80 with 8.11% savings. **A tie can hide low use of compression or offsetting errors.** Combined Dev had 11 wins and 11 losses.

## Three P0 changes shared by Event and Evidence

1. **Narrow the pagination reminder.** Remove broad coverage instructions. Prompt for completeness only when the task asks for all relevant items and parameters or documentation indicate pagination.
2. **Review progress after three consecutive distinct pages of one query.** Ask whether the target was already found and whether full coverage is needed. Both reminders use fixed rules. Neither calls tools nor forces termination.
3. **Reference repeated outputs.** Replace an exact long duplicate in the same graph field with a `$repeat_result` reference only if expansion restores the original and the reference plus legend saves tokens.

| Compared with each phase 1 method | All 80 | Diagnostic 7 | Remaining 73 | Token change on 73 |
| --- | ---: | ---: | ---: | ---: |
| Event | 37 → 38 | 1 → 3 | 36 → 35 | −363,999 |
| Evidence | 33 → 34 | 2 → 3 | 31 → 31 | +169,081 |

Evidence saved 956,387 tokens on the seven tasks, outweighing the increase elsewhere. References appeared on 32 Event and 28 Evidence tasks. Neither method triggered the second reminder. The bundle changed both prompts and graph text, so these results cannot identify the effect of any single change. The remaining 73 tasks had also been reviewed.

## Protocol for the next dataset

1. Split Train, Dev and Test by scenario before inspecting results. Set pass and online savings targets in advance. Save one shared full-history Identity baseline.
2. Tune only the solver's view on Train. With identical histories, check that scorer inputs, candidates and dependency protection remain stable. Diagnose a small group of difficult cases, then compare Graph Only against Identity on all Train tasks, prioritizing success. Check overwritten variables, unexecuted code after exceptions, and documentation versus observed effects.
3. Freeze the view and add the matching BFCL checkpoint. Compare against Graph Only. Record the first input-changing edit, actual compression use, paired gains and losses, and the longest trajectories. Evaluate extra prompts such as pagination reminders separately under matched conditions.
4. Check both targets on diverse Dev tasks excluded from selection. Make sure enough tasks actually trigger compression. Lock the configuration and evaluate once on independent Test with a Graph Only control. After any changes informed by Test, reserve a fresh sample for confirmation.

## Data and verification

Run `python3 verify.py` here. It checks the historical CSVs and all three copies of the main table and prints passes, tokens, paired outcomes and use of the guarded configuration. It recomputes aggregates from recorded official outcomes and usage without calling a model or regenerating trajectories.

- In [Train](train.csv), `state` means Graph Only and `ev1` through `ev7` are Evidence Graph Only. Blanks indicate untested tasks. The four successive Train v2 configurations after Graph Only are `risk`, `fields`, `gate2` and `guard`.
- In [Dev](dev.csv) and [Test](test.csv), `guard_arm` records active compression (risk), fallback (graph) or unchanged inputs (identical). Test columns `state`, `event` and `evidence` refer to the final table. The `source` fields distinguish unchanged trajectories, reused pilot runs and online continuations. The `scope`, `review` and `dedup_refs` fields count the two reminders and repeated-result references.
