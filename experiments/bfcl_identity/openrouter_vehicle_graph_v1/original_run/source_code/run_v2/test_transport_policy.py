import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import openrouter_client as transport
from test_vehicle_experiment import response


class TransportPolicyTests(unittest.TestCase):
    def test_pacer_spaces_request_starts_and_persists_across_calls(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(transport.time, 'sleep') as sleep:
            path = Path(folder) / 'budget.json'
            with patch.object(transport.time, 'time', return_value=100):
                self.assertEqual(transport.pace_request('claude', path, 3.5), 0)
            with patch.object(transport.time, 'time', return_value=101):
                self.assertEqual(transport.pace_request('claude', path, 3.5), 2.5)
            sleep.assert_called_once_with(2.5)
            state = json.loads((Path(folder) / 'rate_limits/claude.json').read_text())
            self.assertEqual(state['last_started_at'], 103.5)

    def test_claude_cache_hint_preserves_model_messages_and_generation_parameters(self):
        message = [{'role': 'user', 'content': 'Unchanged task.'}]
        client = MagicMock()
        client.chat.completions.create.return_value = response().model_copy(update={'model': transport.MODELS['claude']})
        factory = MagicMock()
        factory.return_value.__enter__.return_value = client
        with tempfile.TemporaryDirectory() as folder, \
             patch.dict(os.environ, {'OPENROUTER_API_KEY': 'offline-test-placeholder'}), \
             patch.object(transport, 'OpenAI', factory):
            result = transport.call_model('claude', message, max_tokens=4096,
                                           _budget_path=Path(folder) / 'budget.json')
        sent = client.chat.completions.create.call_args.kwargs
        self.assertEqual(sent['model'], 'anthropic/claude-sonnet-4.5')
        self.assertEqual(sent['messages'], message)
        self.assertEqual(sent['max_tokens'], 4096)
        self.assertEqual(sent['temperature'], 0)
        self.assertEqual(sent['extra_body'], {'cache_control': {'type': 'ephemeral'}})
        self.assertTrue(result['success'])


if __name__ == '__main__':
    unittest.main()
