"""Produce portable comparison tables and figures from the audited final run."""

import csv
import html
import io
import json
import os
import statistics
from collections import Counter, defaultdict
from pathlib import Path

import corrected_experiment as correction

correction.activate()
e = correction.e
ROOT = correction.CORRECTED


def write_csv(path, rows):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    e.common.atomic_write_text(path, stream.getvalue())


def read_rows(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line] if path.exists() else []


def actual_fee(row):
    value = (row.get('usage') or {}).get('cost')
    return value if value is not None else (row.get('api_reported_cost_usd') or 0)


def main():
    audit = json.loads((ROOT / 'audit.json').read_text())
    if not audit['complete']:
        raise RuntimeError('A complete passing audit is required before publishing results')
    manifest = json.loads((ROOT / 'manifest.json').read_text())
    plan = json.loads((ROOT / 'correction_manifest.json').read_text())
    summaries = []
    total_test_cost = 0.0
    per_run = {(r['alias'], r['entry_id'], int(r['repetition'])): r
               for r in csv.DictReader((ROOT / 'per_run_results.csv').open())}
    for row in audit['models']:
        alias = row['alias']
        logs = read_rows(ROOT / 'requests' / f'{alias}.jsonl')
        delta = read_rows(ROOT / 'requests_delta' / f'{alias}.jsonl')
        samples = read_rows(correction.ORIGINAL / 'pilot' / f'{alias}.jsonl')
        for path in ROOT.parent.glob(f'smoke_*/{alias}.jsonl'):
            samples.extend(read_rows(path))
        # Greeting runs can share one file. Select by alias, never count twice.
        if not any(path.name == f'{alias}.jsonl' for path in ROOT.parent.glob('smoke_*/*.jsonl')):
            samples.extend(r for path in ROOT.parent.glob('smoke_*/*.jsonl') for r in read_rows(path)
                           if r.get('alias') == alias)
        sample_fee = sum(actual_fee(r) for r in samples)
        total_test_cost += sample_fee
        status_counts = Counter(str(attempt.get('http_status')) for record in logs for attempt in record['attempts'])
        summaries.append({**row, 'official_pass_rate': row['official_passes'] / row['scored_repetitions'],
                          'http_status_counts': dict(status_counts),
                          'correction_api_calls': sum(r['api_calls'] for r in delta),
                          'correction_actual_cost_usd': sum(r.get('api_reported_cost_usd') or 0 for r in delta),
                          'sample_api_calls': sum(r['api_calls'] for r in samples),
                          'sample_actual_cost_usd': sample_fee,
                          'all_actual_cost_usd': row['api_reported_cost_usd'] + sample_fee})
        outputs = []
        for path in sorted((ROOT / 'models' / alias / 'identity').glob('*/rep_*.json.gz')):
            state = e.common.load_json_gz(path)
            outputs.append({'model': e.MODELS[alias], 'input': state['source']['question'],
                            'output': [m for m in state['messages'] if m.get('role') == 'assistant'],
                            'usage': {'prompt_tokens': sum(r.get('provider_input_tokens') or 0 for r in state['requests']),
                                      'completion_tokens': sum(r.get('provider_output_tokens') or 0 for r in state['requests'])},
                            'usage_scope': 'canonical_recorded_responses; all billable attempts are in requests/*.jsonl',
                            'entry_id': state['trajectory_id'], 'repetition': state['repetition_index'],
                            'status': state['status'], 'official_pass': per_run[
                                (alias, state['trajectory_id'], state['repetition_index'])]['official_pass'] == 'True',
                            'trajectory_artifact': str(path), 'trajectory_sha256': e.sha(path)})
        e.common.atomic_write_text(ROOT / 'identity_outputs' / f'{alias}.jsonl',
                                  ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in outputs))

    graph_rows = []
    for alias in ['gpt_baseline', *e.MODELS]:
        directory = (e.BASELINE / 'records/steps_1_3' if alias == 'gpt_baseline'
                     else ROOT / 'models' / alias / 'steps_1_3')
        for path in sorted(directory.glob('*/result.json')):
            result = json.loads(path.read_text())
            repetition = result['step_1_identity']['selected_reference_repetition']
            identity = (e.BASELINE / 'records/identity' if alias == 'gpt_baseline'
                        else ROOT / 'models' / alias / 'identity')
            state = e.common.load_json_gz(identity / result['entry_id'] / f'rep_{repetition}.json.gz')
            boundary = result['step_2_compaction_point']
            request = state['requests'][boundary['request_index']]
            original_full = request['component_metrics']['local_full_payload_json_tokens']
            original_tool = boundary['original_tool_history_json_tokens']
            for graph_key, graph in result['step_3_unedited_graphs']['graphs'].items():
                graph_rows.append({'alias': alias, 'model': result['model'], 'entry_id': result['entry_id'],
                                   'variant': result['variant'], 'reference_repetition': repetition,
                                   'boundary_request_index': boundary['request_index'],
                                   'boundary_rule': boundary['method'], 'graph': graph_key,
                                   'original_tool_history_proxy_tokens': original_tool,
                                   'original_full_request_proxy_tokens': original_full,
                                   'graph_json_proxy_tokens': graph['graph_json_tokens'],
                                   'graph_payload_text_proxy_tokens': graph['payload_text_tokens'],
                                   'rendered_full_request_proxy_tokens': graph['local_full_rendered_request_json_tokens'],
                                   'graph_json_to_tool_history_ratio': graph['graph_json_tokens'] / original_tool if original_tool else None,
                                   'rendered_to_original_full_request_ratio': graph['local_full_rendered_request_json_tokens'] / original_full,
                                   'node_count': graph['node_count'], 'edge_count': graph['edge_count']})
    if len(graph_rows) != 600:
        raise RuntimeError(f'Expected 600 graph measurements including GPT; found {len(graph_rows)}')
    write_csv(ROOT / 'graph_metrics.csv', graph_rows)
    groups = defaultdict(list)
    for row in graph_rows:
        groups[(row['alias'], row['graph'])].append(row)
    graph_summary = [{'alias': alias, 'graph': graph, 'use_cases': len(rows),
                      'median_graph_json_to_tool_history_ratio': statistics.median(
                          r['graph_json_to_tool_history_ratio'] for r in rows
                          if r['graph_json_to_tool_history_ratio'] is not None),
                      'median_rendered_to_original_full_request_ratio': statistics.median(
                          r['rendered_to_original_full_request_ratio'] for r in rows)}
                     for (alias, graph), rows in groups.items()]
    write_csv(ROOT / 'graph_size_summary.csv', graph_summary)
    os.environ.setdefault('MPLCONFIGDIR', str(Path(__file__).resolve().parent / '.matplotlib'))
    from matplotlib import pyplot as plt
    import numpy as np
    plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 10, 'axes.spines.top': False,
                         'axes.spines.right': False, 'savefig.dpi': 180})
    labels = ['GPT baseline', 'Muse', 'Qwen', 'Gemini', 'Claude']
    rows = [audit['gpt_baseline'], *audit['models']]
    x = np.arange(5)
    fig, axes = plt.subplots(1, 2, figsize=(12.4, 4.3), constrained_layout=True)
    for offset, key, color, label in [(-.19, 'base_passes', '#2678b2', 'Base'),
                                      (.19, 'long_context_passes', '#d88c28', 'Long Context')]:
        values = [r[key] / 60 * 100 for r in rows]
        bars = axes[0].bar(x + offset, values, .36, color=color, label=label)
        axes[0].bar_label(bars, labels=[f'{r[key]}/60' for r in rows], fontsize=8, padding=3)
    axes[0].set(xticks=x, xticklabels=labels, ylim=(0, 100), ylabel='Official BFCL pass rate (%)',
                title='Identity: 40 frozen inputs × 3 repetitions per model')
    axes[0].legend(frameon=False)
    aliases = ['gpt_baseline', *e.MODELS]
    for offset, key, color, label in [(-.25, 'state_transition', '#986ab5', 'State'),
                                      (0, 'event', '#2b977b', 'Event'),
                                      (.25, 'evidence', '#d66d69', 'Evidence')]:
        values = [next(r['median_rendered_to_original_full_request_ratio'] for r in graph_summary
                       if r['alias'] == alias and r['graph'] == key) for alias in aliases]
        axes[1].bar(x + offset, values, .23, color=color, label=label)
    axes[1].axhline(1, color='#555555', linewidth=1, linestyle='--')
    axes[1].set(xticks=x, xticklabels=labels, ylabel='Median full request token ratio (proxy)',
                title='Unedited graph request / original boundary request')
    axes[1].set_ylim(0, max(bar.get_height() for bar in axes[1].patches) * 1.2)
    axes[1].legend(frameon=False, ncol=3, loc='upper left')
    for ax in axes:
        ax.grid(axis='y', alpha=.18)
        ax.set_axisbelow(True)
    fig.savefig(ROOT / 'comparison.png')
    fig.savefig(ROOT / 'comparison.pdf')
    plt.close(fig)

    summary = {'complete': True, 'new_identity_trajectories': 480, 'existing_gpt_trajectories': 120,
               'new_gpt_api_calls': 0, 'new_graph_artifacts': 480, 'protocol_steps': [1, 2, 3],
               'training_scenario_families': 20, 'inputs_per_model': 40, 'repetitions_per_input': 3,
               'heldout_scenario_families_used': 0, 'models': summaries,
               'gpt_baseline': audit['gpt_baseline'],
               'actual_total_usd': sum(r['all_actual_cost_usd'] for r in summaries),
               'actual_test_cost_usd': total_test_cost,
               'given_rate_formal_cost_usd': sum(r['estimated_cost_usd'] for r in summaries),
               'total_actual_http_attempts': sum(r['api_calls'] + r['sample_api_calls'] for r in summaries),
               'simulator_correction': {'trajectories': plan['affected_trajectory_count'],
                                        'api_calls': sum(r['correction_api_calls'] for r in summaries),
                                        'actual_cost_usd': sum(r['correction_actual_cost_usd'] for r in summaries),
                                        'original_run_preserved': str(correction.ORIGINAL)},
               'audit': audit['checks'], 'graph_size_summary': graph_summary,
               'comparison_limitations': audit['notes'] + [
                   '20 training scenario families only; repetitions and Base/Long variants are correlated.',
                   'Unedited graph construction and token size were evaluated; graph continuations and task retention were not.',
                   'Graph token counts use the same o200k_base proxy as GPT, rather than provider billing tokens.',
                   'All original and correction API charges are included, including superseded suffixes and failures.',
                   'Twitter simulator optional mutable defaults were isolated; original GPT traces replay exactly and their scores are unchanged.',
                   'Two Muse HTTP 503 retries omitted temperature as explicitly requested by the user; all attempts are recorded.',
               ]}
    if abs(summary['actual_total_usd'] - audit['budget']['spent_usd']) > 1e-6:
        raise RuntimeError('Final report cost does not reconcile to the shared budget ledger')
    receipt = json.loads((ROOT / 'key_usage_final.json').read_text())
    if abs(summary['actual_total_usd'] - receipt['usage_usd']) > 1e-6:
        raise RuntimeError('Final report cost does not reconcile to provider key usage')
    summary['provider_key_usage_usd'] = receipt['usage_usd']
    summary['cost_reconciliation_difference_usd'] = summary['actual_total_usd'] - receipt['usage_usd']
    e.write_json(ROOT / 'final_summary.json', summary)
    display_rows = [('GPT baseline', audit['gpt_baseline'], None), *[(r['alias'], r, r) for r in summaries]]
    table = ''.join('<tr>' + ''.join(f'<td>{html.escape(str(value))}</td>' for value in [
        label, f"{r['base_passes']}/60", f"{r['long_context_passes']}/60",
        f"{r['official_passes']}/120 ({r['official_passes']/1.2:.1f}%)",
        fee['api_calls'] if fee else '历史记录；新增 0',
        f"${fee['estimated_cost_usd']:.4f}" if fee else '—',
        f"${fee['api_reported_cost_usd']:.4f}" if fee else '—']) + '</tr>'
                    for label, r, fee in display_rows)
    content = f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<title>OpenRouter 四模型与 GPT 冻结基线对比</title>
