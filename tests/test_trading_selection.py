"""Boundary semantics: equality, fallback, and indivisible historical batches."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/workflows'))
from export_trading_data import boundary


class FakeCounter:
    def count(self, items):
        return items


class TradingBoundaryTests(unittest.TestCase):
    def test_exactly_1000_moves_to_last_call(self):
        result = boundary([{'request_index': 0}, {'request_index': 1}],
                          [{'messages': 1000}, {'messages': 1100}], FakeCounter())
        self.assertEqual(result['request_index'], 1)
        self.assertTrue(result['moved_to_last_call_request'])
        self.assertEqual(result['remaining_actual_calls'], 1)

    def test_fallback_cannot_invent_boundary_within_batch(self):
        result = boundary([{'request_index': 0}] * 3, [{'messages': 999}], FakeCounter())
        self.assertEqual(result['history_tokens'], 999)
        self.assertEqual(result['remaining_actual_calls'], 3)
        self.assertEqual(result['before_actual_call_number'], 1)
        self.assertTrue(result['shared_request_batch'])

    def test_long_penultimate_boundary_is_preserved(self):
        result = boundary([{'request_index': 0}, {'request_index': 2}, {'request_index': 3}],
                          [{'messages': 0}, {'messages': 600}, {'messages': 1200}, {'messages': 1300}], FakeCounter())
        self.assertEqual(result['request_index'], 2)
        self.assertEqual(result['completed_actual_calls'], 1)
        self.assertEqual(result['remaining_actual_calls'], 2)
        self.assertFalse(result['moved_to_last_call_request'])

    def test_insufficient_calls_have_no_boundary(self):
        self.assertIsNone(boundary([{'request_index': 0}], [{'messages': 0}], FakeCounter()))


if __name__ == '__main__':
    unittest.main()
