[English](README.md) | [中文](README.zh-CN.md)

# Event, State and Evidence on the same 38 questions

**New results.** [Reduced Evidence](../../../../../../../doc/experiment/evidence_joint_results.md) passed 26 of these 38 questions with 1,540,570 solver tokens. The figures below retain the original Evidence result of 22/38.

Event uses exactly the same 38 question IDs as the existing Evidence/State analysis, excluding 10 and 82 uniformly. Identity is the shared token baseline; the cohort includes both passed and failed completed questions.

| Method | Passed | Pass rate | Solver tokens | Saved vs. Identity |
| --- | ---: | ---: | ---: | ---: |
| Identity | 25/38 | 65.79% | 2,632,888 | 0.00% |
| Evidence oracle | 29/38 | 76.32% | 1,529,931 | 41.89% |
| Evidence + risk model | 22/38 | 57.89% | 1,611,599 | 38.79% |
| State oracle | 30/38 | 78.95% | 1,743,242 | 33.79% |
| State + risk model | 27/38 | 71.05% | 1,753,420 | 33.40% |
| Event oracle | 28/38 | 73.68% | 1,736,376 | 34.05% |
| Event + risk model | 25/38 | 65.79% | 1,707,940 | 35.13% |

![Cost and success for three graph families](cost_success_event_state_evidence.png)

The learned policies and their constrained oracles are separated in the two aggregate panels; the four domain panels compare learned policies against Identity. Every percentage uses the same questions within that panel. The figure does not show a threshold sweep.

[Per-question outcomes](matched_outcomes.csv) contain 266 rows (38 questions × 7 methods). [Summary CSV](summary.csv), [summary JSON](summary.json) and [PDF figure](cost_success_event_state_evidence.pdf) are derived from those rows. [Full 40-question Event report](../../../../../../../doc/experiment/event_joint_results.md), [source summary](../../../../../../../doc/experiment/results/event_joint_20261207.json), and [audits](audit/).

From the repository root, validate with standard-library Python, or redraw with Matplotlib:

```sh
python scripts/event_state_evidence_figures.py --check
python scripts/event_state_evidence_figures.py
```

The check cross-references the original Evidence/State CSVs, the pinned State result, and the Event result summary. It does not run training or paid solver calls. The full Event test has 25/40 passes and 1,807,962 solver tokens; the matched 38 subset has 25/38 passes and 1,707,940 tokens. Historical Identity uses a different tool-call protocol; teacher development previously used these test families. Local risk compute is reported separately in the Event report.
