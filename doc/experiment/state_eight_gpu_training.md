# State joint training on eight RTX 2080 Ti GPUs

This execution variant starts from `b736937daba82c94f9dfa6225756f353821ec820`.
It uses the frozen filesystem v2, vehicle v4, trading receipt v1, and travel
checkpoint v3 labels. All 5,301 decisions and 52,324 candidates in the original
120 training families are retained. The 40 validation and 40 test families do
not participate in optimizer updates or timing-based execution choices.

The research configuration remains Qwen2.5-1.5B at revision
`8faed761d45a263340a0528343f099c05c9a4323`, rank-8 Q/V LoRA, alpha 16,
dropout 0.05, AdamW learning rate 1e-4 and weight decay 0.01, gradient norm
limit 1, and one epoch. Positive candidates receive half the decision's BCE
weight and all negatives share the other half; a single positive receives
weight one. Each optimizer update averages exactly eight decisions, except
the last partial batch. The fixed final epoch is selected. Training makes
zero solver API calls.

Each replica uses two GPUs: embedding and layers 0–13 on the first, layers
14–27 and the score head on the second. Four replicas process whole decisions
in parallel. Gloo sums only trainable gradients on the CPU (about 4.4 MB per
replica per update); layer activations are not offloaded. The machine lacks
CUDA peer access, so the single hidden-state stage crossing can be host-staged.
Token-local linear, normalization and MLP operations are chunked, and nested
checkpointing recomputes activations. Full causal attention, full input tokens,
shared candidate prefixes, and isolated candidate branches are preserved.

This is an execution variant, not a bitwise replay of the single-5080 run.
Length-aware decision scheduling, per-replica dropout streams, token chunking,
and deterministic attention kernels change numerical execution. Logits and
gradients are compared with the original implementation with dropout disabled.
A second check verifies exact next-update replay after a full checkpoint,
including dropout RNG and optimizer state. A four-replica check tests both
8-decision and 5-decision updates, gradient synchronization, identical replica
weights, and durable replay. Pilot weights are discarded; formal training
starts from the pinned base, not the interrupted run's progress log.

The timing pilot samples each populated domain/length stratum, including the
longest 101,510-token candidate, the widest 79-candidate decision, and decisions
requiring several prefix groups. Every measured decision completes forward,
backward, clipping, and an optimizer update. The forecast is weighted by the
entire cached training workload and the actual four-replica dispatch. It covers
all observed timing residuals, then adds 30% headroom, synchronization/saving
allowance, and ten minutes for startup. Formal training is permitted only if
this conservative estimate is at most eight hours and all correctness/memory
checks pass. Shared-machine availability remains an external uncertainty.

Every completed optimizer update publishes an atomic full checkpoint containing
trainable weights, optimizer, GradScaler, all replica RNG states, data/runtime
identity, and progress. Restart scans completed files, including a file published
just before an interruption prevented updating the pointer. All old checkpoints
and all failed pilot records are preserved.

Entry point: `scripts/state_eight_gpu.py`. Runtime artifacts and cached token IDs
are under `/nobackup/ruqi/state-joint-eight-gpu-20261206`, linked from the checkout's
`experiment/graph_risk/risk_model_training/state/executions/state_joint_eight_gpu`.
The timing gate and actual training results are separate JSON reports. A passed
pilot is never reported as completed training or as solver performance.

## Pilot results on this host

All 39 stratified decisions / 758 candidates completed full updates. The longest
101,510-token decision took 546.28 seconds with deterministic kernels and peaked
at 8.97 GiB per GPU; the 56,911-token three-group decision took 522.45 seconds.
The full-workload forecast is 3.13 hours, or 4.72 hours including the conservative
allowances. The gate is below the user-specified eight-hour ceiling.

Token-cache checks matched original HF tokenization exactly. Single-candidate
and multi-candidate forward/gradient checks passed with nonzero LoRA B weights
(logit absolute tolerance 0.015, per-tensor gradient relative L2 tolerance 0.05;
FP16 chunked matrix products can differ numerically). Checkpoint replay produced
identical weights and losses. The four-replica check passed both global batch 8
and partial batch 5, with identical replica weights and identical resumed update.
A complete checkpoint took about 0.065 seconds in that check.

The launcher stops all its workers if one fails. The background supervisor can
retry a resource/process fault at most twice from a full checkpoint after the
GPUs are free and the remaining wall-time forecast still fits eight hours. It
never terminates other users' processes or silently changes data/model settings.
Other errors remain recorded for diagnosis.

## Completed training and eight-GPU evaluation

The one-epoch run completed all 5,301 decisions / 52,324 candidates in
10,354.82 seconds (2h 52m 35s), with 663 optimizer updates and mean weighted
BCE 0.41532338. The final checkpoint SHA-256 is
`31582a4f65e43abd87b36ecdfed369bbdecd6f3be6f858af53d8257684e19b0e`.
Training used no solver API calls and no validation/test outcomes.

The user authorized testing on all eight GPUs. The evaluation entry point is
`scripts/state_eight_gpu_test.py`, with results under
`/nobackup/ruqi/state-joint-eight-gpu-test-20261206`. Each GPU holds one frozen
inference copy. Eight workers each process five of the original 40 held-out
questions, using the unchanged State operation adapter and GPT-4.1 settings.
All workers share one locked $15 solver ledger. The published recipe, path
relocations, checkpoint identity, execution sources and original test split
are recorded separately from the training run.

Inference uses the same chunked token-local operations as training, with no
backward activations. On a training-data comparison, logits exactly matched
the two-GPU training implementation. Against the original unchunked GEMMs,
the largest difference was 0.0234375 logits and the selected operation matched;
this floating-point difference is retained in the diagnostic report. A full
101,510-token decision with 20 candidates took 40.59 seconds and peaked at
5.57 GiB; the widest 79-candidate probe peaked at 3.37 GiB. No input truncation
or candidate pruning is used. These checks involve no solver API requests.

Question attempts are isolated and never blindly repeated. The existing
30-minute per-question limit remains in force; interrupted/infrastructure
outcomes retain partial cost and are not presented as zero-token failures.
Completed questions report official accuracy and actual solver tokens,
including failed questions. Local risk inference tokens/time are separate.
Final aggregation verifies paid-response token totals and official scores,
and compares with frozen identity, State Oracle, and Evidence+risk baselines
on matching completed questions. The packaged baselines contain 40 complete
State Oracle outcomes and 39 complete Evidence+risk outcomes; missing outcomes
are explicitly excluded only from the corresponding paired comparison.

## Completed test results

All 40 questions completed: 27 passes, 1,911,515 actual solver tokens, 800.72
seconds wall time and $2.623768 reference API cost. See the [full result report](state_joint_results.md)
([中文](state_joint_results.zh-CN.md)) for domain-level tradeoffs, same-question
baselines, local risk inference accounting and the auditable question table.
