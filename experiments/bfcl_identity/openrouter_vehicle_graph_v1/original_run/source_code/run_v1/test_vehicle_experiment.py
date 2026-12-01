"""Offline checks for spend guards, routing, failure handling and graph replay."""

import json
import os
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import MagicMock, patch

import openrouter_client as transport
import vehicle_experiment as experiment
from openai.types.chat import ChatCompletion


def response(tool_calls=None, finish='stop'):
    message = {'role': 'assistant', 'content': None if tool_calls else 'Hi!'}
    if tool_calls:
        message['tool_calls'] = tool_calls
    return ChatCompletion.model_validate({
        'id': 'offline-fixture', 'object': 'chat.completion', 'created': 0,
        'model': transport.MODELS['muse'], 'choices': [{'index': 0, 'message': message,
                                                      'finish_reason': finish}],
        'usage': {'prompt_tokens': 10, 'completion_tokens': 4, 'total_tokens': 14, 'cost': 0.00001},
    })


class StatusError(Exception):
    def __init__(self, status):
        self.status_code = status
        super().__init__(f'offline HTTP {status}')


class TransportTests(unittest.TestCase):
    def invoke(self, effects):
        client = MagicMock()
        client.chat.completions.create.side_effect = effects
        factory = MagicMock()
        factory.return_value.__enter__.return_value = client
        with patch.dict(os.environ, {'OPENROUTER_API_KEY': 'offline-test-placeholder'}), \
             patch.object(transport, 'OpenAI', factory), patch.object(transport.time, 'sleep'):
            result = transport.call_model('muse', 'Hi')
        return result, client

    def test_auth_and_missing_model_do_not_retry_or_substitute(self):
        for status in (401, 402, 404):
            result, client = self.invoke([StatusError(status)])
            self.assertEqual(result['api_calls'], 1)
            self.assertEqual(client.chat.completions.create.call_args.kwargs['model'],
                             'meta/muse-glimmer-30b')
            self.assertFalse(result['success'])

    def test_rate_limit_retries_at_most_three_times(self):
        result, client = self.invoke([StatusError(429)] * 4)
        self.assertEqual(result['api_calls'], 4)
        self.assertEqual(client.chat.completions.create.call_count, 4)

    def test_parameter_error_retries_once_without_temperature(self):
        result, client = self.invoke([StatusError(400), response()])
        self.assertTrue(result['success'])
        self.assertIn('temperature', client.chat.completions.create.call_args_list[0].kwargs)
        self.assertNotIn('temperature', client.chat.completions.create.call_args_list[1].kwargs)

    def test_truncation_is_not_a_success(self):
        result, _ = self.invoke([response(finish='length')])
        self.assertFalse(result['success'])
        self.assertEqual(result['error'], 'Output reached max_tokens')
        self.assertIsNotNone(result['usage'])

    def test_missing_environment_stops_before_constructing_client(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(transport, 'OpenAI') as client:
            with self.assertRaisesRegex(RuntimeError, 'OPENROUTER_API_KEY'):
                transport.call_model('muse', 'Hi')
            client.assert_not_called()

    def test_budget_keeps_uncertain_calls_charged(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'budget.json'
            budget = transport.SpendBudget(path, 1)
            request_id = budget.reserve(0.7)
            with self.assertRaises(transport.BudgetExceeded):
                budget.reserve(0.4)
            budget.settle(request_id, None, uncertain=True)
            state = json.loads(path.read_text())
            self.assertAlmostEqual(state['spent_usd'], 0.7)
            self.assertEqual(state['pending'], {})
            with self.assertRaises(transport.BudgetExceeded):
                budget.reserve(0.4)


class GraphTests(unittest.TestCase):
    def test_full_run_requires_a_matching_user_approval_before_any_calls(self):
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(experiment, 'OUTPUT', Path(folder)), \
             patch.object(experiment, 'prepare', return_value={}), \
             patch.object(experiment, 'call_model') as client:
            with self.assertRaisesRegex(RuntimeError, 'awaits user confirmation'):
                experiment.run()
            client.assert_not_called()

    def test_parallel_chat_batch_keeps_every_call_and_original_index(self):
        calls = [{'id': f'c{i}', 'type': 'function',
                  'function': {'name': f'f{i}', 'arguments': '{}'}} for i in range(2)]
        items = [{'role': 'assistant', 'tool_calls': calls},
                 {'role': 'tool', 'tool_call_id': 'c0', 'content': 'one'},
                 {'role': 'tool', 'tool_call_id': 'c1', 'content': 'two'}]
        meta = [{'kind': 'assistant_tool_call'}, {'kind': 'tool_output'}, {'kind': 'tool_output'}]
        history = experiment.chat_history(items, meta)
        self.assertEqual(len(history), 4)
        indexes, outputs = experiment.chat_indexes(items, meta)
        self.assertEqual(indexes, {'c0': 0, 'c1': 0})
        self.assertEqual(outputs, {'c0': 1, 'c1': 2})
        self.assertEqual([h['position_in_batch'] for h in history[:2]], [0, 1])

    def test_gemini_tool_metadata_survives_history_parsing(self):
        call = {'id': 'c0', 'type': 'function', 'function': {'name': 'f', 'arguments': '{}'},
                'extra_content': {'google': {'thought_signature': 'offline-signature'}}}
        parsed = experiment.parse_chat(response(tool_calls=[call]))
        self.assertEqual(parsed['history_items'][0]['tool_calls'][0]['extra_content'], call['extra_content'])

    def test_complete_gpt_fixture_replays_into_three_chat_graphs_offline(self):
        entry_id = 'multi_turn_base_52'
        entry = next(e for e in experiment.trajectory.load_selected_entries([52]) if e['id'] == entry_id)
        case = next(c for c in json.loads((experiment.BASELINE / 'manifest.json').read_text())['cases']
                    if c['scenario_id'] == 52)
        truth = experiment.graphs.load_ground_truth('multi_turn_base')[entry_id]
        saved = {name: getattr(experiment.graphs, name) for name in
                 ('IDENTITY_DIR', 'ARTIFACT_DIR', 'SUMMARY_DIR', 'EXPERIMENT_NAME')}

        def convert(items, metadata):
            converted, converted_meta = [], []
            for item, meta in zip(items, metadata):
                kind = meta.get('kind')
                if item.get('type') == 'function_call':
                    call = {'id': item.get('call_id') or item['id'], 'type': 'function',
                            'function': {'name': item['name'], 'arguments': item['arguments']}}
                    if converted and converted[-1].get('tool_calls'):
                        converted[-1]['tool_calls'].append(call)
                        continue
                    target = {'role': 'assistant', 'content': None, 'tool_calls': [call]}
                elif item.get('type') == 'function_call_output':
                    target = {'role': 'tool', 'tool_call_id': item['call_id'], 'content': item['output']}
                elif kind == 'assistant_reasoning':
                    continue
                else:
                    target = {'role': item.get('role', 'assistant'), 'content': experiment.common.content_text(item)}
                converted.append(target)
                converted_meta.append(deepcopy(meta))
            return converted, converted_meta

        try:
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                experiment.graphs.IDENTITY_DIR = root / 'identity'
                experiment.graphs.ARTIFACT_DIR = root / 'steps_1_3'
                experiment.graphs.SUMMARY_DIR = root / 'results'
                experiment.graphs.EXPERIMENT_NAME = 'offline_chat_adapter_test'
                for rep in range(3):
                    state = experiment.common.load_json_gz(experiment.BASELINE / 'records/identity' / entry_id / f'rep_{rep}.json.gz')
                    state['api_style'] = 'chat_completions'
                    state['tools'] = experiment.common.compile_tools(entry['function'], 'chat_completions')
                    state['messages'], state['message_meta'] = convert(state['messages'], state['message_meta'])
                    for request in state['requests']:
                        request['input_items'], request['input_item_meta'] = convert(request['input_items'], request['input_item_meta'])
                    experiment.common.atomic_write_json_gz(root / 'identity' / entry_id / f'rep_{rep}.json.gz', state)
                result = experiment.graphs.process_use_case(entry, case, truth)
                self.assertEqual(result['status'], 'complete_steps_1_3')
                self.assertTrue(result['step_2_compaction_point']['environment_replay_verified'])
                self.assertEqual(len(result['step_3_unedited_graphs']['graphs']), 3)
                boundary = experiment.common.load_json_gz(root / 'steps_1_3' / entry_id / 'boundary.json.gz')
                for graph_result in result['step_3_unedited_graphs']['graphs'].values():
                    self.assertEqual(graph_result['source_tool_history_sha256'], boundary['tool_history_sha256'])
        finally:
            for name, value in saved.items():
                setattr(experiment.graphs, name, value)


if __name__ == '__main__':
    unittest.main()
