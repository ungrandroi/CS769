"""Actual evaluation of the frozen constrained teacher, without repairing it."""
import argparse
from collections import defaultdict
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import time
from unittest.mock import patch

from cs769.datasets.graph_risk import sha, write
from cs769.models.pilot_edits import as_chat, build_version
from cs769.models.graph_memory.operation_space import (
    STOP, canonical, enumerate_legal, information, render_input)
from cs769.tasks.offline_simulation.common import PROJECT, encoder, usage, content_count
from . import freeze_code, verify, mark
from .oracle import constraints, choose
from .solver_execution import project_request as base_project_request

SOURCE = PROJECT / 'experiment/graph_risk/risk_model_training/state/executions/travel_fifty_validation_recovery'
ROOT = SOURCE.with_name('travel_fifty_teacher_test')
SCRIPT = PROJECT / 'scripts/state_teacher_evaluation.py'


def call_key(call):
    if 'function' in call:
        call = call['function']
    args = call.get('arguments', {})
    return call['name'], json.loads(args) if isinstance(args, str) else args


def reference_suffix(case, tape, native):
    """Align recorded lookahead by user turn and completed within-turn calls.

On the recorded trajectory this returns exactly the training teacher's suffix.
If live calls diverge, retain every reference argument from the first mismatch;
never guess unseen live returns or substitute a new answer/control plan.
"""
    boundary = max(i for i, m in enumerate(native) if m.get('role') == 'user')
    text = native[boundary]['content']
    matches = [i for i, messages in enumerate(case['entry']['question'])
               if any(m.get('role') == 'user' and m['content'] == text for m in messages)]
    if len(matches) != 1:
        raise ValueError('Oracle user turn must align uniquely to frozen question')
    turn = matches[0]
    current = [call_key(c) for m in native[boundary:] for c in m.get('tool_calls', [])]
    reference = [call_key(c) for row in tape if row['turn'] == turn
                 for c in row['response']['output'] if c.get('type') == 'function_call']
    later = [call_key(c) for row in tape if row['turn'] > turn
             for c in row['response']['output'] if c.get('type') == 'function_call']
    common = 0
    for actual, historical in zip(current, reference):
        if actual != historical:
            break
        common += 1
    remaining = reference[common:] + later
    audit = {'user_turn_zero_based': turn, 'completed_current_calls': len(current),
             'matched_reference_prefix_calls': common,
             'exact_completed_prefix': common == len(current),
             'divergence_rule': 'Keep reference argument witnesses from first mismatch; no future live returns.'}
    return turn, [args for _, args in remaining], audit


class TeacherProjector:
    def __init__(self, case):
        self.case = case
        self.tape = json.loads((Path(case['identity_folder']) / 'driver_api.json').read_text())

    def __call__(self, request, config, unused_score, count):
        native = as_chat(request['input'])
        boundary = max(i for i, m in enumerate(native) if m.get('role') == 'user')
        if boundary == 0:
            return base_project_request(request, config, None, count)
        started = time.monotonic()
        prefix, current = native[:boundary], native[boundary:]
        shadow = build_version(prefix, config['graph_mode'], count, user_layout='single_copy_v1')
        turn, args, alignment = reference_suffix(self.case, self.tape, native)
        future_users = [m['content'] for messages in self.case['entry']['question'][turn:]
                        for m in messages if m.get('role') == 'user']
        required = constraints(shadow, args, self.case['plan']['turns'][turn:], future_users, config['oracle'])

        def oracle_scores(texts):
            nonlocal shadow
            pairs = enumerate_legal(shadow, count, config['operations'])
            expected = [render_input(information(shadow, current), action) for action, _ in pairs]
            if texts != expected:
                raise ValueError('Teacher and learner candidate/input representations differ')
            chosen, after = choose(shadow, pairs, required)
            target = canonical(chosen)
            values = [1. if canonical(action) == target else 0. for action, _ in pairs]
            shadow = after
            return values

        outgoing, audit = base_project_request(request, config, oracle_scores, count)
        audit.update(selector='frozen_constrained_teacher', score_meaning='Exact teacher choice, not a model prediction',
                     teacher_required=required, reference_alignment=alignment,
                     teacher_seconds=time.monotonic() - started)
        return outgoing, audit


