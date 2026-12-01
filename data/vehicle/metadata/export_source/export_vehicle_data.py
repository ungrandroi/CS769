"""Export existing vehicle data in data/travel's selected-trajectory-v1 layout.

This program only reads existing trajectories, records and tokenizer files.
It cannot call a model. Native source bytes are preserved with source hashes.
"""

import argparse
import csv
import gzip
import hashlib
import importlib.metadata
import json
import shutil
import subprocess
from collections import Counter as Counts, defaultdict
from copy import deepcopy
from pathlib import Path

from vehicle_history_counter import Counter, normalize

MODELS = {'gpt51': 'gpt-5.1', 'muse': 'meta/muse-glimmer-30b',
          'qwen': 'qwen/qwen3.8-27b', 'gemini': 'google/gemini-3-flash-preview',
          'claude': 'anthropic/claude-sonnet-4.5'}


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':'), default=str).encode()).hexdigest()


def load(path):
    opener = gzip.open if str(path).endswith('.gz') else open
    with opener(path, 'rt') as handle:
        return json.load(handle)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def csv_file(path, rows, columns=None):
    columns = columns or list(rows[0])
    with path.open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction='ignore', lineterminator='\n')
        writer.writeheader()
        for row in rows:
            writer.writerow({key: json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value
                             for key, value in row.items() if key in columns})


def copy(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)
    if sha(source) != sha(destination):
        raise RuntimeError('Copied source hash mismatch: ' + str(destination))


def actual_calls(state):
    allowed = {tool.get('name', tool.get('function', {}).get('name')) for tool in state['tools']}
    calls = []
    for batch in state['executed_batches']:
        for position, call in enumerate(batch['calls']):
            if call.get('python_call') and call['name'] in allowed:
                calls.append({'actual_call_number': len(calls) + 1,
                              'request_index': batch['request_index'], 'turn': batch['turn_index'] + 1,
                              'position_in_batch': position, 'call': deepcopy(call),
                              'observation': call['result'],
                              'observation_pointer': f"/executed_batches/{state['executed_batches'].index(batch)}/calls/{position}/result"})
    return calls


def boundary(state, calls, counter):
    if len(calls) < 2:
        return None
    default, last = calls[-2], calls[-1]
    request_index = default['request_index']
    prefix = counter.count(state['requests'][request_index]['input_items'])
    moved = prefix <= 1000
    if moved:
        request_index = last['request_index']
        prefix = counter.count(state['requests'][request_index]['input_items'])
    preceding = sum(call['request_index'] < request_index for call in calls)
    at_request = [call for call in calls if call['request_index'] == request_index]
    return {'request_index': request_index, 'request_number': request_index + 1,
            'position': 'before_model_request', 'nominal_before_actual_call_number': len(calls) if moved else len(calls) - 1,
            'before_actual_call_number': preceding + 1, 'completed_actual_calls': preceding,
            'remaining_actual_calls': len(calls) - preceding, 'prefix_tool_history_tokens': prefix,
            'history_tokens': prefix, 'moved_to_last_call_request': moved,
            'fallback_request_changed': moved and last['request_index'] != default['request_index'],
            'shared_request_batch': len(at_request) > 1,
            'rule': 'last_call' if moved else 'penultimate_call',
            'native_input_sha256': state['requests'][request_index]['input_sha256'],
            'note': 'Actual saved request; complete parallel batch retained. No future records belong in compressor input.'}


def normalized_items(items):
    result = []
    for item in items:
        if item.get('type') == 'reasoning':
            continue
        if item.get('type'):
            result.append(deepcopy(item))
            continue
        role = item.get('role')
        if role == 'tool':
            result.append({'type': 'function_call_output', 'call_id': item['tool_call_id'], 'output': item['content']})
        elif role == 'assistant':
            if item.get('content'):
                result.append({'type': 'message', 'role': 'assistant', 'content': deepcopy(item['content'])})
            for call in item.get('tool_calls', []):
                result.append({'type': 'function_call', 'call_id': call['id'],
                               'name': call['function']['name'], 'arguments': call['function']['arguments']})
        else:
            result.append(deepcopy(item))
    return result


def response_items(state, response):
    return deepcopy(response) if state['api_style'] == 'responses' else normalized_items([response])


