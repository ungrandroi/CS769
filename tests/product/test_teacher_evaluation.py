"""Live oracle alignment and teacher-only privilege boundaries."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from cs769.tasks.risk_model_training import CONFIG
from cs769.tasks.risk_model_training.oracle_evaluation import reference_suffix, TeacherProjector
from cs769.tasks.risk_graph_comparison.graph import response_items
from cs769.models.pilot_edits import as_chat


def call(name, arguments):
    return {'type': 'function_call', 'name': name, 'arguments': json.dumps(arguments)}


class TeacherEvaluationTests(unittest.TestCase):
    def test_parallel_reference_aligns_at_completed_calls_not_request_index(self):
        case = {'entry': {'question': [[{'role': 'user', 'content': 'Book.'}]]}}
        tape = [{'turn': 0, 'response': {'output': [call('cost', {'city': 'A'}), call('book', {'city': 'A'})]}}]
        native = [{'role': 'user', 'content': 'Book.'}, {'role': 'assistant', 'tool_calls': [
            {'function': {'name': 'cost', 'arguments': '{"city":"A"}'}}]}]
        turn, args, audit = reference_suffix(case, tape, native)
        self.assertEqual(args, [{'city': 'A'}])
        self.assertTrue(audit['exact_completed_prefix'])
        self.assertEqual(audit['matched_reference_prefix_calls'], 1)
        native[-1]['tool_calls'][0]['function']['arguments'] = '{"city":"B"}'
        _, args, audit = reference_suffix(case, tape, native)
        self.assertEqual(len(args), 2)
        self.assertFalse(audit['exact_completed_prefix'])

    def test_teacher_preserves_binding_but_does_not_repair_completion_state_gap(self):
        config = json.loads(CONFIG.read_text())
        first = {'role': 'user', 'content': 'Book a flight.'}
        second = {'role': 'user', 'content': 'Get invoice.'}
        history = [first, {'role': 'assistant', 'tool_calls': [{'id': 'booked', 'type': 'function',
            'function': {'name': 'book_flight', 'arguments': '{}'}}]},
            {'role': 'tool', 'tool_call_id': 'booked', 'content': json.dumps({
                'booking_id': 'EXISTING42', 'booking_status': True, 'booking_history': 'padding ' * 500})},
            {'role': 'assistant', 'content': 'Booking is confirmed.'}]
        tape = [{'turn': 0, 'response': {'output': [call('book_flight', {})]}},
                {'turn': 1, 'response': {'output': [call('retrieve_invoice', {'booking_id': 'EXISTING42'})]}}]
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            (folder / 'driver_api.json').write_text(json.dumps(tape))
            case = {'identity_folder': str(folder), 'entry': {'question': [[first], [second]]},
                    'plan': {'turns': [[], [{'tool': 'retrieve_invoice', 'args': {'booking_id': {
                        '$observed': {'tool': 'book_flight', 'path': ['booking_id']}}}}]]}}
            outgoing, audit = TeacherProjector(case)({'input': response_items(history + [second])}, config, None, len)
            self.assertIn('EXISTING42', audit['graph']['memory_text'])
            self.assertNotIn('padding padding', audit['graph']['memory_text'])
            self.assertEqual(as_chat(outgoing['input'])[1:], [second])
            self.assertNotIn('teacher_required', json.dumps(outgoing))
            self.assertEqual(audit['edits'][-1]['chosen']['operation'], 'stop_editing')
            # Preserve the current teacher's known weakness: no future ID usage
            # means it may delete a completed booking. This is evaluation, not repair.
            tape[1]['response']['output'] = [call('post_tweet', {'content': 'hello'})]
            (folder / 'driver_api.json').write_text(json.dumps(tape))
            case['plan']['turns'][1] = []
            _, weak = TeacherProjector(case)({'input': response_items(history + [second])}, config, None, len)
            self.assertNotIn('EXISTING42', weak['graph']['memory_text'])
            self.assertEqual(weak['teacher_required'], [])


if __name__ == '__main__':
    unittest.main()
