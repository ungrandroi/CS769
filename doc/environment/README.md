# Setup and checks

## Offline review

Use Python 3.10 or later. From the repository root, initialize the existing BFCL submodule and run the study's separate commands:

```bash
git submodule update --init vendor/gorilla
python scripts/state_risk.py --help
python scripts/state_risk.py config
python scripts/state_risk.py status
python scripts/run_state_risk_tests.py
```

The tests use small histories, existing graph builders, and the pinned BFCL tool catalogs; they require no solver API or GPU. BFCL is pinned to `6ea57973c7a6097fd7c5915698c54c17c5b1b6c8`, matching the original state-risk experiment. Model-input or solver prechecks additionally require the optional dependencies and resources below.

For an installed command, use a separate virtual environment:

```bash
python -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/cs769-state-risk --help
.venv/bin/cs769-state-risk config
```

Run commands that read a workspace from the repository root, or set `CS769_WORKSPACE` to that checkout. This scoped distribution uses the historical `cs769` namespace; use a dedicated environment to keep it separate from other CS769 distributions. The older repository scripts retain their original setup.

## Scientific reproduction inputs

The [state configuration](../../conf/tasks/risk_model_training/config.json) retains scientific settings and replaces local interpreter, model, and credential locations with placeholders. Supply an appropriate CUDA environment with PyTorch, Transformers 4.57, PEFT, and a local Qwen2.5-1.5B snapshot; the training revision is recorded in the configuration. Install the optional model dependencies with `pip install -e '.[training]'`. Actual BFCL solver runs additionally need the dependencies declared by the pinned BFCL package, OpenAI credentials, and an explicit API budget.

Historical preparation expects the complete source identity archives and per-case `entry.json`, `reference.json`, and optional `plan.json` at the configured `dataset.source_roots`. Each identity contains `driver_api.json`, `manifest.json`, and `effective_config.json`. V3's shared-prefix preparation also expects the completed `travel_fifty_validation_recovery` baseline run. Full labels, paid-response archives, frozen run snapshots, and trained adapters are not included in this branch. Obtain these inputs before invoking preparation or paid execution; the included summary cannot replace them.

Inspect the historical entry-point arguments without creating a run:

```bash
python scripts/state_risk.py training --help
python scripts/state_risk.py teacher --help
```

With those archives supplied and resource paths configured, the original v3 preparation accepts:

```bash
python scripts/state_risk.py training prepare \
  --config conf/tasks/risk_model_training/config.json \
  --root experiment/graph_risk/risk_model_training/state/executions/new_travel_v3
```

Parity, model precheck, training, validation, and test follow the historical pipeline and require its original interpreter assumptions or a configured reproduction environment. No new full training, GPU model execution, or paid solver run is part of this publication check. Frozen original runs must be resumed only with their original code and hashes; the publication's bootstrap adaptations give it a distinct source identity.

## EverResearch

Use `rh projects setup-maintenance . --online` to connect a working checkout, then read the guide returned by `python -IS .everresearch/maintain.py status`. Source ownership is described in the [document index](../README.md). Connection files, environments, credentials, caches, and weights remain local.
