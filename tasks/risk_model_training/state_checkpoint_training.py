"""Retrain the formal risk-model pipeline against the selected v3 state teacher.
Old frozen runs and shared training/model implementations remain untouched.
"""
import argparse
from collections import Counter
from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import time

from cs769.datasets.graph_risk import sha, write
from cs769.datasets.graph_risk.operation_training import inventory, split_families
from cs769.models.pilot_edits import as_chat, build_version, compact
from cs769.models.graph_memory.operation_space import STOP, canonical, check_graph, information, render_input
from cs769.tasks.offline_simulation.common import PROJECT, encoder
from . import mark, freeze_code, verify, validate_config
from .metrics import penalty, summarize
from .oracle import rewards
from . import oracle_evaluation as harness
from . import state_preserving_teacher as teacher
from .state_checkpoint import CHECKPOINT, enumerate_operations, validate_checkpoint
from .state_checkpoint_evaluation import retains_required
from .solver_execution import PolicyFailure

DEFAULT_ROOT = PROJECT / 'experiment/graph_risk/risk_model_training/state/executions/travel_fifty_v3_training'
SCRIPT = PROJECT / 'scripts/state_checkpoint_training.py'


def teacher_choice(version, pairs, required):
    if version.get('state_checkpoint'):
        return pairs[0]
    chosen, after = teacher.choose(version, [(a,v) for a,v in pairs if a['operation'] != CHECKPOINT], required)
    if chosen['operation'] == STOP:
        eligible = [(a,v) for a,v in pairs if a['operation'] == CHECKPOINT and retains_required(v,required)]
        if eligible:
            chosen, after = eligible[0]
            validate_checkpoint(version, after, _count)
    return chosen, after


def preserved(version, required):
    return retains_required(version, required) if version.get('state_checkpoint') else teacher.preserves(version, required)


_enc = None
def _count(text):
    global _enc
    if _enc is None:
        _enc = encoder()
    return len(_enc.encode(text, disallowed_special=()))


def freeze(root):
    if not (root/'metadata/shared_prefixes').exists():
        setup_shared_prefixes(root)
    freeze_code(root)
    path = root / 'metadata/runtime_sources.json'
    hashes = json.loads(path.read_text())
    # Evidence-graph work is independent and may change in another active chat.
    excluded = 'tasks/risk_model_training/evidence_oracle_refinement.py'
    hashes.pop(excluded, None)
    hashes[str(SCRIPT.relative_to(PROJECT))] = sha(SCRIPT)
    destination = root / 'metadata/source_code' / SCRIPT.relative_to(PROJECT)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(SCRIPT.read_bytes())
    write(path, hashes)
    write(root / 'metadata/teacher_protocol.json', {
        'selected_teacher': 'state_preserving_checkpoint_teacher_v3',
        'selected_teacher_run': 'travel_fifty_teacher_v3',
        'new_labels_not_v1_symlinks': True,
        'candidate_space': 'all source operations + checkpoint + STOP; checkpoint permits only STOP',
        'label_policy': 'source-first v2 preservation; then eligible current-state checkpoint; then STOP',
        'learner_input': ['information', 'operation'],
        'teacher_future_information_not_in_model_input': True,
        'baseline_reused_not_rerun': 'travel_fifty_validation_recovery',
        'test_design_note': 'Teacher repair previously inspected these test outcomes; exploratory comparison, not a new untouched holdout.',
        'runtime_scope_excluded': [excluded]})