def prepare(root):
    verify(SOURCE)
    if root.exists():
        raise FileExistsError('Preserve previous oracle attempt; no automatic repeat')
    root.mkdir(parents=True)
    for name in ['metadata', 'reports', 'logs', 'artifacts']:
        (root / name).mkdir()
    for name in ['splits.json', 'cases.json', 'failure_penalty.json', 'historical_sources.json']:
        shutil.copy2(SOURCE / 'metadata' / name, root / 'metadata' / name)
    for name in ['prepared_data.json', 'frozen_selection.json', 'final_comparison.json', 'historical_test_references.json']:
        destination = name if name in ['prepared_data.json', 'frozen_selection.json'] else 'reference_' + name
        shutil.copy2(SOURCE / 'reports' / name, root / 'reports' / destination)
    (root / 'artifacts/checkpoints').symlink_to(SOURCE / 'artifacts/checkpoints', target_is_directory=True)
    (root / 'data').symlink_to(SOURCE / 'data', target_is_directory=True)
    config = json.loads((SOURCE / 'metadata/config.json').read_text())
    config['execution'].pop('recovery_prefixes', None)
    write(root / 'metadata/config.json', config)
    write(root / 'metadata/manifest.json', {'task': 'risk_model_training', 'formal_task': True,
        'arm': 'constrained_oracle', 'status': 'prepared', 'source_run': str(SOURCE),
        'scope': 'Same ten travel test families; one fresh constrained-teacher rollout each.'})
    write(root / 'metadata/teacher_protocol.json', {
        'teacher_changed': False, 'same_grammar_and_executor': True,
        'lookahead': 'Frozen historical identity arguments, reference observed bindings and future user requests; teacher only.',
        'live_alignment': 'User turn plus exact completed-call prefix; keep remaining reference witnesses after divergence.',
        'known_teacher_completion_state_gap_preserved': True, 'solver_action_plan_injected': False,
        'new_budget_usd': config['execution']['budget_usd'], 'old_ledgers_reopened': False,
        'selection_or_training_performed': False})
    freeze_code(root)
    support = [SCRIPT, PROJECT / 'tests/product/test_teacher_evaluation.py']
    for path in support:
        dest = root / 'metadata/source_code' / path.relative_to(PROJECT)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
    write(root / 'metadata/support_sources.json', {str(p.relative_to(PROJECT)): sha(p) for p in support})


def check(root):
    config = verify(root)
    support = json.loads((root / 'metadata/support_sources.json').read_text())
    if any(sha(PROJECT / name) != expected for name, expected in support.items()):
        raise ValueError('Frozen oracle evaluation support changed')
    return config


def precheck(root):
    config = check(root)
    numbers = json.loads((root / 'metadata/splits.json').read_text())['test']
    cases = json.loads((root / 'metadata/cases.json').read_text())
    saved = defaultdict(list)
    for line in (root / 'data/test.jsonl').read_text().splitlines():
        row = json.loads(line)
        stage, _ = row['id'].rsplit('/edit_', 1)
        saved[stage].append(row)
    enc = encoder()
    count = lambda text: len(enc.encode(text, disallowed_special=()))
    stats = []
    for number in numbers:
        case = next(c for c in cases if c['number'] == number)
        projector = TeacherProjector(case)
        estimated = baseline = stages = decisions = 0
        for index, row in enumerate(projector.tape):
            outgoing, audit = projector(row['request'], config, None, count)
            stage = f'{number}/request_{index}'
            expected = saved.get(stage, [])
            if [canonical(e['chosen']) for e in audit['edits']] != [canonical(e['oracle_operation']) for e in expected]:
                raise ValueError(f'Live teacher adapter does not reproduce frozen labels: {stage}')
            if audit['edits']:
                assert audit['edits'][-1]['chosen']['operation'] == STOP
                assert audit['reference_alignment']['exact_completed_prefix']
                stages += 1
            decisions += len(audit['edits'])
            u = usage([row])[0]
            native = as_chat(row['request']['input'])
            delivered = as_chat(outgoing['input'])
            estimated += u['total_tokens'] + content_count(delivered, enc) - content_count(native, enc)
            if audit.get('graph'):
                original = build_version(native[:max(i for i,m in enumerate(native) if m.get('role') == 'user')],
                                         config['graph_mode'], count, user_layout='single_copy_v1')
                baseline += u['total_tokens'] + original['memory_tokens'] - audit['graph']['memory_tokens'] + content_count(delivered, enc) - content_count(native, enc)
            else:
                baseline += u['total_tokens']
        stats.append({'number': number, 'stages': stages, 'decisions': decisions,
                      'teacher_same_path_tokens_estimate': estimated, 'unedited_same_path_tokens_estimate': baseline})
        write(root / 'reports/precheck_progress.json', {'done': len(stats), 'total': len(numbers), 'last': stats[-1]})
        print(json.dumps({'stage': 'precheck', **stats[-1]}), flush=True)
    report = {'passed': True, 'frozen_teacher_labels_exactly_reproduced': True,
              'solver_api_calls': 0, 'rows': stats, 'forecast_not_actual_performance': True,
              'all_test_cases_retained_even_if_no_predicted_saving': True}
    write(root / 'reports/oracle_precheck.json', report)
    mark(root, 'prechecked')
    return report


def one(root, number, authorized):
    if not authorized:
        raise ValueError('Actual teacher evaluation requires --authorize-api')
    check(root)
    cases = json.loads((root / 'metadata/cases.json').read_text())
    case = next(c for c in cases if c['number'] == number)
    epoch = json.loads((root / 'reports/frozen_selection.json').read_text())['epoch']
    from . import solver_execution
    with patch.object(rollout, 'project_request', TeacherProjector(case)):
        return solver_execution.worker(root, 'test', epoch, number, 'constrained_oracle')


