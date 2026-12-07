"""Export a mechanical single-call view of frozen travel trajectories (no inference)."""
import argparse
from collections import Counter
from copy import deepcopy
import csv
import hashlib
import io
import json
from pathlib import Path


def digest(data):
    return hashlib.sha256(data).hexdigest()


def interleave(items):
    """Move each existing observation directly after its matching call.

    Fail on incomplete/ambiguous histories instead of inventing tool results.
    Other messages retain their relative order and content.
    """
    calls = [x['call_id'] for x in items if x.get('type') == 'function_call']
    observations = [x for x in items if x.get('type') == 'function_call_output']
    ids = [x['call_id'] for x in observations]
    if len(set(calls)) != len(calls) or Counter(calls) != Counter(ids):
        raise ValueError('History must contain exactly one observation per call')
    by_id = {x['call_id']: x for x in observations}
    result = []
    for item in items:
        if item.get('type') == 'function_call_output':
            continue
        result.append(deepcopy(item))
        if item.get('type') == 'function_call':
            result.append(deepcopy(by_id[item['call_id']]))
    return result


def chunks(output):
    """Keep accompanying text once; preserve the original response item order."""
    result, current, has_call = [], [], False
    for item in output:
        if item.get('type') == 'function_call':
            if has_call:
                result.append(current)
                current = []
            has_call = True
        current.append(deepcopy(item))
    result.append(current)
    return result


def transform(source, source_file, source_sha256):
    records, mapping = [], {}
    source_records = source['records']
    for old_index, record in enumerate(source_records):
        output = record['response']['output']
        calls = [x for x in output if x.get('type') == 'function_call']
        obs = record['observations']
        if (Counter(x['call_id'] for x in calls) != Counter(x['call_id'] for x in obs)
                or len({x['call_id'] for x in calls}) != len(calls)
                or record['executed_calls'] != len(calls)):
            raise ValueError(f'Unmatched or unexecuted calls at source record {old_index}')
        by_id = {x['call_id']: x for x in obs}
        history = interleave(record['request']['input'])
        mapping[old_index] = len(records)
        parts = chunks(output)
        for part_index, part in enumerate(parts):
            part_calls = [x for x in part if x.get('type') == 'function_call']
            part_obs = [deepcopy(by_id[x['call_id']]) for x in part_calls]
            request = deepcopy(record['request'])
            request['input'] = deepcopy(history)
            records.append({
                'request': request,
                'response': {'model': record['response'].get('model'), 'output': part},
                'observations': part_obs,
                'executed_calls': len(part_calls),
                'turn': record.get('turn'),
                'provenance': {
                    'source_request_index': old_index,
                    'source_response_part': part_index + 1,
                    'source_response_parts': len(parts),
                    'source_batch_call_count': len(calls),
                    'synthetic_boundary': part_index > 0,
                    'request_was_sent': False,
                    'additional_inference': False,
                    'request_input_changed': request['input'] != record['request']['input'],
                },
            })
            history.extend(deepcopy(part))
            history.extend(deepcopy(part_obs))
    old_cp = source['compaction_point']
    cp_index = mapping[old_cp['request_index']]
    completed = sum(r['executed_calls'] for r in records[:cp_index])
    total = sum(r['executed_calls'] for r in records)
    assert total == source['actual_tool_calls']
    assert total - completed == old_cp['remaining_actual_calls']
    records[cp_index]['compaction_before'] = True
    # Keep the original real boundary, including the documented three-call case.
    # Splitting is not a new selection experiment and does not create new scores.
    result = {
        'schema_version': 'mechanically-split-trajectory-v1',
        **{k: source[k] for k in ('dataset', 'task_type', 'domain', 'task_id',
                                  'condition', 'model', 'model_key', 'selected_repeat')},
        'derivation': {
            'method': 'mechanical_call_observation_interleaving',
            'source_file': source_file, 'source_sha256': source_sha256,
            'new_api_calls': 0, 'environment_replayed': False,
            'independent_single_call_decisions': False,
            'source_request_count': len(source_records),
            'source_multi_call_responses': sum(r['executed_calls'] > 1 for r in source_records),
            'source_record_to_first_derived_record': {str(k): v for k, v in mapping.items()},
        },
        'metrics': {
            'records': len(records), 'actual_tool_calls': total,
            'multi_call_records': 0,
            'history_tokens': None,
            'token_measurement_status': 'not_recomputed_for_derived_input',
        },
        'source_evaluation': {
            'official_passed': source['official_passed'],
            'termination_reason': source['termination_reason'],
            'metrics': deepcopy(source['metrics']),
            'compaction_point': deepcopy(old_cp),
            'applies_to': 'original_execution_only',
        },
        'compaction_point': {
            'position': 'before_model_request',
            'request_index': cp_index, 'request_number': cp_index + 1,
            'before_actual_call_number': completed + 1,
            'completed_actual_calls': completed, 'remaining_actual_calls': total - completed,
            'source_request_index': old_cp['request_index'],
            'rule': 'preserve_original_boundary', 'synthetic_boundary': False,
            'history_tokens': None,
            'source_history_tokens': old_cp['history_tokens'],
        },
        'records': records,
    }
    # Verify every response item, including attached prose, and every tool result.
    for i, original in enumerate(source_records):
        group = [r for r in records if r['provenance']['source_request_index'] == i]
        assert [x for r in group for x in r['response']['output']] == original['response']['output']
        assert [x for r in group for x in r['observations']] == original['observations']
    return result