def setup_shared_prefixes(root):
    baseline = PROJECT/'experiment/graph_risk/risk_model_training/state/executions/travel_fifty_validation_recovery'
    config = json.loads((root/'metadata/config.json').read_text())
    splits = json.loads((root/'metadata/splits.json').read_text())
    frozen = json.loads((baseline/'reports/frozen_selection.json').read_text())
    specs = {}
    for split in ('validation','test'):
        for number in splits[split]:
            oldepoch = 1 if split == 'validation' else frozen['epoch']
            oldarm = 'learned_operations' if split == 'validation' else 'unedited_graph'
            source = baseline/'evaluations'/split/f'epoch_{oldepoch}'/oldarm/f'question_{number}'
            records = [json.loads(x) for x in (source/'paid_records.jsonl').read_text().splitlines()]
            audits = [json.loads(x) for x in (source/'graph_operations.jsonl').read_text().splitlines()]
            selected = []
            for record,audit in zip(records,audits):
                if audit.get('graph') is not None: break
                if audit.get('edits'): raise ValueError('Initial user prefix must be unedited')
                selected.append((record,audit))
            if not selected: raise ValueError('No initial user prefix available')
            folder = root/'metadata/shared_prefixes'/split/f'question_{number}'
            folder.mkdir(parents=True)
            for name,rows in [('paid_records.jsonl',[r for r,a in selected]),('graph_operations.jsonl',[a for r,a in selected])]:
                (folder/name).write_text(''.join(compact(row)+'\n' for row in rows))
            spec = {'folder':str(folder),'sha256':{name:sha(folder/name) for name in ('paid_records.jsonl','graph_operations.jsonl')}}
            for epoch in range(1,config['training']['epochs']+1):
                specs[f'{split}/epoch_{epoch}/learned_operations/question_{number}'] = spec
    config['execution']['recovery_prefixes'] = specs
    write(root/'metadata/config.json',config)


def choose_v3(version, current, count, options, score):
    pairs = enumerate_operations(version, count, options)
    values = score([render_input(information(version,current),a) for a,_ in pairs])
    if len(values) != len(pairs) or any(not math.isfinite(v) for v in values):
        raise ValueError('Every legal operation requires a finite score')
    i = min(range(len(pairs)), key=lambda i: (-values[i], canonical(pairs[i][0])))
    action, after = pairs[i]
    if action['operation'] == CHECKPOINT:
        validate_checkpoint(version, after, count)
    audit = {'candidate_count':len(pairs),'all_candidates_scored':True,
             'scores':[{'operation':a,'predicted_reward':v} for (a,_),v in zip(pairs,values)],
             'chosen':action,'predicted_reward':values[i]}
    return action, after, audit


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
                turn, args, alignment = harness.reference_suffix(case, tape, native)
                future_users = [m['content'] for users in case['entry']['question'][turn:] for m in users if m.get('role') == 'user']
                required = teacher.constraints(version, args, case['plan']['turns'][turn:], future_users, config['oracle'])
                stats['stages'] += 1
                for step in range(config['operations']['max_edits_per_request'] + 2):
                    pairs = enumerate_operations(version, count, config['operations'])
                    chosen, after = teacher_choice(version, pairs, required)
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
                                    'graph_mode': config['graph_mode'], 'all_required_evidence_preserved': preserved(after, required)})
                    stats['decisions'] += 1
                    stats['candidates'] += len(pairs)
                    counts[f'{split}_decisions'] += 1
                    counts[f'{split}_candidates'] += len(pairs)
                    if chosen['operation'] == STOP:
                        break
                    if step == config['operations']['max_edits_per_request'] + 1:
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
              'operation_version': 'state_checkpoint_operations_v3', 'failure_penalty': penalty_spec,
              'new_model_calls': 0, 'oracle_performance_measured': False,
              'oracle_labels': 'Exact agreement with standard constrained teacher; not actual solver reward.',
              'source_scope': 'All observed identity stages, including failed identities; reference plan supplies teacher-only dependency witnesses.'}
    write(root / 'reports/prepared_data.json', result)
    write(root / 'metadata/manifest.json', {'task': 'risk_model_training', 'display_name': 'risk model training',
        'formal_task': True, 'status': 'prepared', 'effective_config': 'metadata/config.json',
        'outputs': {'dataset': 'reports/prepared_data.json', 'splits': 'metadata/splits.json'}})
    freeze(root)
    return result


