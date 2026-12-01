"""Replay every recorded tool trace in a clean, isolated-defaults simulator."""

import json
import random
from collections import Counter
from copy import deepcopy

import vehicle_experiment as experiment
from simulation_isolation import install_runtime

install_runtime(experiment)


def replay(state, namespace):
    random.seed(state['seed'])
    source = state['source']
    execute = experiment.trajectory.execute_multi_turn_func_call
    kwargs = {'initial_config': deepcopy(source['initial_config']),
              'involved_classes': source['involved_classes'], 'model_name': namespace,
              'test_entry_id': state['trajectory_id'],
              'long_context': state['category'] == 'multi_turn_long_context', 'is_evaL_run': False}
    execute([], **kwargs)
    mismatches = []
    for batch in state['executed_batches']:
        valid = [call for call in batch['calls'] if call.get('python_call')]
        actual, _ = execute([call['python_call'] for call in valid], **kwargs)
        for call, result in zip(valid, actual):
            if result != call['result']:
                mismatches.append({'request_index': batch['request_index'], 'turn_index': batch['turn_index'],
                                   'function': call['name'], 'python_call': call['python_call'],
                                   'recorded_result': call['result'], 'clean_result': result})
    return mismatches


def main():
    report = {'policy': 'fresh_optional_lists_for_post_tweet_and_frozen_initial_config_order', 'models': {}, 'affected': []}
    owners = [('gpt_baseline', experiment.BASELINE / 'records/identity')]
    owners += [(alias, experiment.OUTPUT / 'models' / alias / 'identity') for alias in experiment.MODELS]
    for alias, directory in owners:
        statuses = Counter()
        affected = []
        scores = Counter()
        experiment.graphs.IDENTITY_DIR = directory
        experiment.graphs.EXPERIMENT_NAME = f'clean_diagnosis_{alias}'
        for index, path in enumerate(sorted(directory.glob('*/rep_*.json.gz'))):
            state = experiment.common.load_json_gz(path)
            mismatches = replay(state, f'clean_trace_{alias}_{index}')
            statuses[state['status']] += 1
            if mismatches:
                item = {'alias': alias, 'entry_id': state['trajectory_id'],
                        'repetition': state['repetition_index'], 'path': str(path),
                        'sha256': experiment.sha(path), 'first_divergent_request': mismatches[0]['request_index'],
                        'mismatches': mismatches}
                affected.append(item)
                report['affected'].append(item)
            truth = experiment.graphs.load_ground_truth(state['category'])[state['trajectory_id']]
            score = experiment.graphs.score_identity(state, truth, state['repetition_index'])
            scores[state['category']] += int(score['bfcl_official_pass'])
        report['models'][alias] = {'trajectories': sum(statuses.values()), 'statuses': dict(statuses),
                                  'affected': len(affected), 'clean_replay_provisional_passes': dict(scores)}
        print(json.dumps({'alias': alias, **report['models'][alias]}), flush=True)
    experiment.write_json(experiment.OUTPUT / 'environment_diagnosis.json', report)
    print(json.dumps({'affected_new_trajectories': len([item for item in report['affected'] if item['alias'] != 'gpt_baseline']),
                      'affected_gpt_trajectories': len([item for item in report['affected'] if item['alias'] == 'gpt_baseline']),
                      'report': str(experiment.OUTPUT / 'environment_diagnosis.json')}), flush=True)


if __name__ == '__main__':
    main()
