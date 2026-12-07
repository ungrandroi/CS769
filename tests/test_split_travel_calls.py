"""Check mechanical splitting without inventing fresh model decisions."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import unittest


PATH = Path(__file__).resolve().parents[1] / 'scripts/workflows/split_travel_calls.py'
SPEC = importlib.util.spec_from_file_location('split_travel_calls', PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def fixture():
    user = {'role': 'user', 'content': 'Do the task'}
    text = {'type': 'message', 'role': 'assistant', 'content': 'Checking both.'}
    a = {'type': 'function_call', 'call_id': 'a', 'name': 'lookup', 'arguments': '{"x":1}'}
    b = {'type': 'function_call', 'call_id': 'b', 'name': 'lookup', 'arguments': '{"x":2}'}
    oa = {'type': 'function_call_output', 'call_id': 'a', 'output': 'Error: not found'}
    ob = {'type': 'function_call_output', 'call_id': 'b', 'output': 'found'}
    answer = {'type': 'message', 'role': 'assistant', 'content': 'Done'}
    def rec(history, output, observations):
        return {'request': {'input': history, 'tools': ['fixed']},
                'response': {'model': 'test', 'output': output, 'usage': {'input_tokens': 100}},
                'observations': observations, 'executed_calls': len(observations), 'turn': 1}
    return {
        'dataset': 'BFCL', 'task_type': 'multi_turn', 'domain': 'travel', 'task_id': 'test',
        'condition': 'base', 'model': 'test', 'model_key': 'test', 'selected_repeat': 1,
        'actual_tool_calls': 2, 'official_passed': False, 'termination_reason': 'finished',
        'metrics': {'history_tokens': 1500},
        'compaction_point': {'request_index': 0, 'remaining_actual_calls': 2, 'history_tokens': 0},
        'records': [rec([user], [text, a, b], [oa, ob]),
                    rec([user, text, a, b, oa, ob], [answer], [])],
    }


class SplitTests(unittest.TestCase):
    def test_synthetic_input_contains_only_prior_call_result(self):
        source = fixture()
        frozen = deepcopy(source)
        result = MODULE.transform(source, 'source.json', 'hash')
        first, second, final = result['records']
        self.assertEqual(source, frozen)
        self.assertEqual(first['request']['input'], source['records'][0]['request']['input'])
        self.assertEqual(second['request']['input'], first['request']['input'] +
                         first['response']['output'] + first['observations'])
        self.assertEqual(final['request']['input'], second['request']['input'] +
                         second['response']['output'] + second['observations'])
        self.assertTrue(second['provenance']['synthetic_boundary'])
        self.assertEqual(first['observations'][0]['output'], 'Error: not found')
        self.assertNotIn('usage', second['response'])
        self.assertIsNone(result['metrics']['history_tokens'])

    def test_remaps_boundary_after_batch_without_moving_it(self):
        source = fixture()
        source['compaction_point'].update(request_index=1, remaining_actual_calls=0)
        result = MODULE.transform(source, 'source.json', 'hash')
        self.assertEqual(result['compaction_point']['request_index'], 2)
        self.assertEqual([i for i, r in enumerate(result['records']) if r.get('compaction_before')], [2])

    def test_missing_observation_fails(self):
        source = fixture()
        source['records'][0]['observations'].pop()
        with self.assertRaises(ValueError):
            MODULE.transform(source, 'source.json', 'hash')

    def test_duplicate_ids_fail(self):
        call = {'type': 'function_call', 'call_id': 'a'}
        obs = {'type': 'function_call_output', 'call_id': 'a', 'output': 'ok'}
        with self.assertRaises(ValueError):
            MODULE.interleave([call, call, obs, obs])


if __name__ == '__main__':
    unittest.main()
