"""One-case, offline state-constrained oracle alongside native and free oracle.

Fixed historical actions/outputs are assumptions, never new solver observations.
No model transport is called. Network is disabled at entry.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path

from cs769.tasks.offline_simulation.common import (PROJECT, STUDY, read, write, sha,
    disable_network, encoder, content_count, usage)
from cs769.models.pilot_edits import as_chat, build_version, compact
from cs769.models.graph_memory.state_oracle import reduce, validate, preserves

DEFAULT = PROJECT / 'experiment/function_calling/graph_mode_oracle/state/executions/question_191_offline'


def future_arguments(tape, start):
    result = []
    def leaves(value):
        if isinstance(value, dict):
            for child in value.values():
                yield from leaves(child)
        elif isinstance(value, list):
            for child in value:
                yield from leaves(child)
        elif isinstance(value, (str, int, float)) and not isinstance(value, bool):
            yield value
    for record in tape[start:]:
        for item in record['response']['output']:
            if item.get('type') == 'function_call':
                result.extend(leaves(json.loads(item['arguments'])))
    return result


def dependencies(prefix, tape, start):
    """Oracle access to future action arguments; values still come from seen receipts.

Bounded to top-level scalar dependencies. It does not certify arbitrary tasks,
natural-language answer requirements, conditions, or aggregate dependencies.
"""
    future = future_arguments(tape, start)
    users = '\n'.join(str(m.get('content', '')) for m in prefix if m.get('role') == 'user')
    required = []
    for message in prefix:
        if message.get('role') != 'tool':
            continue
        try:
            value = json.loads(message['content'])
        except (ValueError, TypeError):
            continue
        if not isinstance(value, dict):
            continue
        for key, val in value.items():
            if isinstance(val, bool) or not isinstance(val, (str, int, float)) or str(val) in users:
                continue
            if any(type(val) is type(arg) and val == arg for arg in future):
                required.append({'call_id': message['tool_call_id'], 'field': key, 'value': val})
    return required


def replay_identity(tape, config, number):
    from cs769.runtime.config import ExperimentConfig
    from cs769.runtime.execution.replay import ReplayTransport
    from cs769.runtime.files import counter
    from cs769.tasks.function_calling import BFCLRunner, official_score
    transport = ReplayTransport(tape)
    got = BFCLRunner(ExperimentConfig.from_dict(config), counter('o200k_base')).run(
        f'multi_turn_long_context_{number}', 'multi_turn_long_context', transport)
    transport.finish()
    score = official_score(f'multi_turn_long_context_{number}', 'multi_turn_long_context',
                           got['result'], model='gpt-4.1')
    return {'official_score': score, 'requests_matched': len(transport.checked),
            'local_tools_reexecuted': True, 'new_model_calls': 0,
            'meaning': 'Original actions replayed only; no compressed-context model inference.'}


def run(root, number=191):
    disable_network()
    from cs769.runtime.execution.bootstrap import ensure_bfcl
    ensure_bfcl()
    source = STUDY / 'artifacts' / f'question_{number}'
    identity, upper = source / 'identity', source / 'receipt_grounded_answers'
    # Require a complete, actual free-oracle case rather than guessing an arm.
    for folder in (identity, upper):
        if read(folder / 'manifest.json')['status'] != 'complete':
            raise ValueError('Historical comparison must be complete')
    if root.exists():
        raise FileExistsError('Preserve existing simulation; choose a new output directory')
    tape = read(identity / 'driver_api.json')
    enc = encoder()
    count = lambda text: len(enc.encode(text, disallowed_special=()))
    source_files = [identity / 'driver_api.json', identity / 'manifest.json',
                    identity / 'effective_config.json', upper / 'manifest.json', upper / 'score.json']
    frozen = {str(p.relative_to(PROJECT)): sha(p) for p in source_files}
    root.mkdir(parents=True)
    write(root / 'metadata/manifest.json', {'task': 'graph_mode_oracle',
        'execution_name': root.name, 'status': 'running', 'effective_config': 'metadata/protocol.json'})
    write(root / 'metadata/sources.json', frozen)
    own_files = [Path(__file__), PROJECT / 'models/graph_memory/state_oracle.py',
                 PROJECT / 'models/graph_memory/pilot_edits.py', PROJECT / 'models/graph_memory/builders.py',
                 PROJECT / 'models/graphs/mixed_domains/mixed_state_graph.py',
                 PROJECT / 'models/graphs/mixed_domains/mixed_graph.py']
    for path in own_files:
        dest = root / 'metadata/source_code' / path.relative_to(PROJECT)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(path.read_bytes())
    write(root / 'metadata/runtime_sources.json', {str(p.relative_to(PROJECT)): sha(p) for p in own_files})
    write(root / 'metadata/protocol.json', {
        'number': number, 'mode': 'offline_fixed_identity_action_path', 'new_model_calls': 0,
        'graph': 'existing mixed-state-transition-1, v1-compact, single_copy_v1',
        'baseline': 'Every request replaces completed prior user turns with unedited state graph; current turn native.',
        'oracle': 'Same placement/schema/renderer; source-backed greedy deletion and field projection, future action argument liveness.',
        'operations': ['delete_interaction_and_rebuild_derived_graph',
                       'delete_assistant_statement_and_rebuild_derived_graph',
                       'project_result_field_and_rebuild_state_graph'],
        'existing_state_delta_vocabulary': ['set', 'remove', 'append'],
        'operation_note': 'State deltas encode changes, not arbitrary editing permissions. No invented facts or schema modifications. Add/rewrite not needed for this candidate.',
        'oracle_future_access': 'Future recorded tool arguments guide retention; future returns are never inserted.',
        'search': 'Greedy candidate, not exhaustive optimum or mathematical upper bound.',
        'token_estimator': 'Per-request historical API input + content_count(new)-content_count(original); historical output unchanged. All cached tokens counted.',
        'pass_rate': 'Historical pass for identity/free oracle; compressed-state solver pass rate unmeasured. Local fixed-action replay and dependency checks reported separately.'})
    replay = replay_identity(tape, read(identity / 'effective_config.json'), number)
    if not replay['official_score']['passed']:
        raise ValueError('Chosen historical identity action path does not pass locally')
    write(root / 'reports/local_replay.json', replay)
    rows, baseline_total, oracle_total = [], 0, 0
    for index, record in enumerate(tape):
        native = as_chat(record['request']['input'])
        boundary = max(i for i, m in enumerate(native) if m.get('role') == 'user')
        prefix, tail = native[:boundary], native[boundary:]
        required = dependencies(prefix, tape, index)
        original_version = candidate = None
        steps = []
        if prefix:
            original_version = build_version(prefix, 'state', count, user_layout='single_copy_v1')
            validate(original_version, count)
            candidate, steps = reduce(original_version, required, count)
            if not preserves(candidate, required):
                raise AssertionError('Dependency lost')
            plain = [{'role': 'user', 'content': original_version['memory_text']}] + deepcopy(tail)
            edited = [{'role': 'user', 'content': candidate['memory_text']}] + deepcopy(tail)
            assert plain[1:] == edited[1:] == tail
            assert candidate['seen_user_requests'] == original_version['seen_user_requests']
            write(root / 'artifacts' / f'request_{index:02d}_state.json', original_version)
            write(root / 'artifacts' / f'request_{index:02d}_state_oracle.json', candidate)
        else:
            plain, edited = deepcopy(native), deepcopy(native)
        u = usage([record])[0]
        original_count = content_count(native, enc)
        base_input = u['input_tokens'] + content_count(plain, enc) - original_count
        oracle_input = u['input_tokens'] + content_count(edited, enc) - original_count
        if min(base_input, oracle_input) < 0:
            raise ValueError('Invalid input estimate')
        baseline_total += base_input + u['output_tokens']
        oracle_total += oracle_input + u['output_tokens']
        row = {'request': index + 1, 'turn': record['turn'] + 1,
               'identity_input_tokens_actual': u['input_tokens'], 'state_input_tokens_estimated': base_input,
               'state_oracle_input_tokens_estimated': oracle_input, 'fixed_output_tokens': u['output_tokens'],
               'required_observed_dependencies': required, 'operations': steps,
               'state_graph_valid': True, 'current_turn_exact': True,
               'prior_user_text_exact': True, 'argument_evidence_preserved': True}
        rows.append(row)
        write(root / 'artifacts' / f'request_{index:02d}_delivery.json',
              {'state_input': plain, 'state_oracle_input': edited, 'audit': row})
    original_total = sum(r['total_tokens'] for r in usage(tape))
    upper_manifest = read(upper / 'manifest.json')
    upper_tokens = upper_manifest['usage']['total_tokens']
    comparison = [
        {'method': 'identity', 'tokens': original_total, 'token_kind': 'historical_actual',
         'solver_pass': read(identity / 'score.json')['passed'], 'solver_trials': 1},
        {'method': 'state_graph', 'tokens': baseline_total, 'token_kind': 'fixed_path_estimate',
         'solver_pass': None, 'solver_trials': 0},
        {'method': 'state_graph_oracle', 'tokens': oracle_total, 'token_kind': 'fixed_path_estimate',
         'solver_pass': None, 'solver_trials': 0},
        {'method': 'free_upper_oracle', 'tokens': upper_tokens, 'token_kind': 'historical_actual',
         'solver_pass': read(upper / 'score.json')['passed'], 'solver_trials': 1}]
    for row in comparison:
        row['saving_vs_identity_pct'] = 100 * (1 - row['tokens'] / original_total)
    summary = {'question': number, 'solver': 'gpt-4.1-2025-04-14', 'comparison': comparison,
               'state_oracle_saving_vs_state_pct': 100 * (1 - oracle_total / baseline_total),
               'requests': len(tape), 'new_model_calls': 0, 'api_cost_usd': 0,
               'local_fixed_action_replay_passed': replay['official_score']['passed'],
               'all_dependencies_preserved': all(r['argument_evidence_preserved'] for r in rows),
               'all_graphs_valid': all(r['state_graph_valid'] for r in rows),
               'limits': ['State variants have no new solver pass-rate observation.',
                          'Only top-level scalar tool-argument dependencies checked; not general task safety.',
                          'Same historical action/output path assumed; no new natural-language answer validation.',
                          'Historical state builder leaves unrecognized travel semantics unknown.',
                          'Free oracle includes separate action control; descriptive reference, not pure memory ablation.',
                          'Greedy state oracle is a feasible candidate, not guaranteed optimal.']}
    if any(sha(PROJECT / path) != value for path, value in frozen.items()):
        raise AssertionError('Historical inputs changed')
    write(root / 'reports/final_audit.json', {
        'historical_sources_unchanged': True,
        'state_builder_and_schema_unchanged': True,
        'requests_checked': len(rows), 'all_graphs_valid': summary['all_graphs_valid'],
        'all_current_turns_exact': all(r['current_turn_exact'] for r in rows),
        'all_prior_user_text_exact': all(r['prior_user_text_exact'] for r in rows),
        'all_required_scalar_arguments_preserved': summary['all_dependencies_preserved'],
        'original_requests_exactly_replayed': replay['requests_matched'],
        'local_original_action_path_official_pass': replay['official_score']['passed'],
        'new_solver_calls': 0, 'new_solver_pass_rate_measured': False,
        'global_optimality_claimed': False})
    write(root / 'reports/summary.json', summary)
    write(root / 'reports/requests.json', rows)
    lines = ['# 单题 state graph 受限 oracle：离线模拟', '',
             f'题目：multi_turn_long_context_{number}。GPT-4.1 历史轨迹；新增模型调用0、API费用0。', '',
             '| 方法 | 累计 token | 相对 identity 节省 | token 性质 | 模型官方通过 |',
             '|---|---:|---:|---|---|']
    for row in comparison:
        passed = '1/1（历史实测）' if row['solver_pass'] else '未实测'
        lines.append(f"| {row['method']} | {row['tokens']:,} | {row['saving_vs_identity_pct']:.2f}% | {row['token_kind']} | {passed} |")
    lines += ['', f'受限 oracle 相对未编辑 state graph 预计减少 {summary["state_oracle_saving_vs_state_pct"]:.2f}%。',
              '本地按原动作重新执行工具并通过官方评分（1/1）；这不是两种 state 上下文的新模型通过率。', '',
              '## 图约束与操作', '',
              '两种 state 均在每次请求重建已结束用户轮次，保留全部历史用户原文，当前轮原生调用/返回不变。',
              '受限 oracle 使用整交互删除、助手陈述删除及新增的返回字段投影；每次编辑均用原 state builder/renderer 重建，不用 evidence 外壳或事实表代替 state。状态节点、继承、转换边、原始证据引用和完整重建一致性均检查。',
              '既有 set/remove/append 是状态差异编码操作，不等于允许随意修改事实。此题不需要添加或改写事实；保留字段必须等于已观察原值。',
              'Oracle 用未来真实动作参数挑选保留项，不把未来返回写入图。使用贪心搜索，只代表一条可行候选，不证明最优。', '',
              '## 每次请求', '',
              '| 请求 | 用户轮 | identity实际输入 | state预计输入 | state oracle预计输入 | 编辑次数 | 保留依赖 |',
              '|---|---:|---:|---:|---:|---:|---|']
    for row in rows:
        deps = ', '.join(f"{d['field']}={d['value']}" for d in row['required_observed_dependencies']) or '无'
        lines.append(f"| {row['request']} | {row['turn']} | {row['identity_input_tokens_actual']:,} | {row['state_input_tokens_estimated']:,} | {row['state_oracle_input_tokens_estimated']:,} | {len(row['operations'])} | {deps} |")
    lines += ['', '## 局限', ''] + ['- ' + limit for limit in summary['limits']]
    (root / 'reports/report.md').write_text('\n'.join(lines) + '\n')
    write(root / 'metadata/manifest.json', {'task': 'graph_mode_oracle',
        'execution_name': root.name, 'status': 'complete', 'effective_config': 'metadata/protocol.json',
        'outputs': {'report': 'reports/report.md', 'summary': 'reports/summary.json',
                    'audit': 'reports/final_audit.json', 'requests': 'reports/requests.json'}})
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--number', type=int, default=191)
    parser.add_argument('--root', type=Path, default=DEFAULT)
    args = parser.parse_args()
    print(json.dumps(run(args.root.resolve(), args.number), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
