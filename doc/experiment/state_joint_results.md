[English](state_joint_results.md) | [中文](state_joint_results.zh-CN.md)

# Four-domain State Graph risk model: completed results

The fixed one-epoch model passes **27/40 questions (67.5%)** and uses
**1,911,515 solver tokens**. On the same questions, historical identity passes
25/40 and uses 2,814,439 tokens: a gain of **5 percentage points** in accuracy
and **32.08% fewer solver tokens**. Training on eight RTX 2080 Ti GPUs completed
in **2h 52m 35s**, and the eight-worker test took **13m 21s**.

This report covers the 2026-12-06 joint run. The earlier travel-only experiment
remains a separate result. The [machine-readable summary](results/state_joint_20261206.json)
contains all 40 question outcomes, matched baselines, configuration and source
hashes. The [execution description](state_eight_gpu_training.md) explains the
acceleration, numerical checks and local artifact locations.

## Same-question results

| Method | Completed questions | Passed | Actual solver tokens |
|---|---:|---:|---:|
| Historical identity | 40 | 25 (62.5%) | 2,814,439 |
| State Graph + trained risk model | 40 | 27 (67.5%) | 1,911,515 |
| Constrained State Oracle | 40 | 30 (75.0%) | 1,903,138 |

The learned model uses 0.44% more tokens than the constrained teacher and
passes three fewer questions. The aggregate improvement over identity is
positive, while the domain results show where the method still falls short.

| Domain | Identity passes | State+risk passes | State Oracle passes | Identity tokens | State+risk tokens | Token change vs identity |
|---|---:|---:|---:|---:|---:|---:|
| Filesystem | 4/10 | 4/10 | 5/10 | 464,880 | 545,902 | +17.43% |
| Vehicle | 3/10 | 7/10 | 8/10 | 485,879 | 439,291 | -9.59% |
| Trading | 9/10 | 8/10 | 8/10 | 1,475,847 | 617,451 | -58.16% |
| Travel | 9/10 | 8/10 | 9/10 | 387,833 | 308,871 | -20.36% |

Evidence+risk has complete outcomes for 39 matching questions; filesystem
question 10 is missing from that baseline. On those **39 questions only**:

| Method | Passed | Actual solver tokens |
|---|---:|---:|
| Evidence Graph + risk model | 22/39 | 1,666,778 |
| State Graph + risk model | 27/39 | 1,810,643 |
| Constrained State Oracle | 30/39 | 1,800,463 |

State+risk passes five more questions than Evidence+risk and uses 8.63% more
solver tokens on this subset. These are different graph/teacher pipelines;
the comparison does not isolate graph format as the sole cause.

## Fixed pipeline and model

The original 200 families retain 30/10/10 per domain: 120 training, 40 validation
and 40 test. The frozen teachers are filesystem v2, vehicle v4, trading domain
receipt v1 and travel checkpoint v3. Their existing labels expand the training
families into **5,301 decisions and 52,324 candidate operations**. Teachers,
labels and splits were not changed to accelerate this run.

The model receives the current information representation plus one candidate
operation and predicts agreement with the teacher. Exact teacher agreement is
1; other candidates are 0. Training uses decision-balanced binary cross-entropy.
Online, deterministic code enumerates all legal operations from visible history;
the risk model scores them, the highest score is applied, and enumeration repeats
until STOP. No teacher-selected test options, future observations or reference
answers are supplied to the policy.

| Setting | Value |
|---|---|
| Base model | Qwen2.5-1.5B, revision `8faed761d45a263340a0528343f099c05c9a4323` |
| Trainable parameters | 1,091,072; Q/V LoRA rank 8, alpha 16, dropout 0.05, scalar head |
| Optimizer | AdamW, learning rate 1e-4, weight decay 0.01, gradient clip 1 |
| Updates | 663; global batch 8 decisions, one epoch |
| Input limit | 131,072 tokens; full inputs and all candidates, no truncation |
| Final training mean BCE | 0.41532338 |
| Selection | Fixed final epoch; validation was not run for selection |
| Solver | GPT-4.1; temperature 0, seed 42, max output 4,096, single-tool responses |
| Test bounds | 60 solver requests and 30 minutes per question |

Training starts from the pinned base, not from the stopped 5080 run. Four
replicas each use two GPUs, chunk token-local computations and recompute
activations. This avoids the earlier long-input activation offload bottleneck.
Length scheduling, dropout streams and floating-point execution differ from the
single-5080 run; this is not a bitwise replay. The completed run used **zero
solver API calls**. The 40-question evaluation used **444 calls**, all settled,
at a reference cost of **$2.623768** under the frozen experiment rates.

## Verification and interpretation

All 40 questions completed without timeout or infrastructure failure. Each
saved official score and solver-token total was checked against its question
records; all ledger requests settled and the ledger closed. GPU resources were
released after evaluation. The final checkpoint hash is
`31582a4f65e43abd87b36ecdfed369bbdecd6f3be6f858af53d8257684e19b0e`.

Solver tokens include input, cached input and output across the entire task;
failed questions retain their actual usage. Local risk inference is separate:
16,860 candidate scores, 121,512,885 candidate-input tokens and 1,614.06 summed
seconds across questions. Shared prefixes reduce physical computation; these
candidate-input counts are not additional billable solver tokens, and the summed
inference time is not parallel wall-clock time.

Historical identity permits parallel tools while the graph arms use a single-tool
protocol. Teacher development used historical feedback, so these are exploratory
comparisons. This batch did not run an unedited State Graph arm on all 40 questions;
it therefore does not isolate the effect of adding risk to an otherwise identical
State Graph baseline. No further training or paid repeats were performed after
observing these test results.

## Inspect or reproduce

For the completed host-local run, these commands inspect existing results without solver calls:

```bash
python -m json.tool doc/experiment/results/state_joint_20261206.json
/nobackup/ruqi/envs/risk-lora-v1/bin/python -B scripts/state_eight_gpu_test.py status
```

The `status` command refreshes the local progress summary from saved question files.
The execution scripts preserve the exact paths of this experiment. A new host
must bind its own pinned model, Python environments, identity inputs, output
roots and private credential location in the execution configuration before
running them. New training uses `scripts/state_eight_gpu.py`; the test entry
provides `probe`, `prepare`, `controller` and `status`. Live evaluation requires
`--authorize-api` and an independent open budget ledger. Preserve the completed
run and its closed ledger; do not use reproduction commands to overwrite or
repeat paid attempts. Weights and raw local trajectories remain outside Git.

## Publication checks

The public 40-row summary was recomputed from saved official scores and raw
paid-response usage, and its aggregates, new documentation links and execution
module syntax were verified. The experiment's completed training and test runs
supply the execution evidence; publishing did not launch another experiment.
EverResearch's offline structure check reports five existing violations:
`README.zh-CN.md` is outside its root-file allowlist, and direct file counts
exceed 15 in `tasks/risk_model_training`, `tasks/function_calling/oracle_bfcl`,
`scripts` and `tests/product`. These locations already exceeded the limits at
base commit `b736937`; counts changed from 95 to 98 and 62 to 64 in the first
and third directories, while 37 and 27 stayed unchanged in the others. The
structure check is therefore not reported as passing. Historical directories
and frozen source identities are preserved for this result publication.