<style>body{{font:16px/1.65 system-ui,sans-serif;max-width:1150px;margin:40px auto;padding:0 24px;color:#202b35}}table{{border-collapse:collapse;width:100%;font-size:14px}}td,th{{border-bottom:1px solid #ddd;padding:9px;text-align:left}}img{{width:100%}}code{{background:#f3f4f6;padding:2px 5px}}a{{color:#176a9a}}</style>
<h1>OpenRouter 四模型对比试验</h1>
<p>已完成与历史 GPT 相同的 20 个训练场景族、Base/Long Context 共 40 个冻结输入，每题 3 次、每模型 120 条。新增 480 条 Identity 轨迹、160 个压缩边界和 480 个未编辑图文件。完成协议步骤 1–3；5 个留出场景族未使用。未新增任何 GPT/OpenAI 模型调用。</p>
<table><thead><tr><th>模型</th><th>Base</th><th>Long Context</th><th>合计</th><th>正式 HTTP 调用</th><th>用户给定单价估算</th><th>API 实际费用</th></tr></thead><tbody>{table}</tbody></table>
<p>正式调用和费用包含原始试验、必要补跑及失败尝试。总实际费用含 8 次小测试为 <strong>${summary['actual_total_usd']:.6f}</strong>，预算上限 $50。按给定单价的估算与服务实际费用均单独保存；Claude 使用了服务端缓存，Qwen 实际账单单价与最初估价不同。</p>
<img src="comparison.png" alt="Identity 成功率和未编辑图的请求大小对比">
<p>各模型的三类未编辑图，其完整请求 token 比率中位数均大于 1，即当前未编辑图增加了请求长度。图中比率采用与 GPT 相同的 o200k_base 本地代理计数。这里仅验证未编辑图构造和大小，尚未调用模型继续执行图历史，不能据此判断压缩后的任务保持率。</p>
<h2>完整性和异常</h2>
<p>Qwen 保留 12 条模型失败：11 条达到 4096 输出上限，1 条空回复。Muse 的 2 次 HTTP 503 重试成功；Claude 的 4 次 HTTP 429 达到单组重试上限后保留检查点，降低请求速率后续跑完成。所有错误均保留在原始 JSONL 中。</p>
<p>最终复核发现上游 Twitter 模拟器的可变默认列表会跨轨迹传播 mentions。28 条受影响轨迹（Qwen 7、Gemini 21）从首个错误工具反馈之后补跑，其余 452 条保持字节一致。旧 GPT 的 120 条工具轨迹逐字回放一致、官方得分不变。另从冻结题目恢复初始字典顺序，避免保存文件的排序改变 list_users 返回顺序。所有原始数据保存在原目录，修正另存；补跑共 {summary['simulator_correction']['api_calls']} 次 API 调用，实际 ${summary['simulator_correction']['actual_cost_usd']:.6f}。</p>
<p>最终检查通过：600 条完整工具轨迹回放、120 条历史 GPT 离线复评分、160 个边界回放、480 个新图的结构/哈希/来源检查，以及冻结输入、留出集、凭据和预算检查。</p>
<h2>可比性边界</h2>
<p>题目、工具、场景拆分、重复次数、官方评分和图流程相同。历史 GPT 使用 Responses 且未指定 temperature/输出上限；四个 OpenRouter 模型依照约定使用 Chat Completions、temperature=0、max_tokens=4096。模型各自生成工具历史，因此后续输入会随其行为变化。本结果仅代表这 20 个训练场景族；重复试验及长短上下文版本相互相关，不作总体模型能力排名。</p>
<h2>数据和复现</h2><ul>
<li><a href="comparison.csv">模型汇总 CSV</a> / <a href="per_question_comparison.csv">40 题并列得分</a> / <a href="per_run_results.csv">600 条逐次结果</a></li>
<li><a href="request_usage.csv">每次调用 token、缓存、费用、错误</a> / <a href="graph_metrics.csv">600 个图的大小数据（含历史 GPT）</a></li>
<li><a href="audit.json">最终审计</a> / <a href="correction_manifest.json">修正来源和原始哈希</a> / <a href="final_summary.json">完整汇总 JSON</a></li>
<li>各模型原始调用：<a href="requests/muse.jsonl">muse</a>、<a href="requests/qwen.jsonl">qwen</a>、<a href="requests/gemini.jsonl">gemini</a>、<a href="requests/claude.jsonl">claude</a>。仅补跑调用另存 requests_delta/。</li>
<li>每模型 120 条最终轨迹输出 JSONL：<a href="identity_outputs/muse.jsonl">muse</a>、<a href="identity_outputs/qwen.jsonl">qwen</a>、<a href="identity_outputs/gemini.jsonl">gemini</a>、<a href="identity_outputs/claude.jsonl">claude</a>。每行含原始题目、真实助手回复、usage、官方得分及完整轨迹路径。</li>
<li>模型 ID 原样使用：{html.escape(json.dumps(e.MODELS,ensure_ascii=False))}。</li>
</ul></html>'''
    e.common.atomic_write_text(ROOT / 'report.html', content)
    print(json.dumps({'report': str(ROOT / 'report.html'), 'summary': str(ROOT / 'final_summary.json'),
                      'total_actual_usd': summary['actual_total_usd'], 'models': [
                          {'alias': r['alias'], 'passes': r['official_passes'], 'calls': r['api_calls'],
                           'fee_usd': r['api_reported_cost_usd']} for r in summaries]}), flush=True)


if __name__ == '__main__':
    main()
