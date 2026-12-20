[English](README.md) | [中文](README.zh-CN.md)

# Evidence and State on 38 matched questions

**New results.** [Reduced Evidence](../../../../../../doc/experiment/evidence_joint_results.md) passed 26 of these 38 questions with 1,540,570 solver tokens. The figures below retain the original Evidence result of 22/38.

Each method is evaluated on the same 38 completed questions from four domains. The State run completed all 40. Questions 10 and 82 are excluded from the paired analysis.

| Figure | What it measures |
| --- | --- |
| [Solver tokens and pass rate](state_evidence/cost_success_state_evidence_identity.png) | Each point summarizes one method on all matched questions or within one domain. Identity sets the 100% token baseline. |
| [Compaction and solver savings](state_evidence/state_evidence_question_compaction.png) | Each point shows graph compaction and actual solver tokens saved against Identity for one question with a defined compaction rate. |
| [Threshold sweep](state_evidence/state_evidence_thresholds_full_zoom.png) | Both panels show offline replay of logged edits. The right panel enlarges the high-score region. Pass rates were measured only in the original solver runs. |
| [Trading edits](figs/iclr/qwen/png/03_trading_edit_behavior.png) | Evidence editing behavior on the trading questions. |

The [outcomes](state_evidence/matched_outcomes.csv) contain one row per question and method. The [threshold table](state_evidence/state_evidence_thresholds_38.csv) contains 201 gates per model. The [State report](../../../../../../doc/experiment/state_joint_results.md) covers all 40 questions. The [Evidence study](../../../../../../doc/experiment/evidence_risk.md) documents the pinned experiment.

Run these commands at the repository root with Python, Matplotlib, pandas and NumPy to redraw the main figures using the published tables and State edit trace.

```sh
python scripts/evidence_paired_figures.py plot
python scripts/state_evidence_figures.py
```

The experiment implementations are pinned in [Evidence](../../../../../../vendor/toolcallmemory) and [State](../../../../../../vendor/state-toolcallmemory). The State training and evaluation entry points are `scripts/state_eight_gpu.py` and `scripts/state_eight_gpu_test.py` inside the State checkout.

## Add Event to the comparison

The [three-graph comparison](event_state_evidence/README.md) adds the frozen Event oracle and Event + risk model on exactly the same 38 questions, with all three oracle/risk pairs tabulated. The original two-model plots and threshold sweeps above remain their original measurements.