def project_request(request, config, score, count):
    """Same visible graph/control protocol for learned and unedited graph arms."""
    from cs769.tasks.risk_graph_comparison.graph import response_items
    native = as_chat(request['input'])
    boundary = max(i for i, m in enumerate(native) if m.get('role') == 'user')
    if boundary == 0:
        return deepcopy(request), {'edits': [], 'graph': None, 'current_turn_exact': True}
    prefix, current = native[:boundary], native[boundary:]
    version = build_version(prefix, config['graph_mode'], count, user_layout='single_copy_v1')
    original_hash = version['graph_sha256']
    check_graph(version, count)
    edits = []
    if score is not None:
        for step in range(config['operations']['max_edits_per_request'] + 2):
            action, after, audit = choose_v3(version, current, count, config['operations'], score)
            edits.append(audit)
            if action['operation'] == STOP:
                break
            if step == config['operations']['max_edits_per_request'] + 1:
                raise PolicyFailure('Learned policy exceeded edit bound; do not silently override argmax')
            version = after
        else:
            raise ValueError('No STOP from learned policy')
    if not version.get('state_checkpoint'):
        check_graph(version, count)
    delivered = [{'role': 'user', 'content': version['memory_text']}] + deepcopy(current)
    assert delivered[1:] == current
    outgoing = deepcopy(request)
    outgoing['input'] = response_items(delivered)
    return outgoing, {'edits': edits, 'original_graph_sha256': original_hash,
                      'graph': version, 'current_turn_exact': True, 'graph_mode': config['graph_mode']}


def evaluate_split(root, model, split, epoch, authorize_api):
    if not authorize_api:
        raise ValueError('Actual solver validation/test requires --authorize-api; no simulated checkpoint selection')
    config = json.loads((root / 'metadata/config.json').read_text())
    splits = json.loads((root / 'metadata/splits.json').read_text())
    penalty = json.loads((root / 'metadata/failure_penalty.json').read_text())['failure_tokens']
    arms = ['learned_operations'] if split == 'validation' else config['execution']['test_arms']
    outputs = {}
    for arm in arms:
        outcomes = []
        for number in splits[split]:
            folder = root / 'evaluations' / split / f'epoch_{epoch}' / arm / f'question_{number}'
            if folder.exists():
                saved = json.loads((folder / 'summary.json').read_text())
                if saved.get('status') != 'complete':
                    raise ValueError('Previous attempt incomplete; preserve it, do not automatically retry')
                outcomes.append(saved)
                continue
            log = root / 'logs' / f'{split}_epoch_{epoch}_{arm}_{number}.log'
            log.parent.mkdir(exist_ok=True)
            command = [str(PROJECT / '.conda/readable/bin/python'), '-B',
                       str(PROJECT / 'scripts/state_checkpoint_training.py'), '_rollout',
                       '--root', str(root), '--split', split, '--epoch', str(epoch),
                       '--number', str(number), '--arm', arm, '--rpc', '--authorize-api']
            with log.open('x') as stderr:
                process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                           stderr=stderr, text=True, bufsize=1, cwd=PROJECT)
                result = None
                try:
                    for line in process.stdout:
                        message = json.loads(line)
                        if message['event'] == 'score':
                            before = model.inference_tokens
                            values = model.score(message['texts'])
                            reply = {'scores': values, 'input_tokens': model.inference_tokens - before}
                            process.stdin.write(json.dumps(reply) + '\n')
                            process.stdin.flush()
                        elif message['event'] == 'result':
                            result = message['result']
                        else:
                            raise ValueError('Unknown rollout/scorer RPC event')
                    process.wait()
                    if process.returncode or result is None:
                        raise RuntimeError(f'Rollout worker failed; see {log}')
                except BaseException:
                    process.terminate()
                    process.wait(timeout=30)
                    raise
            outcomes.append(result)
            write(root / 'reports' / f'{split}_epoch_{epoch}_{arm}_progress.json',
                  {'done': len(outcomes), 'total': len(splits[split]), 'last': result})
            if result['status'] != 'complete':
                raise RuntimeError('Infrastructure/incomplete rollout stops evaluation; not a zero-token failure')
        outputs[arm] = {'metrics': summarize(outcomes, split, penalty, splits[split]), 'outcomes': outcomes}
    write(root / 'reports' / f'{split}_epoch_{epoch}.json', outputs)
    return outputs



