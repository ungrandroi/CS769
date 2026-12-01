"""Recheck frozen inputs, official scores, boundary replay and graph artifacts."""

import argparse
import csv
import io
import json
import os
import statistics
from collections import Counter
from pathlib import Path

import vehicle_experiment as experiment


def run_row(alias, model, state, score, repetition):
    return {'alias': alias, 'model': model, 'entry_id': state['trajectory_id'],
            'scenario_id': state['scenario_id'], 'variant': state['category'],
            'repetition': repetition, 'trajectory_status': state['status'],
            'official_pass': score['bfcl_official_pass'],
            'termination_reason': state.get('termination_reason'),
            'checker_error_type': score['bfcl_checker_result'].get('error_type', ''),
            'recorded_requests': len(state['requests']),
            'tool_calls': sum(len(batch['calls']) for batch in state['executed_batches'])}


def audit(allow_incomplete=False):
    root = experiment.OUTPUT
    manifest = json.loads((root / 'manifest.json').read_text())
    errors, missing, rows, run_rows, usage_rows = [], [], [], [], []
    checks = Counter()
    correction_path = root / 'correction_manifest.json'
    correction = json.loads(correction_path.read_text()) if correction_path.exists() else None
    if correction:
        from diagnose_environment import replay as full_replay
        affected = {(item['alias'], item['entry_id'], item['repetition']): item
                    for item in correction['affected']}

    def require(condition, message):
        checks['assertions'] += 1
        if not condition:
            errors.append(message)

    approval = json.loads((root / 'approval.json').read_text())
    require(approval['approved_by_user'] is True, 'Missing user authorization')
    require(approval['manifest_sha256'] == experiment.sha(root / 'manifest.json'), 'Approval manifest hash mismatch')
    require(experiment.sha(experiment.BASELINE / 'manifest.json') == manifest['source_manifest_sha256'], 'GPT manifest changed')
    for name, digest in manifest['source_files_sha256'].items():
        require(experiment.sha(experiment.FROZEN_SOURCE / name) == digest, f'GPT source changed: {name}')
    entries = experiment.trajectory.load_selected_entries(manifest['training_scenario_ids'])
    entry_lookup = {entry['id']: entry for entry in entries}
    truths = {category: experiment.graphs.load_ground_truth(category) for category in experiment.common.CATEGORIES}
    for alias, model_id in manifest['models'].items():
        model_root = experiment.configure_graphs(alias)
        actual_paths = list((model_root / 'identity').glob('*/rep_*.json.gz'))
        require(not any(int(path.parent.name.rsplit('_', 1)[1]) in manifest['heldout_final_scenario_ids']
                        for path in actual_paths), f'Held-out trajectory found for {alias}')
        statuses = Counter()
        passes = Counter()
        scored = Counter()
        graph_count = eligible = no_boundary = 0
        for entry_id, entry in entry_lookup.items():
            states, scores = {}, []
            for repetition in manifest['repetitions']:
                path = model_root / 'identity' / entry_id / f'rep_{repetition}.json.gz'
                if not path.exists():
                    missing.append(str(path))
                    continue
                state = experiment.common.load_json_gz(path)
                statuses[state['status']] += 1
                checks['trajectories'] += 1
                require(state['model'] == model_id, f'Model changed: {path}')
                require(state['api_style'] == 'chat_completions', f'Unexpected API surface: {path}')
                require(state['endpoint'] == experiment.BASE_URL, f'Endpoint changed: {path}')
                require(state['source_entry_sha256'] == manifest['source_entry_sha256'][entry_id], f'Input hash changed: {path}')
                require(state['source']['question'] == entry['question'], f'Task text changed: {path}')
                require(state['tools'] == experiment.common.compile_tools(entry['function'], 'chat_completions'),
                        f'Tool definitions changed: {path}')
                require(state['repetition_index'] == repetition, f'Repetition mismatch: {path}')
                if correction:
                    relative = str(path.relative_to(root))
                    original_path = Path(correction['original_run']) / relative
                    require(experiment.sha(original_path) == correction['original_trajectory_sha256'][relative],
                            f'Original raw trajectory changed: {original_path}')
                    item = affected.get((alias, entry_id, repetition))
                    if item is None:
                        require(experiment.sha(path) == experiment.sha(original_path), f'Unaffected trajectory changed: {path}')
                    else:
                        original = experiment.common.load_json_gz(original_path)
                        cut = item['first_divergent_request']
                        require(state['requests'][:cut] == original['requests'][:cut], f'Reused prefix changed: {path}')
                        require(state['requests'][cut]['response'] == original['requests'][cut]['response'],
                                f'Reused response at first bad tool result changed: {path}')
                        require(state['provenance'].get('reused_genuine_api_response_count') == cut + 1,
                                f'Correction provenance inconsistent: {path}')
                    mismatches = full_replay(state, f'final_audit_trace_{alias}_{entry_id}_{repetition}')
                    require(not mismatches, f'Full clean environment replay differs: {alias} {entry_id} rep {repetition}')
                    checks['full_trajectory_replays'] += 1
                for request in state['requests']:
                    checks['provider_requests'] += 1
                    require(request.get('provider_input_tokens') is not None, f'Missing input usage: {path}')
                    require(request['input_sha256'] == experiment.common.sha256_json(
                        {'items': request['input_items'], 'tools': state['tools']}), f'API input fingerprint differs: {path}')
                    for meta in request['input_item_meta']:
                        if meta.get('kind') == 'user':
                            require(meta['turn_index'] <= request['turn_index'], f'Future user turn exposed: {path}')
                if state['status'] not in {'complete', 'complete_step_limit', 'model_failure'}:
                    missing.append(str(path) + ' (unfinished)')
                    continue
                states[repetition] = state
                score = experiment.graphs.score_identity(state, truths[state['category']][entry_id], repetition)
                require(not score['bfcl_checker_result'].get('error_type', '').startswith('checker_exception'),
                        f'Official checker exception: {path}')
                scores.append(score)
                run_rows.append(run_row(alias, model_id, state, score, repetition))
                category = state['category']
                scored[category] += 1
                passes[category] += int(score['bfcl_official_pass'])
            result_path = model_root / 'steps_1_3' / entry_id / 'result.json'
            if len(states) != 3 or not result_path.exists():
                if len(states) == 3:
                    missing.append(str(result_path))
                continue
            result = json.loads(result_path.read_text())
            require(result['step_1_identity']['bfcl_official_pass_count'] == sum(s['bfcl_official_pass'] for s in scores),
                    f'Saved official score differs from recomputation: {alias} {entry_id}')
            selected = experiment.graphs.choose_reference(scores)
            require(result['step_1_identity']['selected_reference_repetition'] == selected,
                    f'Reference selection differs: {alias} {entry_id}')
            state = states[selected]
            choice = experiment.graphs.choose_compaction_boundary(state)
            boundary = result['step_2_compaction_point']
            require(boundary['method'] == choice['method'] and boundary.get('request_index') == choice.get('request_index'),
                    f'Compaction point differs: {alias} {entry_id}')
            if not choice['eligible']:
                no_boundary += 1
                require(result['step_3_unedited_graphs']['status'] == 'not_applicable',
                        f'Ineligible history unexpectedly graphed: {alias} {entry_id}')
                continue
            eligible += 1
            artifact = Path(boundary['boundary_artifact'])
            require(experiment.sha(artifact) == boundary['boundary_artifact_sha256'], f'Boundary hash changed: {artifact}')
            data = experiment.common.load_json_gz(artifact)
            transitions, replay = experiment.graphs.replay_transitions(
                state, choice['request_index'], data['frozen_input_items'], data['frozen_input_item_meta'])
            require(replay['all_replayed_results_match'], f'Boundary environment replay differs: {alias} {entry_id}')
            checks['boundary_replays'] += 1
            expanded = experiment.chat_history(data['frozen_input_items'], data['frozen_input_item_meta'])
            source_calls = [item for item in expanded if item['item'].get('type') == 'function_call']
            source_outputs = [item for item in expanded if item['item'].get('type') == 'function_call_output']
            require(len(transitions) == len(source_calls) == len(source_outputs),
                    f'Graph source call/result coverage differs: {alias} {entry_id}')
            for transition, call, output in zip(transitions, source_calls, source_outputs):
                require(transition['source_call_message_index'] == call['source_message_index'],
                        f'Graph call points to the wrong original message: {alias} {entry_id}')
                require(transition['source_result_message_index'] == output['source_message_index'],
                        f'Graph result points to the wrong original message: {alias} {entry_id}')
            history_hash = experiment.common.sha256_json(data['tool_history'])
            require(history_hash == data['tool_history_sha256'], f'Tool history changed: {artifact}')
            for graph_key in manifest['graphs']:
                graph_info = result['step_3_unedited_graphs']['graphs'][graph_key]
                graph_path = Path(graph_info['graph_artifact'])
                rendered_path = Path(graph_info['rendered_request_artifact'])
                require(experiment.sha(graph_path) == graph_info['graph_artifact_sha256'], f'Graph changed: {graph_path}')
                require(experiment.sha(rendered_path) == graph_info['rendered_request_artifact_sha256'],
                        f'Rendered request changed: {rendered_path}')
                graph = experiment.common.load_json_gz(graph_path)['graph']
                experiment.graphs.validate_graph(graph_key, graph, len(transitions))
                rendered = experiment.common.load_json_gz(rendered_path)
                require(rendered['source_tool_history_sha256'] == history_hash, f'Graphs have different source histories: {graph_path}')
                require(rendered['request']['model'] == model_id, f'Rendered model mismatch: {rendered_path}')
                require(rendered['request']['tools'] == state['tools'], f'Rendered tool mismatch: {rendered_path}')
                graph_count += 1
                checks['graphs'] += 1
        log = root / 'requests' / f'{alias}.jsonl'
        records = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
        for record in records:
            require(record['model'] == model_id, f'Wrong requested model in {alias} JSONL')
            require(all(k in record for k in ('model', 'input', 'output', 'usage')), f'Incomplete JSONL record for {alias}')
        input_lengths = []
        for index, record in enumerate(records):
            usage = record.get('usage') or {}
            if isinstance(usage.get('prompt_tokens'), int):
                input_lengths.append(usage['prompt_tokens'])
            usage_rows.append({
                'alias': alias, 'model': model_id, 'request_group_index': index,
                'response_id': (record.get('raw_response') or {}).get('id'),
                'api_attempts': record['api_calls'], 'input_tokens': usage.get('prompt_tokens'),
                'output_tokens': usage.get('completion_tokens'),
                'reasoning_tokens': (usage.get('completion_tokens_details') or {}).get('reasoning_tokens'),
                'cached_input_tokens': (usage.get('prompt_tokens_details') or {}).get('cached_tokens'),
                'estimated_cost_usd': record.get('estimated_cost_usd'),
                'api_reported_cost_usd': record.get('api_reported_cost_usd'),
                'success': record['success'], 'finish_reason': record.get('finish_reason'),
                'error': record.get('error')})
        rows.append({'alias': alias, 'model': model_id, 'trajectories_found': len(actual_paths),
                     'trajectory_statuses': dict(statuses), 'scored_repetitions': sum(scored.values()),
                     'base_passes': passes['multi_turn_base'], 'base_scored': scored['multi_turn_base'],
                     'long_context_passes': passes['multi_turn_long_context'],
                     'long_context_scored': scored['multi_turn_long_context'],
                     'official_passes': sum(passes.values()), 'eligible_boundaries': eligible,
                     'no_eligible_boundary': no_boundary, 'graphs': graph_count,
                     'api_calls': sum(r['api_calls'] for r in records),
                     'input_tokens': sum((r.get('usage') or {}).get('prompt_tokens', 0) for r in records),
                     'output_tokens': sum((r.get('usage') or {}).get('completion_tokens', 0) for r in records),
                     'estimated_cost_usd': sum(r.get('estimated_cost_usd') or 0 for r in records),
                     'api_reported_cost_usd': sum(r.get('api_reported_cost_usd') or 0 for r in records),
                     'failed_requests': sum(not r['success'] for r in records),
                     'requests_without_usage': sum(not r.get('usage') for r in records),
                     'input_tokens_per_call': {'min': min(input_lengths), 'median': statistics.median(input_lengths),
                                              'max': max(input_lengths)} if input_lengths else None})
    baseline_passes = Counter()
    baseline_scored = Counter()
    saved_identity_dir = experiment.graphs.IDENTITY_DIR
    saved_name = experiment.graphs.EXPERIMENT_NAME
    experiment.graphs.IDENTITY_DIR = experiment.BASELINE / 'records/identity'
    experiment.graphs.EXPERIMENT_NAME = 'gpt51_baseline_offline_recheck'
    for path in sorted((experiment.BASELINE / 'records/steps_1_3').glob('*/result.json')):
        result = json.loads(path.read_text())
        recomputed = []
        for repetition in range(3):
            identity_path = experiment.BASELINE / 'records/identity' / result['entry_id'] / f'rep_{repetition}.json.gz'
            state = experiment.common.load_json_gz(identity_path)
            if correction:
                mismatches = full_replay(state, f'final_audit_gpt_trace_{result["entry_id"]}_{repetition}')
                require(not mismatches, f'Original GPT tool trace differs under isolated simulator: {identity_path}')
                checks['full_trajectory_replays'] += 1
            require(state['source_entry_sha256'] == manifest['source_entry_sha256'][result['entry_id']],
                    f'New benchmark input differs from original GPT input: {result["entry_id"]}')
            score = experiment.graphs.score_identity(state, truths[state['category']][result['entry_id']], repetition)
            recomputed.append(score['bfcl_official_pass'])
            run_rows.append(run_row('gpt_baseline', 'gpt-5.1', state, score, repetition))
            checks['gpt_baseline_offline_rescores'] += 1
            require(not score['bfcl_checker_result'].get('error_type', '').startswith('checker_exception'),
                    f'GPT baseline official checker exception: {identity_path}')
        require(sum(recomputed) == result['step_1_identity']['bfcl_official_pass_count'],
                f'GPT baseline saved score differs from current official checker: {result["entry_id"]}')
        variant = 'long_context' if 'long_context' in result['entry_id'] else 'base'
        baseline_passes[variant] += result['step_1_identity']['bfcl_official_pass_count']
        baseline_scored[variant] += 3
    experiment.graphs.IDENTITY_DIR = saved_identity_dir
    experiment.graphs.EXPERIMENT_NAME = saved_name
    baseline = {'alias': 'gpt_baseline', 'model': 'gpt-5.1',
                'base_passes': baseline_passes['base'], 'base_scored': baseline_scored['base'],
                'long_context_passes': baseline_passes['long_context'], 'long_context_scored': baseline_scored['long_context'],
                'official_passes': sum(baseline_passes.values()), 'scored_repetitions': sum(baseline_scored.values())}
    secret = os.environ.get('OPENROUTER_API_KEY', '')
    if secret:
        for path in root.rglob('*'):
            if path.is_file():
                content = experiment.common.load_json_gz(path) if path.suffix == '.gz' else path.read_text(errors='replace')
                require(secret not in (json.dumps(content, ensure_ascii=False) if isinstance(content, (dict, list)) else content),
                        f'Credential found in artifact: {path}')
        checks['credential_scan_performed'] = 1
    budget = json.loads((root / 'budget.json').read_text())
    require(budget['spent_usd'] <= 50, 'Accumulated cost exceeds the approved $50 limit')
    if correction:
        receipt = json.loads((root / 'key_usage_final.json').read_text())
        require(abs(budget['spent_usd'] - receipt['usage_usd']) <= 1e-6,
                'Shared budget does not reconcile to provider key usage')
        require(not budget['uncertain_attempts'], 'Unresolved provider charge uncertainty')
    if budget['pending']:
        missing.append('Unsettled request reservation(s)')
    if not missing:
        require(len(run_rows) == 600, f'Per-run comparison has {len(run_rows)} records; expected 600 including GPT')
    complete = not errors and not missing and checks['trajectories'] == 480
    report = {'complete': complete, 'errors': errors, 'missing': missing, 'checks': dict(checks),
              'models': rows, 'gpt_baseline': baseline, 'budget': budget,
              'notes': manifest['comparison_limitations']}
    if correction:
        report['simulator_correction'] = {'manifest': str(correction_path),
                                          'repaired_trajectories': len(correction['affected']),
                                          'original_run_preserved': correction['original_run']}
    experiment.write_json(root / 'audit.json', report)
    columns = ['alias', 'model', 'base_passes', 'base_scored', 'long_context_passes', 'long_context_scored',
               'official_passes', 'scored_repetitions', 'api_calls', 'estimated_cost_usd', 'api_reported_cost_usd', 'graphs']
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=columns, extrasaction='ignore')
    writer.writeheader()
    writer.writerows([baseline, *rows])
    experiment.common.atomic_write_text(root / 'comparison.csv', stream.getvalue())
    if usage_rows:
        usage_stream = io.StringIO()
        usage_writer = csv.DictWriter(usage_stream, fieldnames=list(usage_rows[0]))
        usage_writer.writeheader()
        usage_writer.writerows(usage_rows)
        experiment.common.atomic_write_text(root / 'request_usage.csv', usage_stream.getvalue())
    if run_rows:
        run_stream = io.StringIO()
        run_writer = csv.DictWriter(run_stream, fieldnames=list(run_rows[0]))
        run_writer.writeheader()
        run_writer.writerows(run_rows)
        experiment.common.atomic_write_text(root / 'per_run_results.csv', run_stream.getvalue())
    paired_rows = []
    for entry_id in manifest['entry_ids']:
        row = {'entry_id': entry_id, 'scenario_id': int(entry_id.rsplit('_', 1)[1]),
               'variant': 'Long Context' if 'long_context' in entry_id else 'Base',
               'repetitions_per_model': 3}
        for alias in ['gpt_baseline', *manifest['models']]:
            path = (experiment.BASELINE / 'records/steps_1_3' / entry_id / 'result.json'
                    if alias == 'gpt_baseline' else root / 'models' / alias / 'steps_1_3' / entry_id / 'result.json')
            result = json.loads(path.read_text()) if path.exists() else None
            row[f'{alias}_passes'] = result['step_1_identity']['bfcl_official_pass_count'] if result else None
            row[f'{alias}_status'] = result['status'] if result else 'pending'
        paired_rows.append(row)
    paired_stream = io.StringIO()
    paired_writer = csv.DictWriter(paired_stream, fieldnames=list(paired_rows[0]))
    paired_writer.writeheader()
    paired_writer.writerows(paired_rows)
    experiment.common.atomic_write_text(root / 'per_question_comparison.csv', paired_stream.getvalue())
    print(json.dumps({'complete': complete, 'errors': errors, 'missing_count': len(missing),
                      'checks': dict(checks), 'models': rows, 'gpt_baseline': baseline,
                      'cost_with_tests_usd': budget['spent_usd']}, ensure_ascii=False), flush=True)
    return 0 if complete or (allow_incomplete and not errors) else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--allow-incomplete', action='store_true')
    parser.add_argument('--corrected', action='store_true')
    args = parser.parse_args()
    if args.corrected:
        from corrected_experiment import activate
        activate()
    raise SystemExit(audit(args.allow_incomplete))
