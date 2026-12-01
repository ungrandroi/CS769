import json
import tempfile
import unittest
from pathlib import Path

from openrouter_client import SpendBudget
from reconcile_costs import reconcile


class ReconciliationTests(unittest.TestCase):
    def test_reported_discount_is_credited_once_and_pending_cost_is_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / 'experiment'
            (root / 'requests').mkdir(parents=True)
            budget = SpendBudget(root / 'budget.json', 50)
            first = budget.reserve(0.5)
            budget.settle(first, 0.5)
            pending = budget.reserve(0.2)
            log = root / 'requests/muse.jsonl'
            log.write_text(json.dumps({'estimated_cost_usd': 0.5, 'usage': {'cost': 0.2}}) + '\n')
            self.assertAlmostEqual(reconcile(root)['spent_usd'], 0.2)
            self.assertAlmostEqual(reconcile(root)['credited_usd'], 0.0)
            state = json.loads((root / 'budget.json').read_text())
            self.assertEqual(state['pending'], {pending: 0.2})

    def test_missing_usage_is_never_credited(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / 'experiment'
            (root / 'requests').mkdir(parents=True)
            budget = SpendBudget(root / 'budget.json', 50)
            request = budget.reserve(0.5)
            budget.settle(request, None, uncertain=True)
            (root / 'requests/muse.jsonl').write_text(json.dumps({'estimated_cost_usd': 0.5, 'usage': None}) + '\n')
            self.assertEqual(reconcile(root)['credited_usd'], 0.0)
            self.assertEqual(reconcile(root)['spent_usd'], 0.5)


if __name__ == '__main__':
    unittest.main()
