# Source map and publication scope

## Runtime and selection

`scripts/state_risk.py` loads the package through `base/source_package.py` and dispatches the scoped CLI. The inherited repository commands keep their existing paths. The new public installed command is `cs769-state-risk`.

| Behavior | Source |
| --- | --- |
| Read identity sources and split families | `datasets/graph_risk/operation_training.py` |
| Enumerate source edits and render the two model-input fields | `models/graph_memory/operation_space.py` |
| Construct state graphs | `models/graphs/history/`, `models/graphs/mixed_domains/` |
| Protect dependencies and observed state transitions | `tasks/risk_model_training/oracle.py`, `state_preserving_teacher.py` |
| Materialize an observed current-state checkpoint | `tasks/risk_model_training/state_checkpoint.py` |
| Select the v3 teacher operation | `tasks/risk_model_training/state_checkpoint_training.py:teacher_choice` |
| Score and choose online candidates | `tasks/risk_model_training/state_checkpoint_training.py:choose_v3` |
| Build the LoRA model and scalar head | `models/risk_model/__init__.py`, `operation_reward.py` |
| Optimize, validate, and test | `tasks/risk_model_training/training.py`, `solver_execution.py` |
| Preserve current native turns and deliver edited history | `tasks/risk_model_training/state_checkpoint_training.py:project_request` |
| Exact paid-prefix replay | `tasks/risk_model_training/recovery.py` |

Shared graph, delivery, and provider code is included where the selected pipeline imports it. Event/evidence builder dependencies do not imply completed event/evidence risk experiments in this branch. The original reference-plan authoring helper is included for offline source compatibility; its templates are separate from online learned inference.

## Provenance

The export was selected from the local ToolCallMemory checkout at commit `c1cd44c`, including its uncommitted state-risk work. [Source hashes](../../experiment/graph_risk/risk_model/risk_model_training/travel_summary/executions/travel_fifty/metadata/source_manifest.json) identify the original and published versions of each selected Python file. State teacher, checkpoint, model, loss, and online selection algorithms are preserved; only imports, names, and publication paths are adapted.

Publication adaptations are limited to the scoped package/CLI bootstrap, locating the target repository's existing BFCL submodule, and namespace initializers for shared helpers. Configuration resource locations use placeholders. The source manifest records these differences. New publication guides, readback, and test entry points make the selected work reviewable without altering original runs.

The historical first-epoch checkpoint SHA-256 is `6f7c4b5c89a6e165ac4f9279f53a04cf08bda2845c005c030b0acca7451a2168`. Weights remain local. New execution in the publication checkout has a new code identity and must not be presented as resuming the frozen original experiment.

See [publication checks](publication_checks.md) for behavioral verification and structural-check scope.