def api_records(state, response_lookup):
    records = []
    for request in state['requests']:
        native = {'model': state['model'], 'tools': deepcopy(state['tools'])}
        native['input' if state['api_style'] == 'responses' else 'messages'] = deepcopy(request['input_items'])
        raw = response_lookup.get(request.get('provider_response_id'))
        if state['api_style'] == 'responses':
            native.update(store=False, include=['reasoning.encrypted_content'], reasoning={'summary': 'auto'})
        else:
            if raw is None:
                raise RuntimeError('Missing real Chat API response: ' + str(request.get('provider_response_id')))
            if raw['input_sha256'] != request['input_sha256']:
                raise RuntimeError('Saved native request differs from actual API log')
            native.update(deepcopy(raw['parameters']))
            temperature = raw['last_attempt'].get('temperature')
            if temperature is None:
                native.pop('temperature', None)
            else:
                native['temperature'] = temperature
            if raw.get('cache_control'):
                native['cache_control'] = raw['cache_control']
        tools = []
        for tool in state['tools']:
            tools.append({'type': 'function', **deepcopy(tool['function'])} if 'function' in tool else deepcopy(tool))
        common = {'model': state['model'], 'input': normalized_items(request['input_items']), 'tools': tools}
        if normalize(common['input']) != normalize(request['input_items']):
            raise RuntimeError('Normalized visible input differs from native visible input')
        observations = [{'type': 'function_call_output', 'call_id': call['id'], 'output': call['result']}
                        for call in request['tool_calls']]
        output = response_items(state, request['response'])
        record = {'request': common, 'native_request': native,
                  'response': {'id': request.get('provider_response_id'), 'model': request.get('provider_model'),
                               'output': output, 'usage': deepcopy(request.get('provider_usage'))},
                  'raw_response': deepcopy(raw['response']) if raw else deepcopy(request['response']),
                  'response_capture_scope': 'full provider envelope' if raw else 'saved native output items and usage; full provider envelope not retained',
                  'turn': request['turn_index'] + 1, 'source': 'historical_identity',
                  'request_index': request['request_index'], 'request_number': request['request_index'] + 1,
                  'native_input_sha256': request['input_sha256'],
                  'observations': observations,
                  'executed_calls': sum(call['request_index'] == request['request_index'] for call in actual_calls(state))}
        records.append(record)
    return records


def log_lookup(source):
    lookup = {}
    for model in MODELS:
        if model == 'gpt51':
            continue
        for line in (source / 'requests' / f'{model}.jsonl').open():
            record = json.loads(line)
            response = record.get('raw_response')
            if not response or not response.get('id'):
                continue
            lookup[response['id']] = {
                'response': response, 'parameters': record.get('generation_parameters', {}),
                'last_attempt': record['attempts'][-1],
                'cache_control': record.get('transport_options', {}).get('cache_control'),
                'input_sha256': canonical_hash({'items': record['input'], 'tools': record.get('tools', [])})}
    return lookup


