"""Select corrected Trading Identity runs using the team's frozen visible-history rules.

Uses actual saved requests; no model calls, environment execution or re-scoring.
Protocol-rejected proposals stay visible but count as zero executed calls.
"""
import argparse
from collections import Counter as Counts, defaultdict
from copy import deepcopy
import csv
import hashlib
import json
from pathlib import Path

from export_trading_data import boundary, read, sha, table, write
from export_vehicle_data import normalized_items
from vehicle_history_counter import Counter

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'data/trading_corrected_v2'
SOURCE = OUT / 'source_records'


def actual_count(event):
    count = event.get('actual_call_count')
    if count is None:
        count = 0 if event.get('protocol_rejected') else len(event['calls'])
    if event.get('protocol_rejected'):
        assert count == 0, 'Rejected batch reported executed calls'
    else:
        assert count == len(event['calls']), 'Ambiguous partial execution'
    assert count in (0, 1), 'Corrected run violates single-tool execution'
    return count


def load_run(row, mappings):
    state = read(SOURCE / row['source_trajectory'])
    summary = read(SOURCE / row['source_summary'])
    assert summary['official_success'] == (row['official_success'] == 'True')
    saved = mappings[row['run_id']]
    assert len(saved) == len(state['events'])
    requests, responses, calls, paths = [], [], [], []
    previous = None
    for i, event in enumerate(state['events']):
        assert event['request_index'] == i + 1
        mapping = saved[i + 1]
        rp, sp = SOURCE / mapping['request'], SOURCE / mapping['response']
        assert sha(rp) == mapping['shared_request_sha256']
        assert sha(sp) == mapping['shared_response_sha256']
        request, response = read(rp), read(sp)
        message = response['choices'][0]['message']
        assert message.get('tool_calls', []) == event['calls']
        assert response['id'] == event['response']['id']
        assert len(event['calls']) == len(event['outputs'])
        visible = normalized_items(request['messages'])
        if previous is not None:
            assert visible[:len(previous)] == previous, (row['run_id'], i, 'noncausal prefix')
        observations = [{'type': 'function_call_output', 'call_id': c['id'], 'output': o}
                        for c, o in zip(event['calls'], event['outputs'])]
        previous = visible + normalized_items([dict(message, role='assistant')]) + observations
        count = actual_count(event)
        if count:
            call, result = event['calls'][0], event['outputs'][0]
            assert call['function']['name'] in {t['function']['name'] for t in request['tools']}
            calls.append({'actual_call_number': len(calls) + 1, 'request_index': i,
                          'turn': event['turn'] + 1, 'position_in_batch': 0,
                          'call': {'type': 'function_call', 'call_id': call['id'],
                                   'name': call['function']['name'], 'arguments': call['function']['arguments']},
                          'observation': result, 'observation_pointer': f'/events/{i}/outputs/0'})
        requests.append(request); responses.append(response); paths.append((rp, sp))
    assert normalized_items(state['messages']) == previous, (row['run_id'], 'final history')
    return state, summary, requests, responses, calls, paths