def encode(data):
    return (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode()


def export(source_dir, output_dir):
    source_dir, output_dir = Path(source_dir), Path(output_dir)
    files, rows, source_hashes = {}, [], {}
    for path in sorted((source_dir / 'BFCL').rglob('*.json')):
        raw = path.read_bytes()
        relative = path.relative_to(source_dir)
        source_hashes[path] = digest(raw)
        derived = transform(json.loads(raw), str(path), digest(raw))
        files[str(relative)] = encode(derived)
        cp, original = derived['compaction_point'], derived['source_evaluation']
        rows.append({
            'file': str(relative), 'task_id': derived['task_id'], 'model': derived['model'],
            'source_requests': derived['derivation']['source_request_count'],
            'source_multi_call_responses': derived['derivation']['source_multi_call_responses'],
            'derived_records': len(derived['records']),
            'actual_tool_calls': derived['metrics']['actual_tool_calls'],
            'cp_record_index': cp['request_index'], 'cp_record_number': cp['request_number'],
            'cp_before_actual_call_number': cp['before_actual_call_number'],
            'remaining_actual_calls': cp['remaining_actual_calls'],
            'source_cp_history_tokens': cp['source_history_tokens'],
            'source_official_passed': original['official_passed'],
        })
    if not rows:
        raise ValueError('No source trajectories')
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    files['index.csv'] = stream.getvalue().encode()
    summary = {
        'trajectories': len(rows),
        'trajectories_with_split_batches': sum(r['source_multi_call_responses'] > 0 for r in rows),
        'source_requests': sum(r['source_requests'] for r in rows),
        'source_multi_call_responses': sum(r['source_multi_call_responses'] for r in rows),
        'derived_records': sum(r['derived_records'] for r in rows),
        'actual_tool_calls': sum(r['actual_tool_calls'] for r in rows),
        'new_api_calls': 0,
        'checks': ['all response items preserved once in original order',
                   'all observations preserved and paired by call_id',
                   'at most one tool call per derived record',
                   'source boundary remapped without changing remaining calls',
                   'source files unchanged'],
    }
    files['verification.json'] = encode(summary)
    files['manifest.json'] = encode({'schema_version': 'mechanically-split-manifest-v1',
                                    'files': {p: digest(b) for p, b in files.items()},
                                    'generator_sha256': digest(Path(__file__).read_bytes())})
    # Preflight every destination before writing; never replace a conflicting file.
    for relative, raw in files.items():
        target = output_dir / relative
        if target.exists() and target.read_bytes() != raw:
            raise ValueError(f'Conflicting output file: {target}')
    for relative, raw in files.items():
        target = output_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            target.write_bytes(raw)
    assert all(digest(p.read_bytes()) == h for p, h in source_hashes.items())
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', default='data/travel')
    parser.add_argument('--output', default='data/travel_single_call')
    args = parser.parse_args()
    export(args.source, args.output)
