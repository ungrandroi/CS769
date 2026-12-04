"""Contracts for the formal operation-imitation training/evaluation pipeline."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from cs769.models.pilot_edits import as_chat, build_version
from cs769.models.graph_memory.operation_space import (STOP, PROJECT, apply, canonical,
    enumerate_legal, information, render_input, choose_all, check_graph)
from cs769.tasks.risk_model_training.oracle import constraints, choose, rewards, preserves
from cs769.tasks.risk_model_training.metrics import penalty, summarize
from cs769.datasets.graph_risk.operation_training import split_families
from cs769.tasks.risk_model_training.solver_execution import project_request
from cs769.tasks.risk_model_training import CONFIG, validate_config


class OperationTrainingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = validate_config(json.loads(CONFIG.read_text()))
        cls.history = [
            {'role': 'user', 'content': 'Book a flight.'},
            {'role': 'assistant', 'content': 'I will book it.'},
            {'role': 'assistant', 'tool_calls': [{'id': 'observed_booking', 'type': 'function',
              'function': {'name': 'book_flight', 'arguments': '{"travel_from":"LAX"}'}}]},
            {'role': 'tool', 'tool_call_id': 'observed_booking', 'content': json.dumps({
              'booking_id': 'REAL_BOOKING_42', 'booking_status': True,
              'booking_history': {'unrelated': 'padding ' * 400}})}]

    def version(self, kind='state'):
        return build_version(self.history, kind, len, user_layout='single_copy_v1')

    def required(self, version):
        return constraints(version, [{'booking_id': 'REAL_BOOKING_42'}], [],
                           ['Cancel that booking.'], self.config['oracle'])

    def test_recovery_requires_exact_paid_request_and_all_candidate_scores(self):
        import tempfile
        from cs769.datasets.graph_risk import sha
        from cs769.tasks.risk_model_training.recovery import PaidPrefixReplay
        from cs769.tasks.risk_graph_comparison.graph import response_items
        native = deepcopy(self.history) + [{'role': 'user', 'content': 'Cancel the booking.'}]
        request = {'input': response_items(native), 'tools': []}
        def scores(texts):
            return [1. if json.loads(t)['operation']['operation'] == STOP else 0. for t in texts]
        outgoing, audit = project_request(request, self.config, scores, len)
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            record = {'request': outgoing, 'response': {'output': []}, 'raw_response': {}}
            (folder / 'paid_records.jsonl').write_text(json.dumps(record) + '\n')
            (folder / 'graph_operations.jsonl').write_text(json.dumps(audit) + '\n')
            spec = {'folder': str(folder), 'sha256': {name: sha(folder / name) for name in
                    ['paid_records.jsonl', 'graph_operations.jsonl']}}
            replay = PaidPrefixReplay(spec)
            actual, actual_audit, saved = replay.project(0, request, self.config, len)
            self.assertEqual(actual, outgoing)
            self.assertEqual(actual_audit, audit)
            changed = deepcopy(request)
            changed['tools'] = [{'different': True}]
            with self.assertRaisesRegex(ValueError, 'differs'):
                replay.project(0, changed, self.config, len)
            (folder / 'paid_records.jsonl').write_text('{}\n')
            with self.assertRaisesRegex(ValueError, 'changed'):
                PaidPrefixReplay(spec)

    def test_same_operation_grammar_for_three_graph_modes(self):
        for kind in ('state', 'event', 'evidence'):
            version = self.version(kind)
            original = deepcopy(version)
            pairs = enumerate_legal(version, len, self.config['operations'])
            self.assertTrue(any(a['operation'] == STOP for a, _ in pairs))
            self.assertTrue(any(a['operation'] == PROJECT and a['field'] == 'booking_history' for a, _ in pairs))
            self.assertTrue(any(a['operation'].startswith('delete_interaction') for a, _ in pairs))
            self.assertFalse(any(a.get('field') == 'booking_status' for a, _ in pairs))
            for action, after in pairs:
                self.assertEqual(after['graph_kind'], kind)
                self.assertEqual(after['seen_user_requests'], version['seen_user_requests'])
                self.assertTrue(check_graph(after, len))
            self.assertEqual(version, original)

    def test_complete_candidate_scoring_and_argmax(self):
        version = self.version()
        expected = enumerate_legal(version, len, self.config['operations'])
        seen = []
        def score(texts):
            seen.extend(texts)
            return [1. if json.loads(text)['operation']['operation'] == STOP else .9 for text in texts]
        action, _, audit = choose_all(version, [{'role': 'user', 'content': 'Cancel it.'}], len,
                                    self.config['operations'], score)
        self.assertEqual(len(seen), len(expected))
        self.assertEqual(action['operation'], STOP)
        self.assertTrue(audit['all_candidates_scored'])

    def test_missing_prediction_is_not_silently_filtered(self):
        with self.assertRaises(ValueError):
            choose_all(self.version(), [], len, self.config['operations'], lambda texts: [0.])

    def test_exactly_two_input_fields_no_oracle_reward_or_future(self):
        version = self.version()
        action = enumerate_legal(version, len, self.config['operations'])[0][0]
        rendered = json.loads(render_input(information(version, [{'role': 'user', 'content': 'Cancel.'}]), action))
        self.assertEqual(set(rendered), {'information', 'operation'})
        self.assertNotIn('source_graph_sha256', rendered['operation'])
        self.assertNotIn('oracle_operation', json.dumps(rendered))
        self.assertNotIn('reward', rendered)

    def test_teacher_rewards_exact_match_including_missed_deletion(self):
        version = self.version()
        pairs = enumerate_legal(version, len, self.config['operations'])
        chosen, after = choose(version, pairs, self.required(version))
        labels = rewards(pairs, chosen, self.config['reward'])
        self.assertEqual(labels.count(1.), 1)
        self.assertTrue(preserves(after, self.required(version)))
        self.assertEqual(next(label for (a, _), label in zip(pairs, labels) if a['operation'] == STOP), 0.)
        deleting = next(i for i, (a, _) in enumerate(pairs) if a['operation'].startswith('delete_interaction'))
        self.assertEqual(labels[deleting], 0.)

    def test_oracle_complete_path_to_stop_preserves_booking(self):
        version = self.version()
        required = self.required(version)
        selected = []
        for _ in range(20):
            pairs = enumerate_legal(version, len, self.config['operations'])
            action, after = choose(version, pairs, required)
            selected.append(action)
            self.assertTrue(preserves(after, required))
            if action['operation'] == STOP:
                break
            self.assertLess(after['memory_tokens'], version['memory_tokens'])
            version = after
        else:
            self.fail('Teacher did not terminate')
        self.assertNotIn('padding', version['memory_text'])
        self.assertIn('REAL_BOOKING_42', version['memory_text'])
        self.assertEqual(selected[-1]['operation'], STOP)

    def test_reference_derived_field_dependency_protected_without_equal_future_scalar(self):
        version = self.version()
        plan = [{'args': {'x': {'$round': [{'$observed': {'tool': 'book_flight', 'path': ['booking_id']}}, 2]}}}]
        needed = constraints(version, [], plan, [], self.config['oracle'])
        self.assertTrue(any(item.get('field') == 'booking_id' for item in needed))

    def test_learned_rollout_uses_same_executor_and_preserves_current_turn(self):
        request = {'input': deepcopy(self.history) + [{'role': 'user', 'content': 'Cancel the booking.'}], 'tools': []}
        def stop_scorer(texts):
            return [float(json.loads(t)['operation']['operation'] == STOP) for t in texts]
        learned, audit = project_request(request, self.config, stop_scorer, len)
        unedited, _ = project_request(request, self.config, None, len)
        self.assertEqual(learned, unedited)
        self.assertEqual(as_chat(learned['input'])[-1]['content'], 'Cancel the booking.')
        self.assertEqual(audit['edits'][-1]['chosen']['operation'], STOP)
        self.assertTrue(audit['current_turn_exact'])

    def test_stale_operation_rejected(self):
        version = self.version()
        pairs = enumerate_legal(version, len, self.config['operations'])
        action, edited = next((a, g) for a, g in pairs if a['operation'] == PROJECT)
        with self.assertRaises(ValueError):
            apply(edited, action, len)

    def test_perfect_reward_predictions_reproduce_teacher_graph_and_operations(self):
        version = self.version()
        current = [{'role': 'user', 'content': 'Cancel the booking.'}]
        required = self.required(version)
        lookup, expected_operations = {}, []
        for _ in range(20):
            pairs = enumerate_legal(version, len, self.config['operations'])
            chosen, after = choose(version, pairs, required)
            for (action, _), reward in zip(pairs, rewards(pairs, chosen, self.config['reward'])):
                lookup[render_input(information(version, current), action)] = reward
            expected_operations.append(canonical(chosen))
            version = after
            if chosen['operation'] == STOP:
                break
        request = {'input': deepcopy(self.history) + current, 'tools': []}
        _, audit = project_request(request, self.config, lambda texts: [lookup[t] for t in texts], len)
        self.assertEqual(audit['graph']['memory_text'], version['memory_text'])
        self.assertEqual([canonical(item['chosen']) for item in audit['edits']], expected_operations)

    def test_fixed_family_split_exact_and_reproducible(self):
        numbers = list(range(150, 200))
        split = split_families(numbers, {'train': 30, 'validation': 10, 'test': 10}, 42)
        self.assertEqual([len(split[s]) for s in ('train', 'validation', 'test')], [30, 10, 10])
        self.assertEqual(split, split_families(list(reversed(numbers)), {'train': 30, 'validation': 10, 'test': 10}, 42))
        self.assertEqual(len(set().union(*map(set, split.values()))), 50)
        with self.assertRaises(ValueError):
            split_families(numbers + [150], {'train': 31, 'validation': 10, 'test': 10}, 42)

    def test_validation_failure_penalty_and_test_actual_cost(self):
        spec = penalty([10, 20, 30, 40, 50], .9, 2.)
        self.assertEqual(spec['failure_tokens'], 92.)
        rows = [{'number': 1, 'status': 'complete', 'passed': True, 'total_tokens': 20},
                {'number': 2, 'status': 'complete', 'passed': False, 'total_tokens': 5}]
        valid = summarize(rows, 'validation', 92., [1, 2])
        test = summarize(rows, 'test', 92., [1, 2])
        self.assertEqual(valid['selection_mean_tokens'], 56.)
        self.assertEqual(test['actual_total_tokens'], 25)
        self.assertEqual(test['pass_rate'], .5)
        self.assertNotIn('selection_mean_tokens', test)
        rows[1]['status'] = 'stopped'
        with self.assertRaises(ValueError):
            summarize(rows, 'validation', 92., [1, 2])

    def test_success_cost_not_clipped_to_failure_penalty(self):
        row = {'number': 1, 'status': 'complete', 'passed': True, 'total_tokens': 999}
        self.assertEqual(summarize([row], 'validation', 92., [1])['selection_mean_tokens'], 999)

    def test_incomplete_or_partial_split_rejected(self):
        with self.assertRaises(ValueError):
            summarize([{'number': 1, 'status': 'complete', 'passed': True, 'total_tokens': 10}], 'test', 92., [1, 2])


if __name__ == '__main__':
    unittest.main()
