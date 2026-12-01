"""Compact read-only progress snapshot for the running experiment."""

import gzip
import json
from collections import Counter
from pathlib import Path

root = Path(__file__).resolve().parent / 'results/vehicle_graph_v1'
models = {}
for alias in ('muse', 'qwen', 'gemini', 'claude'):
    statuses = Counter()
    requests = 0
    for path in (root / 'models' / alias / 'identity').glob('*/rep_*.json.gz'):
        with gzip.open(path, 'rt') as handle:
            state = json.load(handle)
        statuses[state['status']] += 1
        requests += len(state['requests'])
    cases = [json.loads(path.read_text()) for path in (root / 'models' / alias / 'steps_1_3').glob('*/result.json')]
    models[alias] = {
        'finished': sum(statuses[s] for s in ('complete', 'complete_step_limit', 'model_failure')),
        'statuses': dict(statuses), 'requests': requests, 'cases': len(cases),
        'passes_in_scored_cases': sum(case['step_1_identity']['bfcl_official_pass_count'] for case in cases),
    }
budget = json.loads((root / 'budget.json').read_text())
print(json.dumps({'models': models, 'spent_usd': round(budget['spent_usd'], 6),
                  'pending': len(budget['pending']), 'uncertain': len(budget['uncertain_attempts'])}))
