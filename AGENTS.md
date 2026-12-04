# Workspace preservation

- `visualization/` is user-maintained project code. Keep it in version control. Do not delete, prune, replace, or regenerate it during cleanup unless the user explicitly requests that action.
- Preserve frozen experimental trajectories and `source_code/` snapshots. Display names can differ from historical method IDs.
- Never commit `api.txt`, credentials, local environments, model weights, or machine-specific caches.

## State-risk study

Read `doc/README.md` for the selected pipeline. Source ownership follows EverResearch: shared runtime in `base/`, input/label preparation in `datasets/`, graph/risk implementations in `models/`, scientific execution in `tasks/`, defaults in `conf/`, and run records in `experiment/`. Preserve the historical `experiments/`, scripts, and visualization.

The scoped public commands are `python scripts/state_risk.py` and `cs769-state-risk`; offline contracts run with `python scripts/run_state_risk_tests.py`. Paid experiments require separate explicit authorization. The committed summary is historical readback, not a resumable run. Model weights and generated labels remain local.

For EverResearch maintenance, connect this checkout using `rh projects setup-maintenance . --online`, run `python -IS .everresearch/maintain.py status`, and read the returned guide before changing the corresponding component. Keep local connection files ignored.