def parity(root):
    """Teacher labels drive the ACTUAL learner projector, without teacher lookup in it."""
    from cs769.datasets.graph_risk.operation_training import load_decisions
    from .state_checkpoint_evaluation import Projector
    config = json.loads((root/'metadata/config.json').read_text())
    cases = json.loads((root/'metadata/cases.json').read_text())
    stages = 0
    mark(root,'checking_teacher_learner_parity')
    for split in ('train','validation','test'):
        grouped = {}
        for row in load_decisions(root,split):
            key = row['id'].rsplit('/edit_',1)[0]
            grouped.setdefault(key,[]).append(row)
        for case in cases:
            if case['number'] not in json.loads((root/'metadata/splits.json').read_text())[split]: continue
            tape = json.loads((Path(case['identity_folder'])/'driver_api.json').read_text())
            projector = Projector(case)
            for index,record in enumerate(tape):
                key = f"{case['number']}/request_{index}"
                if key not in grouped: continue
                rows = grouped[key]
                cursor = [0]
                def score(texts):
                    row = rows[cursor[0]]
                    expected = [render_input(row['information'],c['operation']) for c in row['candidates']]
                    if texts != expected: raise ValueError('Training/online candidate or input mismatch')
                    cursor[0] += 1
                    return [c['reward'] for c in row['candidates']]
                actual, audit = project_request(record['request'],config,score,_count)
                expected, oracle_audit = projector(record['request'],config,None,_count)
                if actual != expected or cursor[0] != len(rows):
                    raise ValueError('Teacher/learner operation execution mismatch')
                if [a['chosen'] for a in audit['edits']] != [a['chosen'] for a in oracle_audit['edits']]:
                    raise ValueError('Teacher operation trajectory differs from labels')
                stages += 1
                write(root/'reports/parity_progress.json',{'stages_done':stages,'split':split,'last_family':case['number']})
    result = {'passed':True,'stages':stages,'all_candidates_all_steps_exact':True,
              'teacher_actual_projector_matches_labels_and_learner_executor':True,'new_solver_calls':0}
    write(root/'reports/v3_training_execution_parity.json',result)
    return result


def reuse_baseline(root, epoch):
    baseline = PROJECT/'experiment/graph_risk/risk_model_training/state/executions/travel_fifty_validation_recovery'
    frozen = json.loads((baseline/'reports/frozen_selection.json').read_text())
    numbers = json.loads((root/'metadata/splits.json').read_text())['test']
    oldconfig = json.loads((baseline/'metadata/config.json').read_text())
    config = json.loads((root/'metadata/config.json').read_text())
    for key in ('solver','sampling','max_requests'):
        if config['execution'][key] != oldconfig['execution'][key]: raise ValueError('Baseline protocol differs')
    provenance = {}
    for number in numbers:
        source = baseline/'evaluations/test'/f"epoch_{frozen['epoch']}"/'unedited_graph'/f'question_{number}'
        target = root/'evaluations/test'/f'epoch_{epoch}'/'unedited_graph'/f'question_{number}'
        target.parent.mkdir(parents=True,exist_ok=True)
        if target.exists(): raise FileExistsError(target)
        summary = json.loads((source/'summary.json').read_text())
        if summary['status'] != 'complete': raise ValueError('Incomplete baseline')
        target.symlink_to(source, target_is_directory=True)
        provenance[str(number)] = {'source':str(source),'summary_sha256':sha(source/'summary.json')}
    write(root/'reports/reused_baseline.json',provenance)


