"""Preserve the original run; repair only suffixes exposed to simulator leakage.

Every reused API response must have an identical, verified clean input. At the
first divergent tool batch, execute the actual recorded calls in the corrected
simulator, then obtain all subsequent responses afresh from the same model.
No original model response after changed feedback is reused.
"""

import argparse
import json
import os
import shutil
import time
from copy import deepcopy
from pathlib import Path

import vehicle_experiment as e
from simulation_isolation import install_runtime
from openrouter_client import SpendBudget, call_model, estimate_cost

ORIGINAL = e.OUTPUT
CORRECTED = ORIGINAL.with_name('vehicle_graph_v1_corrected')


def activate():
    install_runtime(e)
    e.OUTPUT = CORRECTED


def original_paths():
    return (list((ORIGINAL / 'requests').glob('*.jsonl'))
            + list((ORIGINAL / 'pilot').glob('*.jsonl'))
            + list(ORIGINAL.parent.glob('smoke_*/*.jsonl')))


def settle_original_uncertain():
    receipt = json.loads((ORIGINAL / 'key_usage_final.json').read_text())
    total = sum((json.loads(line).get('usage') or {}).get('cost', 0)
                for path in original_paths() for line in path.read_text().splitlines() if line)
    if abs(total - receipt['usage_usd']) > 1e-6:
        raise RuntimeError('Provider key usage does not reconcile to recorded response charges')
    with SpendBudget(ORIGINAL / 'budget.json', 50).locked() as budget:
        if budget['uncertain_attempts']:
            if budget['pending']:
                raise RuntimeError('Cannot reconcile while requests are pending')
            budget.setdefault('resolved_uncertain_attempts', []).append({
                'attempt_ids': budget['uncertain_attempts'],
                'removed_reserve_usd': budget['spent_usd'] - total,
                'additional_provider_charge_usd': 0,
                'evidence': str(ORIGINAL / 'key_usage_final.json'),
                'evidence_sha256': e.sha(ORIGINAL / 'key_usage_final.json'),
                'all_logged_charges_usd': total,
                'key_usage_usd': receipt['usage_usd'],
                'tolerance_usd': 1e-6})
            budget['uncertain_attempts'] = []
            budget['spent_usd'] = total


def prepare():
    diagnosis = json.loads((ORIGINAL / 'environment_diagnosis.json').read_text())
    if diagnosis['models']['gpt_baseline']['affected']:
        raise RuntimeError('Existing GPT baseline would require re-generation; GPT calls prohibited')
    if any(m['function'] != 'post_tweet' for item in diagnosis['affected'] for m in item['mismatches']):
        raise RuntimeError('Unexpected mismatch requires investigation')
    plan_path = CORRECTED / 'correction_manifest.json'
    if plan_path.exists():
        return json.loads(plan_path.read_text())
    settle_original_uncertain()
    CORRECTED.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name in ('manifest.json', 'approval.json'):
        shutil.copy2(ORIGINAL / name, CORRECTED / name)
    source_hashes = {}
    for alias in e.MODELS:
        for path in sorted((ORIGINAL / 'models' / alias / 'identity').glob('*/rep_*.json.gz')):
            relative = path.relative_to(ORIGINAL)
            target = CORRECTED / relative
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            shutil.copy2(path, target)
            source_hashes[str(relative)] = e.sha(path)
    projected = {alias: 0.0 for alias in e.MODELS}
    for item in diagnosis['affected']:
        state = e.common.load_json_gz(item['path'])
        for request in state['requests'][item['first_divergent_request'] + 1:]:
            projected[item['alias']] += estimate_cost(item['alias'], request['provider_input_tokens'],
                                                       request['provider_output_tokens'])
    plan = {'schema_version': 1, 'original_run': str(ORIGINAL), 'corrected_run': str(CORRECTED),
            'original_manifest_sha256': e.sha(ORIGINAL / 'manifest.json'),
            'diagnosis_sha256': e.sha(ORIGINAL / 'environment_diagnosis.json'),
            'policy': 'repair_all_and_only_traces_with_wrong_tool_feedback_independent_of_task_score',
            'simulator_fixes': ['fresh optional tags/mentions lists per TwitterAPI.post_tweet call',
                                'restore original frozen initial_config dictionary insertion order'],
            'source_and_vendor_files_modified': False, 'original_trajectory_sha256': source_hashes,
            'affected': diagnosis['affected'], 'affected_trajectory_count': len(diagnosis['affected']),
            'historical_suffix_usage_cost_projection_usd': projected,
            'projected_additional_cost_usd': sum(projected.values()),
            'shared_budget_path': str(ORIGINAL / 'budget.json'), 'approved_total_limit_usd': 50,
            'gpt_baseline_affected': 0, 'gpt_api_calls_authorized': False}
    e.write_json(plan_path, plan)
    # Reconciliation credits every priced result exactly once, including new suffixes.
    e.write_json(ORIGINAL / 'additional_cost_logs.json', {
        'directories': [str(CORRECTED / 'requests_delta')]})
    print(json.dumps({'correction_plan': str(plan_path), 'affected': len(diagnosis['affected']),
                      'projected_additional_cost_usd': sum(projected.values())}), flush=True)
    return plan


