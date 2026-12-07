"""Select and export Jiato's sanitized historical trading runs, entirely offline."""
import argparse
from collections import Counter as Counts, defaultdict
from copy import deepcopy
import csv
import hashlib
import json
from pathlib import Path

from vehicle_history_counter import Counter, normalize
from export_vehicle_data import normalized_items

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'data/trading'
SOURCE = OUT / 'source_records'


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def table(path, rows):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def source_pair(folder, index, event):
    base = folder / 'requests' / f'{index + 1:04d}'
    matches = []
    for path in sorted(base.rglob('response.json')):
        response = read(path)
        if response.get('id') == event['response'].get('id'):
            matches.append((path.parent / 'request.json', path, response))
    if len(matches) != 1:
        raise ValueError(f'Expected one completed response receipt: {base}, got {len(matches)}')
    request_path, response_path, response = matches[0]
    return request_path, response_path, read(request_path), response


def load_run(row):
    folder = SOURCE / row['source_run_path']
    state = read(folder / 'full_trajectory.sanitized.json')
    summary = read(folder / 'summary.json')
    events = state['events']
    assert summary['task_id'] == row['task_id'] and summary['repeat'] == int(row['repeat'])
    assert len(events) == summary['request_count']
    requests, responses, calls = [], [], []
    previous_visible = None
    for i, event in enumerate(events):
        assert event['request_index'] == i + 1
        _, _, req, resp = source_pair(folder, i, event)
        requests.append(req)
        responses.append(resp)
        message = resp['choices'][0]['message']
        assert message.get('tool_calls', []) == event['calls']
        assert len(event['calls']) == len(event['outputs'])
        visible = normalized_items(req['messages'])
        if previous_visible is not None:
            assert visible[:len(previous_visible)] == previous_visible, (row['run_id'], i, 'noncausal request history')
        observations = []
        allowed = {t['function']['name'] for t in req['tools']}
        for position, (call, result) in enumerate(zip(event['calls'], event['outputs'])):
            f = call['function']
            # All current data should dispatch successfully; fail closed on a new
            # unsupported proposal rather than silently count it as execution.
            assert f['name'] in allowed and isinstance(json.loads(f['arguments']), dict)
            assert not result.startswith('Error during execution: invalid tool call')
            common_call = {'type': 'function_call', 'call_id': call['id'],
                           'name': f['name'], 'arguments': f['arguments']}
            calls.append({'actual_call_number': len(calls) + 1, 'request_index': i,
                          'turn': event['turn'] + 1, 'position_in_batch': position,
                          'call': common_call, 'observation': result,
                          'observation_pointer': f'/events/{i}/outputs/{position}'})
            observations.append({'type': 'function_call_output', 'call_id': call['id'], 'output': result})
        previous_visible = visible + normalized_items([dict(message, role='assistant')]) + observations
    assert normalized_items(state['messages']) == previous_visible, (row['run_id'], 'final history mismatch')
    assert len(calls) == summary['tool_calls']
    return state, summary, requests, responses, calls


def boundary(calls, requests, counter):
    if len(calls) < 2:
        return None
    index = calls[-2]['request_index']
    prefix = counter.count(requests[index]['messages'])
    moved = prefix <= 1000
    if moved:
        index = calls[-1]['request_index']
        prefix = counter.count(requests[index]['messages'])
    preceding = sum(c['request_index'] < index for c in calls)
    return {'position': 'before_model_request', 'request_index': index, 'request_number': index + 1,
            'before_actual_call_number': preceding + 1, 'completed_actual_calls': preceding,
            'nominal_before_actual_call_number': len(calls) if moved else len(calls) - 1,
            'remaining_actual_calls': len(calls) - preceding, 'history_tokens': prefix,
            'prefix_tool_history_tokens': prefix, 'moved_to_last_call_request': moved,
            'shared_request_batch': sum(c['request_index'] == index for c in calls) > 1,
            'rule': 'last_call_fallback' if moved else 'penultimate_call'}


