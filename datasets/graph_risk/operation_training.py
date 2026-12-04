"""Family splits, frozen source inventory and complete oracle action trajectories."""
from collections import Counter
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import random
from tempfile import TemporaryDirectory

from cs769.datasets.graph_risk import sha, write
from cs769.models.pilot_edits import as_chat, build_version, compact
from cs769.models.graph_memory.operation_space import (VERSION, STOP, canonical, check_graph,
    enumerate_legal, information, render_input)
from cs769.tasks.risk_model_training.oracle import constraints, choose, rewards, preserves
from cs769.tasks.risk_model_training.metrics import penalty
from cs769.tasks.offline_simulation.common import PROJECT, encoder, usage


def split_families(numbers, sizes, seed):
    if len(set(numbers)) != len(numbers) or sum(sizes.values()) != len(numbers) or set(sizes) != {'train', 'validation', 'test'}:
        raise ValueError('Need unique families and exact train/validation/test sizes')
    if any(not isinstance(n, int) or n < 1 for n in sizes.values()):
        raise ValueError('Every split needs a positive integer size')
    shuffled = sorted(numbers)
    random.Random(seed).shuffle(shuffled)
    offset, result = 0, {}
    for split in ('train', 'validation', 'test'):
        result[split] = sorted(shuffled[offset:offset + sizes[split]])
        offset += sizes[split]
    return result


