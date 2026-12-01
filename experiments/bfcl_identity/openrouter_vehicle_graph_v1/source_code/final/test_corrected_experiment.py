"""Offline checks using every diagnosed trajectory before any suffix is billed."""

import json
import unittest

import corrected_experiment as correction
from diagnose_environment import replay

correction.activate()


class CorrectionCheckpointTests(unittest.TestCase):
    def test_all_28_checkpoints_reuse_only_identical_clean_inputs(self):
        plan = json.loads((correction.CORRECTED / 'correction_manifest.json').read_text())
        self.assertEqual(len(plan['affected']), 28)
        self.assertEqual({item['alias'] for item in plan['affected']}, {'qwen', 'gemini'})
        for index, item in enumerate(plan['affected']):
            with self.subTest(alias=item['alias'], case=item['entry_id'], rep=item['repetition']):
                state = correction.make_checkpoint(item, f'checkpoint_test_{index}')
                old = correction.e.common.load_json_gz(item['path'])
                cut = item['first_divergent_request']
                self.assertEqual(state['requests'][:-1], old['requests'][:cut])
                self.assertEqual(state['requests'][-1]['response'], old['requests'][cut]['response'])
                self.assertNotEqual(state['requests'][-1]['tool_calls'], old['requests'][cut]['tool_calls'])
                self.assertEqual(len(state['requests']), cut + 1)
                self.assertEqual(replay(state, f'checkpoint_full_replay_test_{index}'), [])
                self.assertEqual(correction.e.sha(item['path']), item['sha256'])


if __name__ == '__main__':
    unittest.main()