def choose_representatives(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row['model_key'], row['task_id']].append(row)
    winners = []
    for key, group in groups.items():
        assert sorted(r['repeat'] for r in group) == [1, 2, 3], key
        eligible = [r for r in group if r['eligible']]
        if eligible:
            winners.append(min(eligible, key=lambda r: (-r['tool_history_tokens'], -r['actual_tool_calls'], r['repeat'])))
    return sorted(winners, key=lambda r: (r['model_key'], r['task_id'])), groups


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tokenizer-dir', type=Path, default=SOURCE/'code/corrected/tokenizer')
    args = parser.parse_args()
    meta = read(ROOT/'data/travel/tokenizer.json')
    used = ['tokenizer.json', 'tokenizer_config.json', 'chat_template.jinja']
    for name in used:
        assert sha(args.tokenizer_dir/name) == meta['files'][name]['sha256']
    counter = Counter(args.tokenizer_dir)
    calibration = 0
    for path in (ROOT/'data/travel/BFCL').rglob('*.json'):
        d = read(path); last = d['records'][-1]
        assert counter.count(last['request']['input']+last['response']['output']+last['observations']) == d['tool_history_tokens']
        assert counter.count(d['records'][d['compaction_point']['request_index']]['request']['input']) == d['compaction_point']['history_tokens']
        calibration += 1
    with (SOURCE/'index/formal600_corrected.csv').open(encoding='utf-8-sig') as stream:
        source_rows = list(csv.DictReader(stream))
    mappings = defaultdict(dict)
    with (SOURCE/'index/source_request_mapping.csv').open(encoding='utf-8-sig') as stream:
        for r in csv.DictReader(stream):
            assert int(r['request_index']) not in mappings[r['run_id']]
            mappings[r['run_id']][int(r['request_index'])] = r
    candidates = []
    for n, original in enumerate(source_rows, 1):
        state, summary, requests, responses, calls, paths = load_run(original, mappings)
        history = counter.count(state['messages'])
        cp = boundary(calls, requests, counter)
        reasons = []
        if original['stop_reason'] not in ('complete', 'max_steps', 'max_requests', 'step_limit'):
            reasons.append('unaccepted_termination')
        if history <= 1200: reasons.append('full_history_le_1200')
        if len(calls) < 5: reasons.append('actual_calls_lt_5')
        if cp is None or cp['history_tokens'] <= 1000: reasons.append('missing_or_short_compaction_prefix')
        model = 'gpt51' if original['model'] == 'gpt' else original['model']
        candidates.append({'task_id': original['task_id'], 'model_key': model, 'model': requests[0]['model'],
            'condition': original['variant'], 'repeat': int(original['repeat']),
            'tool_history_tokens': history, 'actual_tool_calls': len(calls), 'requests': len(requests),
            'official_passed': original['official_success'] == 'True', 'termination_reason': original['stop_reason'],
            'eligible': not reasons, 'exclusion_reasons': '|'.join(reasons),
            'prefix_tool_history_tokens': cp['history_tokens'] if cp else 0,
            'request_index': cp['request_index'] if cp else -1,
            'remaining_actual_calls': cp['remaining_actual_calls'] if cp else 0,
            'moved_to_last_call_request': cp['moved_to_last_call_request'] if cp else False,
            'rejected_responses': sum(bool(e.get('protocol_rejected')) for e in state['events']),
            'proposed_tool_calls': sum(len(e['calls']) for e in state['events']),
            'origin': original['origin'], 'run_id': original['run_id'], 'score_source': original['score_source'],
            'source_trajectory': original['source_trajectory'],
            'response_ids_sha256': hashlib.sha256(json.dumps([r['id'] for r in responses]).encode()).hexdigest()})
        if n % 25 == 0: print(f'Measured and verified {n}/600 runs', flush=True)
    assert len(candidates) == 600
    winners, groups = choose_representatives(candidates)
    assert len(groups) == 200
    table(OUT/'all-runs.csv', candidates)
    lookup = {r['run_id']:r for r in source_rows}
    index, hashes = [], {}
    for winner in winners:
        original = lookup[winner['run_id']]
        state, summary, requests, responses, calls, paths = load_run(original,mappings)
        cp = boundary(calls,requests,counter)
        records=[]; sources={}
        for rel in [original['source_trajectory'],original['source_summary'],original['effective_score'],
                    'index/formal600_corrected.csv','index/source_request_mapping.csv']:
            sources['source_records/'+rel]=sha(SOURCE/rel)
        for i,(request,response,event,(rp,sp)) in enumerate(zip(requests,responses,state['events'],paths)):
            for path in (rp,sp):sources[str(path.relative_to(OUT))]=sha(path)
            records.append({'request':{'model':request['model'],'input':normalized_items(request['messages']),
                    'tools':[{'type':'function',**deepcopy(t['function'])} for t in request['tools']]},
                'native_request':request,'raw_response':response,
                'response':{'model':response.get('model'),'output':normalized_items([dict(response['choices'][0]['message'],role='assistant')]),'usage':response.get('usage')},
                'observations':[{'type':'function_call_output','call_id':c['id'],'output':o} for c,o in zip(event['calls'],event['outputs'])],
                'executed_calls':actual_count(event),'protocol_rejected':bool(event.get('protocol_rejected')),
                'turn':event['turn']+1,'request_index':i,'request_number':i+1,
                'source_request_file':str(rp.relative_to(OUT))})
        records[cp['request_index']]['compaction_before']=True
        assert counter.count(records[cp['request_index']]['request']['input'])==cp['history_tokens']
        data={'schema_version':'selected-trajectory-v1','dataset':'BFCL','task_type':'multi_turn','domain':'trading',
            'task_id':winner['task_id'],'condition':winner['condition'],'model':winner['model_key'],'model_key':winner['model_key'],
            'executor_model':winner['model'],'selected_repeat':winner['repeat'],'metrics':winner,
            'actual_tool_calls':len(calls),'official_passed':winner['official_passed'],'compaction_point':cp,
            'repeat_results':groups[winner['model_key'],winner['task_id']], 'records':records,
            'actual_calls_with_observations':calls,'source_files':sources,
            'provenance':{'source_branch_commit':'9c1f59d6a195851a6da80cb0224c9a936c928bd8',
                'release_tag':'jiato-trading-corrected-v2-20261203','source_origin':winner['origin'],
                'sanitized_source':True,'counts_apply_to_sanitized_visible_text':True,
                'score_scope':'original official outcome; sanitized share not independently re-scored',
                'request_source':'standalone requests verified against shared-request manifest',
                'rejected_batches_executed':False,'new_api_calls':0}}
        filename=f'BFCL_{winner["task_id"].rsplit("_",1)[1]}_{winner["condition"]}_{winner["model_key"]}.json'
        path=OUT/'BFCL/multi_turn'/winner['model_key']/filename
        write(path,data);hashes[str(path.relative_to(OUT))]=sha(path)
        index.append({**winner,'file':str(path.relative_to(OUT)),'cp_request_number':cp['request_number'],
            'cp_before_actual_call_number':cp['before_actual_call_number'],'cp_completed_actual_calls':cp['completed_actual_calls']})
    table(OUT/'index.csv',index);write(OUT/'index.json',index)
    meta['files']={k:meta['files'][k] for k in used};write(OUT/'tokenizer.json',meta)
    write(OUT/'selection-rules.json',{'version':'corrected-trading-team-prefix-filter-v1',
        'eligibility':{'history_tokens_gt':1200,'actual_calls_min':5,'compaction_prefix_tokens_gt':1000},
        'ranking':['tool_history_tokens descending','actual_tool_calls descending','repeat ascending'],
        'compaction':'before penultimate actual call; if prefix <=1000 fallback before last actual call; reject if still <=1000',
        'rejected_proposals_count_as_executed':False,'rejection_feedback_retained_in_history':True,
        'official_success_required':False,'quota':None,
        'source_rule_difference':'Do not use source 75-record quota or its stricter prefix >1200 selection.'})
    report={'passed':True,'candidate_runs':600,'family_model_groups':len(groups),
        'eligible_repeats':sum(r['eligible'] for r in candidates),'selected':len(winners),
        'models':dict(Counts(r['model_key'] for r in winners)), 'conditions':dict(Counts(r['condition'] for r in winners)),
        'source_origins':dict(Counts(r['origin'] for r in candidates)),
        'official_successes_all_runs':sum(r['official_passed'] for r in candidates),
        'requests_verified':sum(r['requests'] for r in candidates),'rejected_responses':sum(r['rejected_responses'] for r in candidates),
        'travel_counter_calibration':calibration,'all_causal_prefixes_and_final_histories_verified':True,
        'all_actual_calls_single_tool':True,'new_api_calls':0}
    write(OUT/'verification.json',report)
    for name in ['all-runs.csv','index.csv','index.json','tokenizer.json','selection-rules.json','verification.json']:hashes[name]=sha(OUT/name)
    write(OUT/'manifest.json',{'files':hashes,'generator_sha256':sha(Path(__file__)),
        'archives':read(OUT/'ARTIFACTS.json')['archives'],'sanitized_source':True})
    print(json.dumps(report,indent=2),flush=True)


if __name__=='__main__':main()