def make_checkpoint(item, namespace):
    old = e.common.load_json_gz(item['path'])
    cut = item['first_divergent_request']
    if e.sha(item['path']) != item['sha256']:
        raise RuntimeError('Original trajectory changed')
    state = deepcopy(old)
    state['simulator_namespace'] = namespace
    state['executed_batches'] = []
    e.trajectory.initialize_and_replay(state)
    batches = []
    clean_cut = None
    for batch in old['executed_batches']:
        if batch['request_index'] > cut:
            break
        calls = [{key: call[key] for key in ('id', 'name', 'arguments')} for call in batch['calls']]
        actual = e.trajectory.execute_calls(state, calls)
        same = actual == batch['calls']
        if batch['request_index'] < cut and not same:
            raise RuntimeError('An earlier tool feedback differs; checkpoint is not safe')
        if batch['request_index'] == cut:
            if same:
                raise RuntimeError('Diagnosed tool result did not diverge')
            clean_cut = actual
        batches.append({**deepcopy(batch), 'calls': actual})
    if clean_cut is None:
        raise RuntimeError('Missing divergent batch')
    request = old['requests'][cut]
    # All earlier requests and the response that caused the first bad tool result
    # are genuine draws with identical clean inputs. Verify that claim explicitly.
    for previous in old['requests'][:cut + 1]:
        expected = e.common.sha256_json({'items': previous['input_items'], 'tools': old['tools']})
        if expected != previous['input_sha256']:
            raise RuntimeError('Original API input fingerprint differs')
    state['messages'] = deepcopy(request['input_items'])
    state['message_meta'] = deepcopy(request['input_item_meta'])
    raw = request['response']
    message = {'role': 'assistant', 'content': raw.get('content')}
    for key in ('tool_calls', 'reasoning_details'):
        if key in raw:
            message[key] = deepcopy(raw[key])
    e.trajectory.append_model_items(state, {'history_items': [message],
                                         'history_kinds': ['assistant_tool_call']}, request['turn_index'])
    e.trajectory.append_tool_results(state, clean_cut, request['turn_index'])
    state['requests'] = deepcopy(old['requests'][:cut + 1])
    state['requests'][-1]['tool_calls'] = deepcopy(clean_cut)
    state['executed_batches'] = batches
    state['status'] = 'partial'
    state['termination_reason'] = None
    state['errors'] = [error for error in old['errors'] if error.get('request_index', cut + 1) <= cut]
    state['next_turn_index'] = request['turn_index']
    state['active_turn_index'] = request['turn_index']
    state['active_step_index'] = request['step_index'] + 1
    if state['active_step_index'] >= e.trajectory.MAX_TOOL_STEPS_PER_TRAJECTORY:
        state['status'] = 'complete_step_limit'
        state['termination_reason'] = f"Reached {e.trajectory.MAX_TOOL_STEPS_PER_TRAJECTORY} tool-call batches"
    state['simulator_namespace'] = namespace + '_resume'
    state['provenance'] = {
        'kind': 'same_model_suffix_after_simulator_isolation_fix',
        'original_trajectory': item['path'], 'original_trajectory_sha256': item['sha256'],
        'first_changed_tool_result_request': cut, 'reused_genuine_api_response_count': cut + 1,
        'all_original_responses_after_changed_feedback_discarded': True,
        'original_status': old['status'],
        'original_provenance': old.get('provenance'),
        'correction_manifest': str(CORRECTED / 'correction_manifest.json')}
    # The next saved old request had precisely this prefix, with its bad tool
    # outputs. All prior clean inputs must match that recorded chain.
    changed = {call['id']: call['result'] for call in clean_cut}
    if cut + 1 < len(old['requests']):
        next_input = deepcopy(old['requests'][cut + 1]['input_items'])
        for message in next_input:
            if message.get('role') == 'tool' and message.get('tool_call_id') in changed:
                message['content'] = changed[message['tool_call_id']]
        if next_input != state['messages']:
            raise RuntimeError('Corrected continuation differs beyond the diagnosed tool feedback')
    return state


