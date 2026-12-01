"""Reuse the frozen GPT vehicle protocol for the four specified OpenRouter models.

prepare/pilot make no bulk calls. run requires an approval record matching the
prepared manifest. Existing GPT trajectories and source snapshots are read-only.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import importlib.metadata
import json
import os
import sys
import time
from copy import deepcopy
from pathlib import Path

from openrouter_client import BASE_URL, MODELS, PRICES_PER_MILLION, SpendBudget, call_model, estimate_cost, redact

HOME = Path('/home/sliang85')
PROJECT = HOME / 'workzone/cs769_sliang85_gpt51_vehicle'
BASELINE = PROJECT / 'experiments/bfcl_identity/gpt51_vehicle_graph_v1'
FROZEN_SOURCE = BASELINE / 'source_code'
RUNTIME = HOME / '.bfcl-private/gpt51-vehicle-token-scan'
OUTPUT = Path(__file__).resolve().parent / 'results/vehicle_graph_v1'
os.umask(0o077)
os.environ['BFCL_PROJECT_ROOT'] = str(OUTPUT / 'bfcl-runtime')
sys.path.insert(0, str(FROZEN_SOURCE))
import scan_common as common

# Only module globals are adapted; the published source files are never edited.
common.ROOT = RUNTIME
common.BFCL_SOURCE = RUNTIME / 'vendor/gorilla/berkeley-function-call-leaderboard'
common.RUNS_DIR = OUTPUT
import run_vehicle_token_scan as trajectory
import build_graph_steps_1_3 as graphs
from openai.types.chat import ChatCompletion

ORIGINAL_SOURCE_INDEXES = graphs.source_message_indexes
ORIGINAL_HISTORY = graphs.tool_history_items


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, data):
    common.atomic_write_text(Path(path), json.dumps(redact(data), indent=2, ensure_ascii=False) + '\n')


def append_jsonl(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open('a') as handle:
        handle.write(json.dumps(redact(data), ensure_ascii=False) + '\n')
        handle.flush()
        os.fsync(handle.fileno())


def chat_indexes(items, metadata):
    calls, outputs = ORIGINAL_SOURCE_INDEXES(items, metadata)
    for index, (item, meta) in enumerate(zip(items, metadata)):
        if meta.get('kind') == 'assistant_tool_call':
            for call in item.get('tool_calls', []):
                calls[call['id']] = index
        if meta.get('kind') == 'tool_output' and item.get('role') == 'tool':
            outputs[item['tool_call_id']] = index
    return calls, outputs


def chat_history(items, metadata):
    expanded = []
    for index, (item, meta) in enumerate(zip(items, metadata)):
        if meta.get('kind') == 'assistant_tool_call' and item.get('tool_calls'):
            for position, call in enumerate(item['tool_calls']):
                expanded.append({'source_message_index': index, 'position_in_batch': position,
                                 'meta': deepcopy(meta),
                                 'item': {'type': 'function_call', 'call_id': call['id'],
                                          'name': call['function']['name'],
                                          'arguments': call['function']['arguments']}})
        elif meta.get('kind') == 'tool_output' and item.get('role') == 'tool':
            expanded.append({'source_message_index': index, 'meta': deepcopy(meta),
                             'item': {'type': 'function_call_output', 'call_id': item['tool_call_id'],
                                      'output': item['content']}})
        elif meta.get('kind') in {'assistant_tool_call', 'tool_output'}:
            expanded.append({'source_message_index': index, 'meta': deepcopy(meta), 'item': deepcopy(item)})
    return expanded


def parse_chat(response):
    parsed = ORIGINAL_PARSE(response)
    raw = parsed['raw_message']
    message = {'role': 'assistant', 'content': raw.get('content')}
    # Preserve provider tool metadata (e.g. Gemini signatures) and reasoning
    # continuation fields when present; don't synthesize any hidden reasoning.
    for key in ('tool_calls', 'reasoning_details'):
        if key in raw:
            message[key] = deepcopy(raw[key])
    parsed['history_items'] = [message]
    return parsed


ORIGINAL_PARSE = trajectory.parse_chat_response
trajectory.parse_chat_response = parse_chat
graphs.source_message_indexes = chat_indexes
graphs.tool_history_items = chat_history


class RequestFailure(RuntimeError):
    def __init__(self, result):
        self.result = result
        self.status_code = result.get('http_status')
        super().__init__(str(result.get('error')))


def configure_graphs(alias):
    root = OUTPUT / 'models' / alias
    graphs.EXPERIMENT_NAME = f'openrouter_vehicle_graph_v1_{alias}'
    graphs.IDENTITY_DIR = root / 'identity'
    graphs.ARTIFACT_DIR = root / 'steps_1_3'
    graphs.SUMMARY_DIR = root / 'results'
    return root


def unified_query(client, config, items, tools, max_retries):
    started = time.perf_counter()
    result = call_model(config['alias'], items, tools=tools, max_tokens=config['max_tokens'],
                        temperature=0, _budget_path=OUTPUT / 'budget.json',
                        _budget_usd=config['budget_usd'])
    append_jsonl(OUTPUT / 'requests' / f"{config['alias']}.jsonl", result)
    if not result['success']:
        raise RequestFailure(result)
    return ChatCompletion.model_validate(result['raw_response']), time.perf_counter() - started, result['api_calls']


trajectory.query_with_retry = unified_query


def baseline_usage():
    tokens_in = tokens_out = calls = 0
    files = sorted((BASELINE / 'records/identity').glob('*/rep_*.json.gz'))
    if len(files) != 120:
        raise RuntimeError(f'Expected all 120 GPT baseline trajectories, got {len(files)}')
    for path in files:
        state = common.load_json_gz(path)
        for request in state['requests']:
            tokens_in += request.get('provider_input_tokens') or 0
            tokens_out += request.get('provider_output_tokens') or 0
            calls += 1
    return {'trajectories': len(files), 'requests': calls, 'input_tokens': tokens_in, 'output_tokens': tokens_out}


def prepare():
    manifest = json.loads((BASELINE / 'manifest.json').read_text())
    if trajectory.source_revision() != common.SOURCE_COMMIT:
        raise RuntimeError('BFCL source revision differs from the GPT baseline')
    entries = trajectory.load_selected_entries(manifest['training_scenario_ids'])
    frozen = {
        'schema_version': 1, 'models': MODELS, 'base_url': BASE_URL,
        'training_scenario_ids': manifest['training_scenario_ids'],
        'heldout_final_scenario_ids': manifest['heldout_final_scenario_ids'],
        'entry_ids': [entry['id'] for entry in entries], 'repetitions': [0, 1, 2],
        'total_new_identity_trajectories': len(entries) * 3 * len(MODELS),
        'source_manifest_sha256': sha(BASELINE / 'manifest.json'),
        'source_files_sha256': {p.name: sha(p) for p in sorted(FROZEN_SOURCE.glob('*.py'))},
        'source_entry_sha256': {entry['id']: common.sha256_json(entry) for entry in entries},
        'bfcl_commit': common.SOURCE_COMMIT,
        'scope': 'Same frozen training tasks and protocol steps 1-3 as completed GPT experiment; held-out untouched',
        'identity_selection': 'first official BFCL passing repetition; otherwise repetition 0',
        'boundary_rule': 'first provider input >8192; otherwise before third-last tool call, preserving batch',
        'graphs': ['state_transition', 'event', 'evidence'],
        'generation_parameters': {'temperature': 0, 'formal_max_tokens': 4096, 'pilot_max_tokens': 64},
        'comparison_limitations': [
            'GPT used Responses; these four models use Chat Completions as requested.',
            'GPT left temperature/output limit unspecified; OpenRouter uses temperature=0 and a 4096 output cap.',
            'Component and graph counts use the same o200k_base proxy as GPT; these are not native model tokenizer counts.',
            'No fresh model-dependent ranking; all models reuse the frozen GPT task selection.',
            'No GPT trajectories or tool outputs are reused as other models\' generated Identity histories.',
            'Each model generates its own histories; inputs necessarily diverge after its own tool calls.',
        ],
        'budget_limit_usd': 50, 'prices_per_million': PRICES_PER_MILLION,
        'runtime_versions': {name: importlib.metadata.version(name) for name in ('openai', 'tiktoken')},
    }
    # Normalize tuples to their persisted JSON form before checking immutability.
    frozen = json.loads(json.dumps(frozen))
    manifest_path = OUTPUT / 'manifest.json'
    if manifest_path.exists() and json.loads(manifest_path.read_text()) != frozen:
        raise RuntimeError('Prepared manifest changed; preserve the existing run and use a new experiment directory')
    write_json(manifest_path, frozen)
    # The user's $50 limit includes the already-authorized greeting tests.
    with SpendBudget(OUTPUT / 'budget.json', 50).locked() as budget:
        if 'prior_greeting_cost_usd' not in budget:
            greeting_cost = 0.0
            for path in sorted((OUTPUT.parent).glob('smoke_*/*.jsonl')):
                for line in path.read_text().splitlines():
                    row = json.loads(line)
                    usage = row.get('usage') or {}
                    greeting_cost += max(usage.get('cost') or 0, row.get('estimated_cost_usd') or 0)
            budget['spent_usd'] += greeting_cost
            budget['prior_greeting_cost_usd'] = greeting_cost
    usage = baseline_usage()
    forecast = {'gpt_baseline_usage': usage,
                'same_usage_cost_usd': {alias: estimate_cost(alias, usage['input_tokens'], usage['output_tokens']) for alias in MODELS},
                'note': 'Projection only. Tokenizers, reasoning and task success change trajectory lengths.'}
    forecast['total_same_usage_cost_usd'] = sum(forecast['same_usage_cost_usd'].values())
    write_json(OUTPUT / 'forecast_baseline.json', forecast)
    print(json.dumps({'manifest': str(manifest_path), 'trajectories': frozen['total_new_identity_trajectories'], **forecast}), flush=True)
    return frozen


def pilot():
    frozen = prepare()
    entry = next(e for e in trajectory.load_selected_entries([52]) if e['id'] == 'multi_turn_base_52')
    messages = deepcopy(entry['question'][0])
    tools = common.compile_tools(entry['function'], 'chat_completions')
    baseline_rep = common.load_json_gz(BASELINE / 'records/identity' / entry['id'] / 'rep_0.json.gz')
    gpt_first_input = baseline_rep['requests'][0]['provider_input_tokens']
    total_usage = baseline_usage()
    results, costs = [], {}
    for alias in MODELS:
        path = OUTPUT / 'pilot' / f'{alias}.jsonl'
        if path.exists():
            result = json.loads(path.read_text().splitlines()[-1])
        else:
            result = call_model(alias, messages, tools=tools, max_tokens=64, temperature=0,
                                _budget_path=OUTPUT / 'budget.json', _budget_usd=1)
            result['entry_id'] = entry['id']
            append_jsonl(path, result)
        results.append(result)
        usage = result.get('usage') or {}
        if usage.get('prompt_tokens'):
            ratio = usage['prompt_tokens'] / gpt_first_input
            costs[alias] = {
                'first_request_prompt_tokens': usage['prompt_tokens'], 'input_ratio_to_gpt': ratio,
                'projected_input_tokens': round(total_usage['input_tokens'] * ratio),
                'projected_output_tokens': total_usage['output_tokens'],
                'projected_cost_usd': estimate_cost(alias, total_usage['input_tokens'] * ratio, total_usage['output_tokens']),
                'note': 'Only input calibrated from pilot. Formal output/reasoning usage remains uncertain.',
            }
        print(json.dumps({'alias': alias, 'model': MODELS[alias], 'success': result['success'],
                          'http_status': result['http_status'], 'error': result['error'],
                          'input_tokens': usage.get('prompt_tokens'), 'output_tokens': usage.get('completion_tokens'),
                          'tool_call_count': len((result.get('message') or {}).get('tool_calls', [])),
                          'api_reported_cost_usd': result.get('api_reported_cost_usd')}), flush=True)
        if result.get('http_status') in (401, 402):
            break
    summary = {'entry_id': entry['id'], 'prompt': messages, 'max_tokens': 64,
               'tool_count': len(tools), 'results': results, 'calibrated_forecast': costs,
               'projected_total_usd': sum(item['projected_cost_usd'] for item in costs.values()),
               'incomplete_forecast': len(costs) != len(MODELS),
               'no_bulk_requests_sent': True,
               'approval_manifest_sha256': sha(OUTPUT / 'manifest.json')}
    write_json(OUTPUT / 'pilot/summary.json', summary)
    print(json.dumps({'summary': str(OUTPUT / 'pilot/summary.json'),
                      'projected_total_usd': summary['projected_total_usd']}), flush=True)


def run():
    frozen = prepare()
    approval_path = OUTPUT / 'approval.json'
    if not approval_path.exists():
        raise RuntimeError('Full run awaits user confirmation of the pilot, scope, output cap and cost forecast')
    approval = json.loads(approval_path.read_text())
    if approval.get('manifest_sha256') != sha(OUTPUT / 'manifest.json') or not approval.get('approved_by_user'):
        raise RuntimeError('Approval does not match the prepared experiment')
    limit = min(float(approval.get('budget_usd', 50)), 50)
    entries = trajectory.load_selected_entries(frozen['training_scenario_ids'])
    cases = {c['scenario_id']: c for c in json.loads((BASELINE / 'manifest.json').read_text())['cases']}
    truths = {category: graphs.load_ground_truth(category) for category in common.CATEGORIES}
    for alias in MODELS:
        root = configure_graphs(alias)
        config = {'alias': alias, 'model': MODELS[alias], 'base_url': BASE_URL,
                  'api_style': 'chat_completions', 'api_key': os.environ['OPENROUTER_API_KEY'],
                  'max_tokens': frozen['generation_parameters']['formal_max_tokens'], 'budget_usd': limit}
        counter = common.LocalTokenCounter(MODELS[alias])
        for entry in entries:
            changed = False
            for repetition in range(3):
                path = root / 'identity' / entry['id'] / f'rep_{repetition}.json.gz'
                if path.exists() and common.load_json_gz(path)['status'] in {'model_failure', 'complete', 'complete_step_limit'}:
                    continue
                seed = (trajectory.stable_seed(entry['id']) if repetition == 0 else int(common.sha256_json({
                    'experiment': 'gpt51_vehicle_graph_v1', 'entry_id': entry['id'],
                    'repetition': repetition, 'seed': 20261128})[:8], 16))
                overrides = {'formal_experiment': graphs.EXPERIMENT_NAME, 'repetition_index': repetition,
                             'repetition_order': repetition, 'identity_mode': 'full_original_history',
                             'simulator_namespace': f'openrouter_{alias}_rep_{repetition}', 'seed': seed,
                             'generation_parameters': frozen['generation_parameters'],
                             'provenance': {'kind': 'fresh_openrouter_identity', 'source_path': None}}
                try:
                    changed = True
                    trajectory.run_trajectory(entry, path, None, config, common.SOURCE_COMMIT,
                                              counter, 4, state_overrides=overrides)
                except RequestFailure as error:
                    if error.status_code in (401, 402):
                        raise
                    state = common.load_json_gz(path)
                    if error.status_code == 200:
                        state.update(status='model_failure', termination_reason=str(error))
                        trajectory.save_state(path, state, config['api_key'])
                    else:
                        # Missing model/provider access is infrastructure failure, not a task score.
                        raise
            if not changed and (root / 'steps_1_3' / entry['id'] / 'result.json').exists():
                continue
            result = graphs.process_use_case(entry, cases[int(entry['id'].rsplit('_', 1)[1])],
                                            truths[entry['id'].rsplit('_', 1)[0]][entry['id']])
            print(json.dumps({'model': alias, 'entry_id': entry['id'], 'status': result['status']}), flush=True)
        graphs.build_pair_results({'cases': list(cases.values()), 'training_scenario_ids': frozen['training_scenario_ids']})
        graphs.write_progress_summary({'cases': list(cases.values()), 'training_scenario_ids': frozen['training_scenario_ids']})
    report()


def report():
    rows = []
    for alias in MODELS:
        root = OUTPUT / 'models' / alias
        states = [common.load_json_gz(p) for p in sorted((root / 'identity').glob('*/rep_*.json.gz'))]
        case_results = [json.loads(p.read_text()) for p in sorted((root / 'steps_1_3').glob('*/result.json'))]
        requests = []
        log = OUTPUT / 'requests' / f'{alias}.jsonl'
        if log.exists():
            requests = [json.loads(line) for line in log.read_text().splitlines() if line]
        rows.append({'model': MODELS[alias], 'alias': alias, 'trajectories': len(states),
                     'complete_trajectories': sum(s['status'] == 'complete' for s in states),
                     'use_cases_with_graph_result': len(case_results),
                     'official_passes': sum(r['step_1_identity']['bfcl_official_pass_count'] for r in case_results),
                     'api_calls': sum(r['api_calls'] for r in requests),
                     'estimated_cost_usd': sum(r.get('estimated_cost_usd') or 0 for r in requests),
                     'api_reported_cost_usd': sum(r.get('api_reported_cost_usd') or 0 for r in requests),
                     'failed_requests': sum(not r['success'] for r in requests)})
    write_json(OUTPUT / 'comparison.json', {'models': rows, 'gpt_baseline': baseline_usage()})
    print(json.dumps(rows, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['prepare', 'pilot', 'run', 'report'])
    args = parser.parse_args()
    try:
        globals()[args.command]()
    except Exception as error:
        print(json.dumps({'error': redact(str(error)), 'type': type(error).__name__}), flush=True)
        raise SystemExit(1)
