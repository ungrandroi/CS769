"""Credit only documented differences between conservative and reported costs.

The transport settles its spend reservation before logging a result. Therefore
every logged, priced response below was already charged to the local ledger.
Unknown costs and pending reservations are never credited by this utility.
"""

import json
import math
from pathlib import Path

from openrouter_client import SpendBudget


def reconcile(root):
    root = Path(root)
    paths = list((root / 'requests').glob('*.jsonl')) + list((root / 'pilot').glob('*.jsonl'))
    paths += list(root.parent.glob('smoke_*/*.jsonl'))
    registry = root / 'additional_cost_logs.json'
    if registry.exists():
        for directory in json.loads(registry.read_text())['directories']:
            paths += list(Path(directory).glob('*.jsonl'))
    documented_discount = 0.0
    priced_rows = 0
    for path in paths:
        for line in path.read_text().splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                # An active writer may still be appending the last line.
                continue
            estimate = row.get('estimated_cost_usd')
            reported = (row.get('usage') or {}).get('cost')
            if estimate is None or reported is None:
                continue
            if not all(isinstance(v, (int, float)) and math.isfinite(v) and v >= 0
                       for v in (estimate, reported)):
                continue
            documented_discount += max(estimate, reported) - reported
            priced_rows += 1
    with SpendBudget(root / 'budget.json', 50).locked() as budget:
        prior = budget.get('documented_service_discount_usd', 0.0)
        additional = max(0.0, documented_discount - prior)
        if additional > budget['spent_usd'] + 1e-8:
            raise RuntimeError('Documented cost credits exceed recorded spend')
        if additional:
            budget['spent_usd'] = max(0.0, budget['spent_usd'] - additional)
            budget['documented_service_discount_usd'] = documented_discount
        budget['priced_rows_checked'] = priced_rows
        result = {'credited_usd': additional, 'spent_usd': budget['spent_usd'],
                  'priced_rows': priced_rows, 'pending': len(budget['pending'])}
    return result


if __name__ == '__main__':
    print(json.dumps(reconcile(Path(__file__).resolve().parent / 'results/vehicle_graph_v1')))