def query(client, config, items, tools, max_retries):
    started = time.perf_counter()
    result = call_model(config['alias'], items, tools=tools, max_tokens=4096, temperature=0,
                        _budget_path=ORIGINAL / 'budget.json', _budget_usd=50)
    result['experiment_phase'] = 'simulator_correction_suffix'
    e.append_jsonl(CORRECTED / 'requests_delta' / f"{config['alias']}.jsonl", result)
    if not result['success']:
        raise e.RequestFailure(result)
    return e.ChatCompletion.model_validate(result['raw_response']), time.perf_counter() - started, result['api_calls']


def combine_logs():
    for alias in e.MODELS:
        content = (ORIGINAL / 'requests' / f'{alias}.jsonl').read_text()
        extra = CORRECTED / 'requests_delta' / f'{alias}.jsonl'
        if extra.exists():
            content += extra.read_text()
        e.common.atomic_write_text(CORRECTED / 'requests' / f'{alias}.jsonl', content)
    shutil.copy2(ORIGINAL / 'budget.json', CORRECTED / 'budget.json')


def run():
    plan = prepare()
    activate()
    e.trajectory.query_with_retry = query
    manifest = json.loads((CORRECTED / 'manifest.json').read_text())
    entries = {entry['id']: entry for entry in e.trajectory.load_selected_entries(manifest['training_scenario_ids'])}
    for index, item in enumerate(plan['affected']):
        alias, entry_id, rep = item['alias'], item['entry_id'], item['repetition']
        path = CORRECTED / 'models' / alias / 'identity' / entry_id / f'rep_{rep}.json.gz'
        current = e.common.load_json_gz(path)
        config = {'alias': alias, 'model': e.MODELS[alias], 'base_url': e.BASE_URL,
                  'api_style': 'chat_completions', 'api_key': os.environ['OPENROUTER_API_KEY'],
                  'max_tokens': 4096, 'budget_usd': 50}
        if current.get('provenance', {}).get('kind') != 'same_model_suffix_after_simulator_isolation_fix':
            current = make_checkpoint(item, f'isolated_repair_{alias}_{index}')
            e.trajectory.save_state(path, current, config['api_key'])
        if current['status'] not in {'complete', 'complete_step_limit', 'model_failure'}:
            try:
                e.trajectory.run_trajectory(entries[entry_id], path, None, config, e.common.SOURCE_COMMIT,
                                            e.common.LocalTokenCounter(e.MODELS[alias]), 4)
            except e.RequestFailure as error:
                if error.status_code != 200:
                    raise
                current = e.common.load_json_gz(path)
                current.update(status='model_failure', termination_reason=str(error))
                e.trajectory.save_state(path, current, config['api_key'])
        from reconcile_costs import reconcile
        reconcile(ORIGINAL)
        print(json.dumps({'corrected_trajectory': index + 1, 'total': len(plan['affected']),
                          'alias': alias, 'entry_id': entry_id, 'rep': rep}), flush=True)
    combine_logs()
    cases = {case['scenario_id']: case for case in json.loads((e.BASELINE / 'manifest.json').read_text())['cases']}
    for alias in e.MODELS:
        e.configure_graphs(alias)
        for entry_id, entry in entries.items():
            truth = e.graphs.load_ground_truth(entry_id.rsplit('_', 1)[0])[entry_id]
            e.graphs.process_use_case(entry, cases[int(entry_id.rsplit('_', 1)[1])], truth)
        e.graphs.build_pair_results({'cases': list(cases.values()), 'training_scenario_ids': manifest['training_scenario_ids']})
        e.graphs.write_progress_summary({'cases': list(cases.values()), 'training_scenario_ids': manifest['training_scenario_ids']})
        print(json.dumps({'rebuilt_graphs_for': alias}), flush=True)
    e.report()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['prepare', 'run'])
    args = parser.parse_args()
    globals()[args.command]()
