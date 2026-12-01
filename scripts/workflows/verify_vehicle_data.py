"""Verify the vehicle publication; no inference, credentials or network required.

Optional exact recount uses the pinned tokenizer and the travel-calibrated
counter. OPENROUTER_API_KEY, when already present, is checked for accidental
exposure but is never read from a file or printed by this verifier.
"""

import argparse
import csv
import gzip
import hashlib
import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path


def digest(path, decompress=False):
    h = hashlib.sha256()
    with (gzip.open(path, 'rb') if decompress else path.open('rb')) as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def read(path):
    with (gzip.open(path, 'rt') if path.suffix == '.gz' else path.open()) as handle:
        return json.load(handle)


def canon(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':'), default=str).encode()).hexdigest()


def scan_credentials(path, secret):
    pattern = re.compile(rb'(?:sk-or-v1-|sk-proj-)[A-Za-z0-9_-]{24,}')
    previous = b''
    with (gzip.open(path, 'rb') if path.suffix == '.gz' else path.open('rb')) as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            value = previous + block
            if pattern.search(value) or (secret and secret in value):
                raise RuntimeError('Credential detected in ' + str(path))
            previous = value[-max(256, len(secret)):]


def verify(root, tokenizer_dir=None):
    checks = Counter()

    def require(ok, message):
        checks['assertions'] += 1
        if not ok:
            raise RuntimeError(message)

    manifest = read(root / 'manifest.json')
    secret = os.environ.get('OPENROUTER_API_KEY', '').encode()
    for name, expected in manifest['files'].items():
        path = root / name
        require(path.is_file() and path.resolve().is_relative_to(root.resolve()), 'Invalid published path: ' + name)
        require(digest(path) == expected, 'Published SHA-256 mismatch: ' + name)
        scan_credentials(path, secret)
        checks['published_file_hashes'] += 1
    counter = None
    if tokenizer_dir:
        from vehicle_history_counter import Counter as HistoryCounter
        for name, info in read(root / 'tokenizer.json')['files'].items():
            require(digest(tokenizer_dir / name) == info['sha256'], 'Wrong pinned tokenizer: ' + name)
        counter = HistoryCounter(tokenizer_dir)
    candidates = read(root / 'metadata/all_runs.json')
    selected = read(root / 'index.json')
    require(len(candidates) == 600 and len(selected) == manifest['selected_trajectories'], 'Export coverage differs')
    require(len({(r['model_key'], r['task_id'], r['repeat']) for r in candidates}) == 600, 'Duplicate candidate')
    groups = defaultdict(list)
    official = Counter()
    for row in candidates:
        groups[(row['model_key'], row['task_id'])].append(row)
        official[row['model_key']] += row['official_passed']
        bundle = root / row['source_bundle_path']
        for name, expected in row['source_sha256'].items():
            require(digest(bundle / name) == expected, 'Source bundle hash differs: ' + str(bundle / name))
            checks['source_bundle_files'] += 1
        state = read(bundle / 'identity.json.gz')
        require(state['model'] == row['model'] and state['trajectory_id'] == row['task_id'], 'Wrong candidate identity')
        require(state['repetition_index'] + 1 == row['repeat'], 'Repeat numbering differs')
        allowed = {t.get('name', t.get('function', {}).get('name')) for t in state['tools']}
        calls = [(batch['request_index'], call) for batch in state['executed_batches']
                 for call in batch['calls'] if call.get('python_call') and call['name'] in allowed]
        require(len(calls) == row['actual_tool_calls'], 'Actual call count differs')
        require(read(bundle / 'score.json')['bfcl_official_pass'] == row['official_passed'], 'Official score differs')
        status_eligible = state['status'] in {'complete', 'complete_step_limit'} or 'max_tokens' in (state.get('termination_reason') or '')
        require(row['eligible'] == (status_eligible and row['tool_history_tokens'] > 1200 and len(calls) >= 5),
                'Eligibility differs')
        if counter:
            require(counter.count(state['messages']) == row['tool_history_tokens'], 'Full history recount differs')
            checks['full_history_recounts'] += 1
        checks['candidate_runs'] += 1
    require(official == {'gpt51':47,'muse':76,'qwen':57,'gemini':88,'claude':80}, 'Canonical official totals changed')
    expected_winners = {}
    for key, rows in groups.items():
        require(sorted(r['repeat'] for r in rows) == [1,2,3], 'Missing repetition')
        eligible = [r for r in rows if r['eligible']]
        if eligible:
            expected_winners[key] = min(eligible, key=lambda r: (-r['tool_history_tokens'], -r['actual_tool_calls'], r['repeat']))
    require(len(expected_winners) == len(selected), 'Some eligible cases were omitted')
    exceptions = []
    for row in selected:
        key = row['model_key'], row['task_id']
        winner = expected_winners.pop(key)
        require(row['repeat'] == winner['repeat'], 'Representative ranking differs')
        data = read(root / row['file'])
        bundle = root / data['source_bundle_path']
        state = read(bundle / 'identity.json.gz')
        require(data['schema_version'] == 'selected-trajectory-v1' and data['domain'] == 'vehicle', 'Schema differs')
        require(data['executor_model'] == winner['model'], 'Executor model changed')
        require(len(data['all_repeats']) == 3 and data['all_repeats'] == data['repeat_results'], 'Missing repeat results')
        records, cp = data['records'], data['compaction_point']
        require([i for i, record in enumerate(records) if record.get('compaction_before')] == [cp['request_index']],
                'Compaction marker differs')
        require(len(records) == len(state['requests']), 'Saved native request coverage differs')
        calls = data['actual_calls_with_observations']
        require(len(calls) == data['actual_tool_calls'], 'Selected actual call coverage differs')
        for index, (record, original) in enumerate(zip(records, state['requests'])):
            native = record['native_request']
            items = native['input' if state['api_style'] == 'responses' else 'messages']
            require(items == original['input_items'] and native['tools'] == state['tools'], 'Native input rewritten')
            require(canon({'items':items,'tools':native['tools']}) == original['input_sha256'], 'Native input fingerprint differs')
            require(record['request_index'] == index and record['request_number'] == index+1, 'Request numbering differs')
            require(record['observations'] == [{'type':'function_call_output','call_id':c['id'],'output':c['result']}
                                               for c in original['tool_calls']], 'Tool feedback rewritten')
            require(record['executed_calls'] == sum(c['request_index']==index for c in calls), 'Executed-call pairing differs')
            checks['native_requests_verified'] += 1
        for position, call in enumerate(calls, 1):
            require(call['actual_call_number'] == position, 'Actual-call sequence differs')
            target = state
            for part in call['observation_pointer'].strip('/').split('/'):
                target = target[int(part)] if isinstance(target, list) else target[part]
            require(target == call['observation'] == call['call']['result'], 'Observation source differs')
        preceding = sum(call['request_index'] < cp['request_index'] for call in calls)
        require(cp['completed_actual_calls'] == preceding and cp['before_actual_call_number'] == preceding+1,
                'Boundary call number differs')
        require(cp['remaining_actual_calls'] == len(calls)-preceding and cp['request_number'] == cp['request_index']+1,
                'Boundary remaining count differs')
        require(records[cp['request_index']]['native_input_sha256'] == cp['native_input_sha256'], 'Boundary native fingerprint differs')
        if counter:
            default = calls[-2]['request_index']
            prefix = counter.count(state['requests'][default]['input_items'])
            expected = calls[-1]['request_index'] if prefix<=1000 else default
            require(cp['request_index'] == expected and cp['moved_to_last_call_request'] == (prefix<=1000),
                    'Boundary rule differs')
            require(counter.count(state['requests'][expected]['input_items']) == cp['prefix_tool_history_tokens'],
                    'Boundary recount differs')
            checks['boundary_recounts'] += 1
        if cp['remaining_actual_calls'] not in [1,2] or cp['prefix_tool_history_tokens']<=1000:
            exceptions.append(row['file'])
        checks['selected_trajectories'] += 1
    require(not expected_winners, 'Unexported eligible representative')
    require(set(exceptions) == {r['file'] for r in read(root / 'boundary_exceptions.json')}, 'Boundary exceptions differ')
    inventory = read(root / 'metadata/raw_export_manifest.json')
    for name, info in inventory['files'].items():
        path = root / 'source_records/raw_export' / name
        require(digest(path) == info['sha256'], 'Original archival bytes differ: '+name)
        if info['transformation'] == 'gzip_lossless':
            require(digest(path, decompress=True) == info['source_sha256'], 'Decompressed original JSONL differs: '+name)
        else:
            require(info['sha256'] == info['source_sha256'], 'Original source copy differs: '+name)
        checks['archival_source_files'] += 1
    overlap = read(root / 'repository_split_overlap.json')
    require(not overlap['selected_heldout_overlap'] and not overlap['original_split_modified'], 'Held-out split changed')
    return {'passed':True,'selected':len(selected),'candidate_runs':len(candidates),
            'models':[{'model_key':model,'cases':sum(r['model_key']==model for r in selected),
                       'conditions':dict(Counter(r['condition'] for r in selected if r['model_key']==model))}
                      for model in ['gpt51','muse','qwen','gemini','claude']],
            'boundary_exceptions':len(exceptions),'checks':dict(checks),'exact_token_recount':bool(counter),
            'actual_key_scan_performed':bool(secret),'new_api_calls':0}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-root', type=Path, default=Path(__file__).resolve().parents[2]/'data/vehicle')
    parser.add_argument('--tokenizer-dir', type=Path)
    parser.add_argument('--write-receipt', action='store_true')
    args = parser.parse_args()
    report = verify(args.data_root, args.tokenizer_dir)
    if args.write_receipt:
        (args.data_root/'verification.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report),flush=True)