def run(root, authorized):
    if not authorized:
        raise ValueError('Actual teacher evaluation requires --authorize-api')
    config = check(root)
    if not (root / 'reports/oracle_precheck.json').exists():
        precheck(root)
    numbers = json.loads((root / 'metadata/splits.json').read_text())['test']
    epoch = json.loads((root / 'reports/frozen_selection.json').read_text())['epoch']
    outcomes = []
    mark(root, 'testing_constrained_oracle')
    for number in numbers:
        folder = root / f'evaluations/test/epoch_{epoch}/constrained_oracle/question_{number}'
        if folder.exists():
            saved = json.loads((folder / 'summary.json').read_text())
            if saved.get('status') != 'complete':
                raise ValueError('Preserve incomplete attempt; no automatic retry')
        else:
            log = root / 'logs' / f'question_{number}.log'
            with log.open('x') as output:
                result = subprocess.run([str(PROJECT / '.conda/readable/bin/python'), '-u', '-B', str(SCRIPT),
                    '_worker', '--root', str(root), '--number', str(number), '--authorize-api'],
                    cwd=PROJECT, stdout=output, stderr=subprocess.STDOUT)
            if result.returncode or not (folder / 'summary.json').exists():
                raise RuntimeError(f'Oracle worker failed; see {log}')
            saved = json.loads((folder / 'summary.json').read_text())
        outcomes.append(saved)
        write(root / 'reports/progress.json', {'done': len(outcomes), 'total': len(numbers),
              'passed_so_far': sum(bool(r.get('passed')) for r in outcomes), 'last': saved})
        print(json.dumps({'stage': 'teacher_test', 'done': len(outcomes), 'result': saved}), flush=True)
        if saved['status'] != 'complete':
            mark(root, 'interrupted')
            raise RuntimeError('Incomplete teacher rollout; not a zero-token failure')
    from .metrics import summarize
    metrics = summarize(outcomes, 'test', None, numbers)
    reference = json.loads((root / 'reports/reference_final_comparison.json').read_text())
    rows = reference['rows'] + [dict(arm='constrained_oracle', **metrics)]
    report = {'test_numbers': numbers, 'rows': rows, 'teacher_outcomes': outcomes,
              'teacher_rules_changed': False, 'failed_tokens_penalized': False,
              'historical_protocol_note': reference['identity_protocol_note']}
    # Recompute every paid usage total independently before declaring completion.
    for outcome in outcomes:
        folder = root / f'evaluations/test/epoch_{epoch}/constrained_oracle/question_{outcome["number"]}'
        records = [json.loads(s) for s in (folder / 'paid_records.jsonl').read_text().splitlines()]
        if sum(u['total_tokens'] for u in usage(records)) != outcome['total_tokens']:
            raise ValueError('Actual teacher token accounting mismatch')
    check(root)
    write(root / 'reports/teacher_test_complete.json', report)
    lines = ['# 受限 state graph oracle：真实测试', '',
        '相同旅行10题、GPT-4.1单工具协议；冻结现有teacher，无语义修复。失败按真实token统计。', '',
        '| 方法 | 正确率 | 实际累计token | 平均token |', '|---|---:|---:|---:|']
    for row in rows:
        lines.append(f"| {row['arm']} | {row['pass_rate']:.0%} | {row['actual_total_tokens']:,} | {row['actual_mean_tokens']:,.1f} |")
    lines += ['', '历史identity协议不同，仅作参考。新oracle只通过既有operation修改观察图，未来依赖不进入solver；不注入动作计划或未来工具返回。', '',
        '| 题号 | oracle正确 | 实际token |', '|---|---:|---:|']
    for outcome in outcomes:
        lines.append(f"| {outcome['number']} | {int(outcome['passed'])} | {outcome['total_tokens']:,} |")
    (root / 'reports/report.md').write_text('\n'.join(lines) + '\n')
    from cs769.runtime.execution.budget import PersistentBudget
    budget = PersistentBudget(root / 'metadata/live_budget.json', config['execution']['budget_usd'], config['execution']['rates'])
    with budget.locked() as ledger:
        ledger['not_after_unix'] = time.time()
        ledger['closed_reason'] = 'Authorized ten-case constrained teacher test completed.'
        costs = {'responses': len(ledger['requests']), 'actual_usd': sum(x.get('actual_usd',0) for x in ledger['requests'].values()),
                 'uncertain': sum(x['status'] != 'settled' for x in ledger['requests'].values()), 'ledger_closed': True}
    write(root / 'reports/costs.json', costs)
    mark(root, 'complete')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['prepare', 'precheck', 'run', '_worker', 'status'])
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--number', type=int)
    parser.add_argument('--authorize-api', action='store_true')
    args = parser.parse_args()
    root = args.root.resolve()
    if args.mode == 'prepare':
        result = prepare(root)
    elif args.mode == 'precheck':
        result = precheck(root)
    elif args.mode == '_worker':
        result = one(root, args.number, args.authorize_api)
    elif args.mode == 'run':
        result = run(root, args.authorize_api)
    else:
        result = {name: json.loads((root / path).read_text()) if (root / path).exists() else None
                  for name, path in [('manifest', 'metadata/manifest.json'), ('precheck', 'reports/precheck_progress.json'),
                                      ('progress', 'reports/progress.json'), ('result', 'reports/teacher_test_complete.json')]}
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