def inventory(config):
    roots = [PROJECT / p for p in config['dataset']['source_roots']]
    result = []
    for number in config['dataset']['numbers']:
        matches = [(root, root / 'artifacts' / f'question_{number}' / 'identity') for root in roots
                   if (root / 'artifacts' / f'question_{number}' / 'identity/driver_api.json').exists()]
        if not matches:
            raise ValueError(f'Missing identity source for {number}')
        root, folder = matches[0]
        tape = json.loads((folder / 'driver_api.json').read_text())
        manifest = json.loads((folder / 'manifest.json').read_text())
        if manifest['status'] != 'complete':
            raise ValueError(f'Identity {number} is not complete')
        tokens = sum(row['total_tokens'] for row in usage(tape))
        if tokens != manifest['usage']['total_tokens']:
            raise ValueError('Identity token accounting mismatch')
        inputs = root / 'inputs' / f'question_{number}'
        entry = json.loads((inputs / 'entry.json').read_text())
        plan_file = inputs / 'plan.json'
        if plan_file.exists():
            plan = json.loads(plan_file.read_text())
        else:
            # Author a local reference template, without modifying old inputs.
            path = PROJECT / 'tasks/function_calling/oracle_bfcl/prepare_plans.py'
            spec = importlib.util.spec_from_file_location('operation_reference_plan', path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            # Historical authoring writes plan.json. Run it ONLY in a disposable
            # copy, supplying the original request's public tool schemas.
            with TemporaryDirectory(prefix='operation_oracle_plan_') as directory:
                module.ROOT = Path(directory)
                temporary = module.ROOT / 'inputs' / f'question_{number}'
                temporary.mkdir(parents=True)
                authored_entry = dict(entry, function=deepcopy(tape[0]['request']['tools']))
                write(temporary / 'entry.json', authored_entry)
                write(temporary / 'reference.json', json.loads((inputs / 'reference.json').read_text()))
                plan = module.make({'number': number, 'slug': f'question_{number}'})
        if len(plan['turns']) != len(entry['question']):
            raise ValueError('Reference plan/user turn count mismatch')
        source_paths = [folder / 'driver_api.json', folder / 'manifest.json',
                        folder / 'effective_config.json', inputs / 'entry.json', inputs / 'reference.json']
        if plan_file.exists():
            source_paths.append(plan_file)
        result.append({'number': number, 'identity_folder': str(folder), 'identity_tokens': tokens,
                       'identity_passed': manifest['passed'], 'plan': plan, 'entry': entry,
                       'sources': {str(p.relative_to(PROJECT)): sha(p) for p in source_paths}})
    return result


def prepare(config, root):
    from cs769.runtime.execution.bootstrap import ensure_bfcl
    ensure_bfcl()
    if root.exists():
        raise FileExistsError('Preserve existing dataset/run; choose a new root')
    splits = split_families(config['dataset']['numbers'], config['dataset']['split_sizes'], config['dataset']['seed'])
    cases = inventory(config)
    penalty_spec = penalty([c['identity_tokens'] for c in cases],
                           config['validation']['failure_quantile'], config['validation']['failure_multiplier'])
    enc = encoder()
    count = lambda text: len(enc.encode(text, disallowed_special=()))
    root.mkdir(parents=True)
    write(root / 'metadata/config.json', config)
    write(root / 'metadata/splits.json', splits)
    write(root / 'metadata/failure_penalty.json', penalty_spec)
    write(root / 'metadata/cases.json', cases)
    write(root / 'metadata/manifest.json', {'task': 'risk_model_training', 'display_name': 'risk model training',
        'formal_task': True, 'status': 'preparing', 'effective_config': 'metadata/config.json'})
    source_hashes = {}
    for case in cases:
        source_hashes.update(case['sources'])
    write(root / 'metadata/historical_sources.json', source_hashes)
    handles = {}
    counts, split_inputs, case_stats = Counter(), {}, []
    try:
        for split in splits:
            path = root / 'data' / f'{split}.jsonl'
            path.parent.mkdir(exist_ok=True)
            handles[split] = path.open('x')
        for case in cases:
            n = case['number']
            split = next(s for s, nums in splits.items() if n in nums)
            tape = json.loads((Path(case['identity_folder']) / 'driver_api.json').read_text())
            stats = {'number': n, 'split': split, 'stages': 0, 'decisions': 0, 'candidates': 0}
            for index, record in enumerate(tape):
                native = as_chat(record['request']['input'])
                boundary = max(i for i, m in enumerate(native) if m.get('role') == 'user')
                if boundary == 0:
                    continue
                prefix, current = native[:boundary], native[boundary:]
                version = build_version(prefix, config['graph_mode'], count, user_layout='single_copy_v1')
                check_graph(version, count)
                turn = record['turn']
                args = [json.loads(item['arguments']) for row in tape[index:] for item in row['response']['output']
                        if item.get('type') == 'function_call']
                future_users = [m['content'] for users in case['entry']['question'][turn:] for m in users if m.get('role') == 'user']
                required = constraints(version, args, case['plan']['turns'][turn:], future_users, config['oracle'])
                stats['stages'] += 1
                for step in range(config['operations']['max_edits_per_request'] + 1):
                    pairs = enumerate_legal(version, count, config['operations'])
                    chosen, after = choose(version, pairs, required)
                    labels = rewards(pairs, chosen, config['reward'])
                    info = information(version, current)
                    for (action, _), reward in zip(pairs, labels):
                        key = hashlib.sha256(render_input(info, action).encode()).hexdigest()
                        old = split_inputs.setdefault(key, split)
                        if old != split:
                            raise ValueError('Identical model input crosses family split')
                    sample = {'id': f'{n}/request_{index}/edit_{step}', 'family': n, 'split': split,
                              'information': info,
                              'candidates': [{'operation': action, 'reward': reward} for (action, _), reward in zip(pairs, labels)],
                              'oracle_operation': chosen, 'graph_sha256': version['graph_sha256']}
                    handles[split].write(compact(sample) + '\n')
                    # Future-dependent oracle evidence is separate from model inputs.
                    witness = root / 'oracle' / f'question_{n}' / f'request_{index:02d}_edit_{step:02d}.json'
                    write(witness, {'requirements': required, 'operation': chosen,
                                    'before_tokens': version['memory_tokens'], 'after_tokens': after['memory_tokens'],
                                    'before_hash': version['graph_sha256'], 'after_hash': after['graph_sha256'],
                                    'graph_mode': config['graph_mode'], 'all_required_evidence_preserved': preserves(after, required)})
                    stats['decisions'] += 1
                    stats['candidates'] += len(pairs)
                    counts[f'{split}_decisions'] += 1
                    counts[f'{split}_candidates'] += len(pairs)
                    if chosen['operation'] == STOP:
                        break
                    if step == config['operations']['max_edits_per_request']:
                        raise ValueError('Oracle exceeded edit limit before STOP; no silent truncation')
                    version = after
                else:
                    raise ValueError('Incomplete oracle trajectory')
            case_stats.append(stats)
            write(root / 'reports/prepare_progress.json', {'cases_done': len(case_stats), 'cases_total': len(cases), 'last_case': stats, 'counts': dict(counts)})
            print(compact({'stage': 'prepare', **stats}), flush=True)
    finally:
        for handle in handles.values():
            handle.close()
    if any(sha(PROJECT / path) != value for path, value in source_hashes.items()):
        raise ValueError('Historical source changed during prepare')
    data_hashes = {split: sha(root / 'data' / f'{split}.jsonl') for split in splits}
    result = {'task': 'risk model training', 'graph_mode': config['graph_mode'], 'splits': splits,
              'counts': dict(counts), 'cases': case_stats, 'data_sha256': data_hashes,
              'operation_version': VERSION, 'failure_penalty': penalty_spec,
              'new_model_calls': 0, 'oracle_performance_measured': False,
              'oracle_labels': 'Exact agreement with standard constrained teacher; not actual solver reward.',
              'source_scope': 'All observed identity stages, including failed identities; reference plan supplies teacher-only dependency witnesses.'}
    write(root / 'reports/prepared_data.json', result)
    write(root / 'metadata/manifest.json', {'task': 'risk_model_training', 'display_name': 'risk model training',
        'formal_task': True, 'status': 'prepared', 'effective_config': 'metadata/config.json',
        'outputs': {'dataset': 'reports/prepared_data.json', 'splits': 'metadata/splits.json'}})
    return result


def load_decisions(root, split):
    report = json.loads((root / 'reports/prepared_data.json').read_text())
    path = root / 'data' / f'{split}.jsonl'
    if sha(path) != report['data_sha256'][split]:
        raise ValueError('Frozen data changed')
    return [json.loads(line) for line in path.read_text().splitlines()]