def main(tokenizer_dir):
    tokenizer_meta = read(ROOT / 'data/travel/tokenizer.json')
    for name, entry in tokenizer_meta['files'].items():
        assert sha(tokenizer_dir / name) == entry['sha256'], name
    counter = Counter(tokenizer_dir)
    # Reproduce the travel counts before applying its counter to another domain.
    calibration = 0
    for path in (ROOT / 'data/travel/BFCL').rglob('*.json'):
        d = read(path)
        last = d['records'][-1]
        history = last['request']['input'] + last['response']['output'] + last['observations']
        assert counter.count(history) == d['tool_history_tokens'], path
        assert counter.count(d['records'][d['compaction_point']['request_index']]['request']['input']) == d['compaction_point']['history_tokens'], path
        calibration += 1
    with (SOURCE / 'index/formal600_with_supplement.csv').open(encoding='utf-8-sig') as stream:
        source_rows = list(csv.DictReader(stream))
    candidates, groups = [], defaultdict(list)
    for n, original in enumerate(source_rows, 1):
        state, summary, requests, responses, calls = load_run(original)
        history = counter.count(state['messages'])
        cp = boundary(calls, requests, counter)
        reasons = []
        if summary['stop_reason'] != 'complete':
            reasons.append('unaccepted_termination')
        if history <= 1200:
            reasons.append('full_history_le_1200')
        if len(calls) < 5:
            reasons.append('actual_calls_lt_5')
        if cp is None or cp['history_tokens'] <= 1000:
            reasons.append('missing_or_short_compaction_prefix')
        model = 'gpt51' if original['model'] == 'gpt' else original['model']
        row = {'task_id': original['task_id'], 'model_key': model, 'model': summary['model_id'],
               'condition': 'long_context' if 'long_context' in original['task_id'] else 'base',
               'repeat': int(original['repeat']), 'tool_history_tokens': history,
               'actual_tool_calls': len(calls), 'requests': len(requests),
               'official_passed': original['official_success'] == 'True',
               'termination_reason': summary['stop_reason'], 'eligible': not reasons,
               'exclusion_reasons': '|'.join(reasons),
               'prefix_tool_history_tokens': cp['history_tokens'] if cp else 0,
               'request_index': cp['request_index'] if cp else -1,
               'remaining_actual_calls': cp['remaining_actual_calls'] if cp else 0,
               'moved_to_last_call_request': cp['moved_to_last_call_request'] if cp else False,
               'multi_call_responses': sum(len(e['calls']) > 1 for e in state['events']),
               'source_run_path': original['source_run_path'], 'run_id': original['run_id'],
               'score_source': original['score_source']}
        candidates.append(row)
        groups[model, original['task_id']].append(row)
        if n % 50 == 0:
            print(f'Measured and checked {n}/600 runs', flush=True)
    assert len(candidates) == 600 and len(groups) == 200
    winners = []
    for key, rows in groups.items():
        assert sorted(r['repeat'] for r in rows) == [1, 2, 3]
        eligible = [r for r in rows if r['eligible']]
        if eligible:
            winners.append(min(eligible, key=lambda r: (-r['tool_history_tokens'], -r['actual_tool_calls'], r['repeat'])))
    winners.sort(key=lambda r: (r['model_key'], -r['tool_history_tokens'], -r['actual_tool_calls'], r['task_id']))
    table(OUT / 'all-runs.csv', candidates)
    index, hashes = [], {}
    lookup = {r['run_id']: r for r in source_rows}
    for winner in winners:
        original = lookup[winner['run_id']]
        state, summary, requests, responses, calls = load_run(original)
        cp = boundary(calls, requests, counter)
        records = []
        folder = SOURCE / winner['source_run_path']
        sources = {}
        score_path = (SOURCE / original['supplemental_score_path'] if original['supplemental_score_path']
                      else folder / 'official_score.json')
        assert read(score_path)['valid'] == winner['official_passed']
        for p in [folder / 'full_trajectory.sanitized.json', folder / 'summary.json', score_path,
                  SOURCE / 'index/formal600_with_supplement.csv']:
            sources[str(p.relative_to(OUT))] = sha(p)
        for i, (request, response, event) in enumerate(zip(requests, responses, state['events'])):
            request_path, response_path, _, _ = source_pair(folder, i, event)
            for p in [request_path, response_path]:
                sources[str(p.relative_to(OUT))] = sha(p)
            observations = [{'type': 'function_call_output', 'call_id': c['id'], 'output': o}
                            for c, o in zip(event['calls'], event['outputs'])]
            records.append({'request': {'model': request['model'],
                                        'input': normalized_items(request['messages']),
                                        'tools': [{'type': 'function', **deepcopy(t['function'])} for t in request['tools']]},
                            'native_request': request, 'raw_response': response,
                            'response': {'model': response.get('model'), 'output': normalized_items([dict(response['choices'][0]['message'], role='assistant')]),
                                         'usage': response.get('usage')},
                            'observations': observations, 'executed_calls': len(event['calls']),
                            'turn': event['turn'] + 1, 'request_index': i, 'request_number': i + 1,
                            'source_request_file': str(request_path.relative_to(OUT))})
        records[cp['request_index']]['compaction_before'] = True
        assert counter.count(records[cp['request_index']]['request']['input']) == cp['history_tokens']
        repetitions = groups[winner['model_key'], winner['task_id']]
        data = {'schema_version': 'selected-trajectory-v1', 'dataset': 'BFCL', 'task_type': 'multi_turn', 'domain': 'trading',
                'task_id': winner['task_id'], 'condition': winner['condition'], 'model': winner['model_key'],
                'model_key': winner['model_key'], 'executor_model': winner['model'], 'selected_repeat': winner['repeat'],
                'metrics': winner, 'actual_tool_calls': len(calls), 'official_passed': winner['official_passed'],
                'compaction_point': cp, 'repeat_results': repetitions, 'records': records,
                'actual_calls_with_observations': calls, 'source_files': sources,
                'provenance': {'source_branch_commit': 'a93d2ece692f72dc7ebbdc1147897b3af339a9b1',
                               'release_tag': 'jiato-trading-data-20261201',
                               'sanitized_source': True, 'counts_apply_to_sanitized_visible_text': True,
                               'request_source': 'standalone request.json; event request snapshots not used',
                               'original_batch_execution_preserved': True, 'new_api_calls': 0}}
        filename = f'BFCL_{winner["task_id"].rsplit("_", 1)[1]}_{winner["condition"]}_{winner["model_key"]}.json'
        path = OUT / 'BFCL/multi_turn' / winner['model_key'] / filename
        write(path, data)
        hashes[str(path.relative_to(OUT))] = sha(path)
        index.append({**winner, 'file': str(path.relative_to(OUT)),
                      'cp_request_number': cp['request_number'], 'cp_before_actual_call_number': cp['before_actual_call_number'],
                      'cp_completed_actual_calls': cp['completed_actual_calls']})
    table(OUT / 'index.csv', index)
    write(OUT / 'index.json', index)
    write(OUT / 'tokenizer.json', tokenizer_meta)
    write(OUT / 'selection-rules.json', {'version': 'trading-prefix-filter-v2',
          'eligibility': {'history_tokens_gt': 1200, 'actual_calls_min': 5, 'compaction_prefix_tokens_gt': 1000},
          'ranking': ['tool_history_tokens descending', 'actual_tool_calls descending', 'repeat ascending'],
          'compaction': 'penultimate actual call request; if prefix <=1000 use last actual call request; if still <=1000 exclude',
          'quota': None, 'official_success_required': False,
          'repeat_order': 'numeric ascending 1,2,3; original success-first reference_order is not used',
          'parallel_batches': 'retain real complete batch; no synthetic request or interior boundary'})
    report = {'passed': True, 'candidate_runs': len(candidates), 'eligible_repeats': sum(r['eligible'] for r in candidates),
              'selected': len(winners), 'models': dict(Counts(r['model_key'] for r in winners)),
              'conditions': dict(Counts(r['condition'] for r in winners)),
              'travel_counter_calibration': calibration, 'all_requests_causal_prefix_verified': True,
              'all_final_histories_match_actual_requests_and_responses': True,
              'all_call_observation_pairs_verified': True, 'new_api_calls': 0}
    write(OUT / 'verification.json', report)
    for name in ['all-runs.csv', 'index.csv', 'index.json', 'tokenizer.json', 'selection-rules.json', 'verification.json']:
        hashes[name] = sha(OUT / name)
    write(OUT / 'manifest.json', {'files': hashes, 'generator_sha256': sha(Path(__file__)),
          'archives': read(OUT / 'ARTIFACTS.json')['archives'], 'sanitized_source': True})
    print(json.dumps(report, indent=2), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tokenizer-dir', type=Path, required=True)
    main(parser.parse_args().tokenizer_dir)