def comparison_report(root):
    path = root/'reports/final_comparison.json'
    comparison = json.loads(path.read_text())
    source = PROJECT/'experiment/graph_risk/risk_model_training/state/executions/travel_fifty_teacher_v3/reports/teacher_test_complete.json'
    teacher_report = json.loads(source.read_text())
    if comparison['test_numbers'] != teacher_report['test_numbers']:
        raise ValueError('Teacher comparison has different test cases')
    for name, target in [('learned_operations','previous_v1_risk'),('constrained_oracle','selected_v3_teacher')]:
        row = deepcopy(next(r for r in teacher_report['rows'] if r['arm'] == name))
        row['arm'] = target
        comparison['rows'].append(row)
    comparison['teacher_comparison_source'] = {'path':str(source),'sha256':sha(source)}
    comparison['test_design_note'] = 'Same fixed test set; teacher repair previously inspected test outcomes. Exploratory comparison, not a new independent holdout.'
    write(path,comparison)
    lines = ['# risk model training：v3 state teacher 重训结果','',
             '验证选择checkpoint；测试失败计实际token。原图、旧risk和teacher复用已完成结果。','',
             '| 方法 | 通过率 | 累计token | 平均token |','|---|---:|---:|---:|']
    for row in comparison['rows']:
        lines.append(f"| {row['arm']} | {row['pass_rate']:.0%} | {row['actual_total_tokens']:,} | {row['actual_mean_tokens']:,.1f} |")
    lines += ['',comparison['identity_protocol_note'],comparison['test_design_note']]
    (root/'reports/final_report.md').write_text('\n'.join(lines)+'\n')


def pipeline(root, authorize_api):
    from . import training
    verify(root)
    if not (root/'reports/v3_training_execution_parity.json').exists():
        raise ValueError('Run parity in the BFCL environment before GPU training')
    training.evaluate_split = evaluate_split
    training.precheck(root)
    # Release the precheck model before constructing a fresh training model.
    import gc
    import torch
    gc.collect(); torch.cuda.empty_cache()
    selected = training.train(root,authorize_api)
    gc.collect(); torch.cuda.empty_cache()
    reuse_baseline(root,selected['epoch'])
    result = training.test(root,authorize_api)
    comparison_report(root)
    from cs769.runtime.execution.budget import PersistentBudget
    config = json.loads((root/'metadata/config.json').read_text())
    budget = PersistentBudget(root/'metadata/live_budget.json',config['execution']['budget_usd'],config['execution']['rates'])
    with budget.locked() as ledger:
        ledger['not_after_unix'] = time.time()
        ledger['closed_reason'] = 'Authorized v3 retraining, validation and test completed.'
        write(root/'reports/financial_complete.json', {
            'ledger_closed':True, 'requests':len(ledger['requests']),
            'actual_usd':sum(r.get('actual_usd',0) for r in ledger['requests'].values()),
            'uncertain':sum(r['status'] != 'settled' for r in ledger['requests'].values())})
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode',choices=['prepare','parity','pipeline','_rollout'])
    parser.add_argument('--root',type=Path,default=DEFAULT_ROOT)
    parser.add_argument('--config',type=Path)
    parser.add_argument('--split'); parser.add_argument('--epoch',type=int)
    parser.add_argument('--number',type=int); parser.add_argument('--arm')
    parser.add_argument('--rpc',action='store_true'); parser.add_argument('--authorize-api',action='store_true')
    args = parser.parse_args(); root = args.root.resolve()
    if args.mode == 'prepare':
        result = prepare(validate_config(json.loads(args.config.read_text())),root)
    elif args.mode == 'parity':
        verify(root); result = parity(root)
    elif args.mode == '_rollout':
        if not args.authorize_api: raise ValueError('Missing API authorization')
        verify(root)
        from . import solver_execution
        solver_execution.project_request = project_request
        solver_execution.worker(root,args.split,args.epoch,args.number,args.arm,args.rpc)
        return
    else:
        try: result = pipeline(root,args.authorize_api)
        except BaseException as error:
            mark(root,'stopped',error=type(error).__name__+': '+str(error))
            raise
    print(json.dumps(result,ensure_ascii=False),flush=True)
