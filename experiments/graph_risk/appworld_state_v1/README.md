[English](README.md) | [中文](README.zh-CN.md)

# Transferring the BFCL State risk model to AppWorld

On the 80 [phase 1 tasks](../appworld_phase1_80/README.md), **State v1 + Risk passed 40/80 and used 21.70% fewer tokens** than full-history Identity, which passed 37/80. Normal contributed one net gain and Challenge contributed two. We had already reviewed the earlier results for these tasks, so this is a paired retest.

## What changed

We froze the [four-domain BFCL State model](../joint_20261220/README.md) after one epoch on 120 training families. AppWorld supplied no weight updates. We kept the State graph, candidate operations, dependency protection and risk scorer inputs fixed. The change was how the solver reads the selected graph.

From request 3 onward, each request rebuilds State from the observed Python history and keeps the latest exchange verbatim. The new view, `repl_state_v1`, lists earlier steps in order with code, results and any unexecuted text. It groups the last reported variable summaries at the end with their source steps, preserves earlier changes and marks removals from the listing. The summaries are partial. The view uses no task-specific rules.

**State v1 Only** renders the unedited graph. **State v1 + Risk** scores the allowed edits and STOP, applies the highest-scoring choice and repeats until STOP, with a limit of 128 edits per request. It can remove assistant statements or project result fields. It cannot drop entire interactions. Both variants render only the selected state.

## How we evaluated it

1. **Check the view on Train.** We prioritized task success. On the first 25 tasks, Graph Only passed 15 and Identity passed 16. We continued with the other 25, where both passed 14. Graph Only finished one pass behind.
2. **Add frozen Risk on the same 50 tasks.** The goal was to match or exceed Identity's pass count and save at least 10% of total tokens. State v1 + Risk met both criteria. Compared with Graph Only, it gained eight tasks, lost seven and saved another 6,357 tokens (0.23%). Most of the observed Train savings were already present with Graph Only.
3. **Retest 40 Normal and 40 Challenge tasks.** We used the same view and checkpoint on both splits and reused the phase 1 controls. This version had no separate Dev evaluation. We did not run Graph Only on these 80 tasks, so the Test comparison measures the combined system and cannot isolate the contribution of Risk.

## Results

| Split | Method | Passed | Pass rate | Online tokens | Savings vs. Identity |
| --- | --- | ---: | ---: | ---: | ---: |
| Train | Identity | 30/50 | 60.00% | 3,315,829 | — |
| Train | Original State + Risk | 30/50 | 60.00% | 2,794,150 | 15.73% |
| Train | State v1 Only | 29/50 | 58.00% | 2,817,494 | 15.03% |
| Train | State v1 + Risk | 30/50 | 60.00% | 2,811,137 | 15.22% |
| Normal | Identity | 20/40 | 50.00% | 2,658,168 | — |
| Normal | Original State + Risk | 19/40 | 47.50% | 2,723,705 | -2.47% |
| Normal | State v1 + Risk | 21/40 | 52.50% | 1,942,857 | 26.91% |
| Challenge | Identity | 17/40 | 42.50% | 4,217,923 | — |
| Challenge | Original State + Risk | 15/40 | 37.50% | 3,507,761 | 16.84% |
| Challenge | State v1 + Risk | 19/40 | 47.50% | 3,441,246 | 18.41% |
| Test | Identity | 37/80 | 46.25% | 6,876,091 | — |
| Test | Original State + Risk | 34/80 | 42.50% | 6,231,466 | 9.37% |
| Test | State v1 + Risk | 40/80 | 50.00% | 5,384,103 | 21.70% |

Of the 80 tasks, both Identity and State v1 + Risk passed 32 and failed 35. State v1 + Risk gained eight and lost five, a net gain of 3.75 percentage points. On the 32 shared successes, tokens fell from 2,436,123 to 1,827,852 (24.97%). These are single-run observations. Each method can change the actions and length of a trajectory.

We used GPT-4.1-2025-04-14 at temperature 0 and seed 42, with up to 45 requests per task and 4,096 output tokens per request. Each method has one trajectory per task, scored by AppWorld's official tests. Identity keeps full history. We reused matching request prefixes, including the first two Identity requests for each Test task. Online totals sum reported input and output across all requests, including failures, cached input and reuse. Local scoring is excluded. Savings equal one minus the method total divided by the Identity total for the same tasks.

## Verify the results

Run `python3 verify.py` here with the repository's [phase 1 records](../appworld_phase1_80/cases.csv) present. The [script](verify.py) uses only the Python standard library. It checks the paired controls and recomputes [totals and paired changes](summary.json) from [440 task and method records](cases.csv). The [protocol](protocol.json) records the checkpoint hash, edit settings, solver limits and evaluation scope. Verification makes no API calls.