def calibrate(counter, travel):
    checks = []
    for path in sorted((travel / 'BFCL/multi_turn').glob('*/*.json')):
        data = load(path)
        last = data['records'][-1]
        whole = counter.count(last['request']['input'] + last['response']['output'] + last['observations'])
        cp = data['compaction_point']
        prefix = counter.count(data['records'][cp['request_index']]['request']['input'])
        if whole != data['tool_history_tokens'] or prefix != cp['prefix_tool_history_tokens']:
            raise RuntimeError(f'Travel counter calibration differs: {path.name}; full {whole}/{data["tool_history_tokens"]}, prefix {prefix}/{cp["prefix_tool_history_tokens"]}')
        checks.append({'file': str(path.relative_to(travel)), 'history_tokens': whole, 'prefix_tokens': prefix})
    if len(checks) != 32:
        raise RuntimeError('Expected all 32 travel calibration records')
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-root', type=Path, default=Path('/home/sliang85/openrouter_comparison/results/vehicle_graph_v1_corrected'))
    parser.add_argument('--baseline-root', type=Path, default=Path('/home/sliang85/workzone/cs769_sliang85_gpt51_vehicle/experiments/bfcl_identity/gpt51_vehicle_graph_v1'))
    parser.add_argument('--prepared-data-root', type=Path, default=Path('/home/sliang85/workzone/cs769_sliang85_gpt51_vehicle/experiments/bfcl_identity/openrouter_vehicle_graph_v1'))
    parser.add_argument('--tokenizer-dir', type=Path, default=Path('/home/sliang85/.bfcl-private/vehicle-data-export/tokenizer'))
    parser.add_argument('--output', type=Path, default=Path(__file__).resolve().parents[2] / 'data/vehicle')
    args = parser.parse_args()
    source, baseline, output = args.source_root, args.baseline_root, args.output
    repository = Path(__file__).resolve().parents[2]
    travel = repository / 'data/travel'
    if output.exists() and any(output.iterdir()):
        raise RuntimeError('Preserve an existing export; use an empty output directory')
    output.mkdir(parents=True, exist_ok=True)
    (output / 'metadata').mkdir(exist_ok=True)
    counter = Counter(args.tokenizer_dir)
    calibration = calibrate(counter, travel)
    write(output / 'metadata/travel_counter_calibration.json', {'passed': True, 'checks': calibration})
    tokenizer_spec = load(travel / 'tokenizer.json')
    for name, info in tokenizer_spec['files'].items():
        if sha(args.tokenizer_dir / name) != info['sha256']:
            raise RuntimeError('Wrong pinned tokenizer file: ' + name)
    tokenizer_spec['runtime_versions'] = {name: importlib.metadata.version(name) for name in ['tokenizers', 'jinja2']}
    write(output / 'tokenizer.json', tokenizer_spec)
    scoring = {(r['alias'], r['entry_id'], int(r['repetition'])): r
               for r in csv.DictReader((source / 'per_run_results.csv').open())}
    collected = load(source / 'manifest.json')
    candidates, paths, selected, inventory = [], {}, [], []
    for model, model_id in MODELS.items():
        root = baseline / 'records/identity' if model == 'gpt51' else source / 'models' / model / 'identity'
        for path in sorted(root.glob('*/rep_*.json.gz')):
            state = load(path)
            rep = state['repetition_index']
            if state['model'] != model_id or state['source_entry_sha256'] != collected['source_entry_sha256'][state['trajectory_id']]:
                raise RuntimeError('Wrong model or frozen input in ' + str(path))
            calls = actual_calls(state)
            whole = counter.count(state['messages'])
            cp = boundary(state, calls, counter)
            budget = state['status'] == 'complete_step_limit' or ('max_tokens' in (state.get('termination_reason') or ''))
            eligible_status = state['status'] == 'complete' or budget
            row = {'task_id': state['trajectory_id'],
                   'condition': 'long_context' if 'long_context' in state['category'] else 'base',
                   'repeat': rep + 1, 'original_repetition_index': rep,
                   'model': model_id, 'model_key': model, 'status': state['status'],
                   'termination_reason': 'output_budget' if 'max_tokens' in (state.get('termination_reason') or '') else
                                         'tool_step_budget' if budget else 'model_finished' if state['status'] == 'complete' else 'model_failure',
                   'original_termination_reason': state.get('termination_reason'),
                   'official_passed': scoring[('gpt_baseline' if model == 'gpt51' else model, state['trajectory_id'], rep)]['official_pass'] == 'True',
                   'actual_tool_calls': len(calls),
                   'proposed_tool_calls': sum(len(batch['calls']) for batch in state['executed_batches']),
                   'multi_call_responses': sum(len(batch['calls']) > 1 for batch in state['executed_batches']),
                   'tool_history_tokens': whole, 'eligible': eligible_status and whole > 1200 and len(calls) >= 5,
                   'source': str(path), 'source_sha256': {'identity.json.gz': sha(path)}, 'compaction_point': cp,
                   'source_bundle_path': f"source_records/{model}/{state['trajectory_id']}/repeat_{rep+1}"}
            candidates.append(row)
            paths[(model, state['trajectory_id'], rep + 1)] = path
        by_case = defaultdict(list)
        for row in candidates:
            if row['model_key'] == model and row['eligible']:
                by_case[row['task_id']].append(row)
        winners = [sorted(rows, key=lambda r: (-r['tool_history_tokens'], -r['actual_tool_calls'], r['repeat']))[0]
                   for rows in by_case.values()]
        winners.sort(key=lambda r: (-r['tool_history_tokens'], -r['actual_tool_calls'], r['task_id']))
        selected.extend(deepcopy(winners))
        print(json.dumps({'model': model, 'candidate_runs': sum(r['model_key'] == model for r in candidates),
                          'selected_cases': len(winners), 'selected_conditions': dict(Counts(r['condition'] for r in winners))}), flush=True)
    if len(candidates) != 600:
        raise RuntimeError('Expected exactly 600 existing candidate runs')
    lookup = log_lookup(source)
    selected_keys = {(r['model_key'], r['task_id'], r['repeat']) for r in selected}
    selected_scores = {}
    for row in candidates:
        key = row['model_key'], row['task_id'], row['repeat']
        path, bundle = paths[key], output / row['source_bundle_path']
        bundle.mkdir(parents=True, exist_ok=True)
        copy(path, bundle / 'identity.json.gz')
        state = load(path)
        scores_root = baseline / 'records/steps_1_3' if row['model_key'] == 'gpt51' else source / 'models' / row['model_key'] / 'steps_1_3'
        raw_score = load(scores_root / row['task_id'] / 'identity_scores.json.gz')['scores'][row['original_repetition_index']]
        if raw_score['bfcl_official_pass'] != row['official_passed']:
            raise RuntimeError('Official score differs from frozen score table')
        write(bundle / 'score.json', raw_score)
        write(bundle / 'manifest.json', {'kind': 'vehicle_identity_source_bundle', 'original_path': str(path),
                                        'identity_sha256': row['source_sha256']['identity.json.gz'],
                                        'model': row['model'], 'original_repetition_index': row['original_repetition_index'],
                                        'export_repeat': row['repeat'], 'transformations': {
                                            'identity.json.gz': 'unchanged original bytes',
                                            'score.json': 'unchanged score object extracted from frozen score artifact'}})
        if key in selected_keys:
            records = api_records(state, lookup)
            write(bundle / 'api.json', {'schema_version': 'vehicle-derived-api-view-v1', 'records': records,
                                        'note': 'Derived view. Native inputs are retained; original identity bytes are authoritative.'})
            (bundle / 'full.json').write_bytes(gzip.decompress(path.read_bytes()))
            selected_scores[key] = records
        row['source_sha256'] = {p.name: sha(p) for p in sorted(bundle.iterdir()) if p.is_file()}
        inventory.append({'model_key': row['model_key'], 'task_id': row['task_id'], 'repeat': row['repeat'],
                          'identity_path': str((bundle / 'identity.json.gz').relative_to(output)),
                          'sha256': row['source_sha256']['identity.json.gz'], 'original_path': str(path)})
    by_key = {(r['model_key'], r['task_id'], r['repeat']): r for r in candidates}
    index, exceptions = [], []
    for original in selected:
        key = original['model_key'], original['task_id'], original['repeat']
        row = deepcopy(by_key[key])
        state = load(paths[key])
        records = deepcopy(selected_scores[key])
        cp = row['compaction_point']
        records[cp['request_index']]['compaction_before'] = True
        all_repeats = [deepcopy(r) for r in candidates if r['model_key'] == row['model_key'] and r['task_id'] == row['task_id']]
        filename = f"BFCL_{state['scenario_id']}_{row['condition']}_{row['model_key']}.json"
        relative = Path('BFCL/multi_turn') / row['model_key'] / filename
        data = {**row, 'model': row['model_key'], 'schema_version': 'selected-trajectory-v1',
                'dataset': 'BFCL', 'task_type': 'multi_turn', 'domain': 'vehicle',
                'executor_model': row['model'], 'selected_repeat': row['repeat'],
                'records': records, 'actual_calls_with_observations': actual_calls(state),
                'all_repeats': all_repeats, 'repeat_results': deepcopy(all_repeats),
                'metrics': {'benchmark': 'bfcl', 'model': row['model_key'], 'task': row['task_id'],
                            'repeat': row['repeat'], 'status': row['status'], 'passed': row['official_passed'],
                            'requests': len(records), 'actual_tool_calls': row['actual_tool_calls'],
                            'history_tokens': row['tool_history_tokens'], 'cp_history_tokens': cp['history_tokens'],
                            'stop': row['termination_reason'], 'collection': 'vehicle_historical_identity'},
                'counter_provenance': tokenizer_spec,
                'counter_definition': 'template_tokens(visible_history)-template_tokens(same_history_without_tool_calls_and_observations); tools=[]',
                'request_format': 'Responses-compatible analysis view in request; exact reconstructed native inputs in native_request; untouched collector state in identity.json.gz',
                'protocol_deviations': ['Historical multi-call collection retained; complete request batches cannot be split.',
                                        'GPT output/temperature unspecified; OpenRouter output budget4096 and requested temperature0.',
                                        'Canonical model-failure state ends before rejected terminal response; terminal raw replies remain in API logs.',
                                        'Existing graph-edit boundaries and their scores are not transferred to these new boundaries.'],
                'source_files': [{'path': row['source_bundle_path'] + '/' + name, 'sha256': digest}
                                 for name, digest in row['source_sha256'].items()]}
        write(output / relative, data)
        exported = {k: row[k] for k in ['task_id','model','model_key','condition','repeat','tool_history_tokens',
                                       'actual_tool_calls','official_passed','termination_reason']}
        exported.update({k: cp[k] for k in ['request_index','nominal_before_actual_call_number','before_actual_call_number',
                                           'remaining_actual_calls','prefix_tool_history_tokens','moved_to_last_call_request','shared_request_batch']})
        exported.update(file=str(relative), source_bundle_path=row['source_bundle_path'],
                        cp_request_number=cp['request_number'], cp_before_actual_call_number=cp['before_actual_call_number'],
                        cp_completed_actual_calls=cp['completed_actual_calls'])
        index.append(exported)
        if cp['remaining_actual_calls'] not in (1,2) or cp['prefix_tool_history_tokens'] <= 1000:
            exceptions.append({**exported, 'exception': 'shared_request_batch' if cp['remaining_actual_calls'] > 2 else 'short_prefix_after_fallback'})
    write(output / 'index.json', index)
    csv_file(output / 'index.csv', index)
    csv_file(output / 'all-runs.csv', candidates)
    write(output / 'metadata/all_runs.json', candidates)
    write(output / 'metadata/source_inventory.json', inventory)
    write(output / 'boundary_exceptions.json', exceptions)
    csv_file(output / 'boundary_exceptions.csv', exceptions or [{'exception': 'none'}])
    rules = load(travel / 'selection-rules.json')
    rules.update(domain='vehicle', quotas=None, quota_note='All eligible unique model/case/condition representatives retained; no new collection.',
                 source_output_budget={'gpt51': 'unspecified historical setting', 'OpenRouter_models':4096},
                 parallel_call_policy='Keep original complete batches; exceptions listed explicitly.',
                 allowed_termination=['complete','tool_step_budget','output_budget'],
                 new_api_calls=0)
    write(output / 'selection-rules.json', rules)
    write(output / 'repository_split_overlap.json', {'training_scenario_ids': collected['training_scenario_ids'],
                                                    'heldout_scenario_ids': collected['heldout_final_scenario_ids'],
                                                    'selected_heldout_overlap': sorted({int(r['task_id'].rsplit('_',1)[1]) for r in index} & set(collected['heldout_final_scenario_ids'])),
                                                    'original_split_modified':False})
    (output / 'reference').mkdir(exist_ok=True)
    copy(travel / 'reference/trajectory-selection.md', output / 'reference/trajectory-selection.md')
    copy(baseline / 'PROTOCOL.md', output / 'reference/vehicle-original-protocol.md')
    archived = load(args.prepared_data_root / 'data_manifest.json')
    for relative, info in archived['files'].items():
        original = args.prepared_data_root / relative
        if sha(original) != info['sha256']:
            raise RuntimeError('Prepared archival data differs: ' + relative)
        copy(original, output / 'source_records/raw_export' / relative)
    write(output / 'metadata/raw_export_manifest.json', archived)
    for path in source.iterdir():
        if path.is_file() and path.name != 'key_usage_final.json':
            copy(path, output / 'metadata/vehicle_graph_v1' / path.name)
    for path in (source / 'source_code').rglob('*'):
        if path.is_file():
            copy(path, output / 'metadata/vehicle_graph_v1/source_code' / path.relative_to(source / 'source_code'))
    source_repository = Path(subprocess.check_output(['git', '-C', str(baseline), 'rev-parse', '--show-toplevel'], text=True).strip())
    tracked = subprocess.check_output(['git', 'ls-files', '-z', '--', str(baseline.relative_to(source_repository))], cwd=source_repository).decode().split('\0')
    for name in tracked:
        if name:
            path = source_repository / name
            copy(path, output / 'source_records/gpt51_original_experiment' / path.relative_to(baseline))
    print(json.dumps({'selected':len(index),'candidate_runs':len(candidates),
                      'models':{model:sum(r['model_key']==model for r in index) for model in MODELS},
                      'boundary_exceptions':len(exceptions),'new_api_calls':0,'output':str(output)}),flush=True)


if __name__ == '__main__':
    main()
