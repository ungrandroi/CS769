"""State format, dependency protection and source-backed edit contracts."""
from copy import deepcopy
import unittest

from cs769.models.pilot_edits import build_version
from cs769.models.graph_memory.state_oracle import actions, apply, reduce, validate, preserves
from cs769.tasks.graph_mode_oracle import dependencies


class StateOracleTests(unittest.TestCase):
    def setUp(self):
        self.history = [
            {'role': 'user', 'content': 'Book a flight.'},
            {'role': 'assistant', 'content': 'I will book it.'},
            {'role': 'assistant', 'tool_calls': [{'id': 'c1', 'type': 'function',
             'function': {'name': 'book_flight', 'arguments': '{"travel_from":"LAX"}'}}]},
            {'role': 'tool', 'tool_call_id': 'c1', 'content':
             '{"booking_id":"BOOK_UNIQUE_42","booking_status":true,"booking_history":{"padding":"' + 'x ' * 500 + '"}}'}]
        self.version = build_version(self.history, 'state', len, user_layout='single_copy_v1')
        self.required = [{'call_id': 'c1', 'field': 'booking_id', 'value': 'BOOK_UNIQUE_42'}]

    def test_projection_preserves_id_state_chain_users_and_source(self):
        original = deepcopy(self.version)
        edited, steps = reduce(self.version, self.required, len)
        self.assertTrue(steps)
        self.assertTrue(preserves(edited, self.required))
        self.assertEqual(edited['seen_user_requests'], self.version['seen_user_requests'])
        self.assertLess(edited['memory_tokens'], self.version['memory_tokens'])
        self.assertNotIn('padding', edited['memory_text'])
        self.assertTrue(validate(edited, len)['state_chain_valid'])
        self.assertEqual(self.version, original)

    def test_tampered_graph_and_render_rejected(self):
        bad = deepcopy(self.version)
        bad['graph']['tool_call_edges']['e0']['to'] = 'missing'
        with self.assertRaises(ValueError):
            validate(bad, len)
        bad = deepcopy(self.version)
        bad['memory_text'] = 'short facts only'
        with self.assertRaises(ValueError):
            validate(bad, len)

    def test_stale_and_invented_projection_rejected(self):
        action = next(a for a in actions(self.version, len) if a.get('field') == 'booking_history')
        edited = apply(self.version, action, len)
        with self.assertRaises(ValueError):
            apply(edited, action, len)
        action = dict(action, field='invented')
        with self.assertRaises(ValueError):
            apply(self.version, action, len)

    def test_dependency_loss_detected(self):
        edited, _ = reduce(self.version, [], len)
        self.assertFalse(preserves(edited, self.required))

    def test_future_arguments_select_seen_values_without_inserting_future_returns(self):
        tape = [{'response': {'output': [{'type': 'function_call', 'arguments':
                  '{"booking_id":"BOOK_UNIQUE_42"}'}]}}]
        self.assertEqual(dependencies(self.history, tape, 0), self.required)
        tape[0]['response']['output'][0]['arguments'] = '{"booking_id":"FUTURE_ID"}'
        self.assertEqual(dependencies(self.history, tape, 0), [])


if __name__ == '__main__':
    unittest.main()
