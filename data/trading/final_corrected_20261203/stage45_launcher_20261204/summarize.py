"""Read frozen new40 artifacts only. No model, tools or evaluator execution."""
import collections,copy,functools,json,statistics,sys
from decimal import Decimal
from pathlib import Path
HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[1]
SOURCE=PROJECT/'outputs/bfcl_corrected_final_20261203'
sys.path.insert(0,str(SOURCE))
import stage45 as s
from shared import read,save,sha,digest,csvout
ROOT=s.ROOT
REPORT=ROOT/'analysis/new40'
NAMES={'identity':'Identity','st_v0':'ST原图','event_v0':'Event原图','evidence_v0':'Evidence原图',
       'st_delete1':'ST删除1次','event_delete1':'Event删除1次','evidence_delete1':'Evidence删除1次','summary':'直接摘要'}

def optional(path):return read(path) if path.exists() else None

def usage_value(usage,key,detail=None):
    value=(usage.get(detail) or {}).get(key) if detail else usage.get(key)
    return value if isinstance(value,int) else None

def phase(entries,applicable=True):
    result={'physical_requests':len(entries),'unknown_cost_requests':sum(e['cost_usd'] is None for e in entries),
            'known_cost_lower_bound_usd':str(sum((Decimal(e['cost_usd']) for e in entries if e['cost_usd'] is not None),Decimal(0))) if entries or not applicable else None}
    for label in ('input_tokens','cached_input_tokens','output_tokens','reasoning_tokens','total_tokens','http_seconds'):
        values=[e[label] for e in entries if e[label] is not None]
        result[label+'_known_sum']=sum(values) if values else 0 if not applicable else None
        result[label+'_coverage']=f'{len(values)}/{len(entries)}'
    return result

def collect_ledger(root,model):
    ledger=optional(root/'results/ledger.json') or {'requests':[]};entries=[]
    ids=[e['id'] for e in ledger['requests']];paths=[e['request_path'] for e in ledger['requests']]
    assert len(ids)==len(set(ids)) and len(paths)==len(set(paths)), 'Duplicate ledger identity/path'
    for row in ledger['requests']:
        folder=root/row['request_path'];response=optional(folder/'response.json');body=optional(folder/'request.json')
        usage=copy.deepcopy(row.get('usage') or {});cost=row.get('accounted_cost_usd');recovered=False
        if response is not None:
            if usage:assert usage==response.get('usage'), 'Response/ledger usage mismatch'
            usage=response.get('usage') or {};calculated,_=s.net.cost_of(model,response)
            if cost is not None:assert calculated is not None and Decimal(cost)==Decimal(calculated), 'Ledger/price mismatch'
            elif calculated is not None:cost=calculated;recovered=True
            assert response.get('model') in (model['id'],model['canonical_slug'])
        if body is not None:
            assert body['model']==model['id'] and body['reasoning_effort']=='none'
            assert body['max_completion_tokens'] in (4096,8192)
        timing=optional(folder/'response_meta.json') or {}
        entries.append({'ledger_id':row['id'],'owner':row['owner'],'attempt':row.get('attempt'),
            'request_path':row['request_path'],'response_id':(response or {}).get('id'),
            'status':row['status'],'cost_usd':cost,'ledger_cost_usd':row.get('accounted_cost_usd'),
            'derived_cost_recovered_from_saved_response':recovered,'reservation_not_actual_usd':row.get('reserved_usd'),
            'input_tokens':usage_value(usage,'prompt_tokens'),'cached_input_tokens':usage_value(usage,'cached_tokens','prompt_tokens_details'),
            'output_tokens':usage_value(usage,'completion_tokens'),'reasoning_tokens':usage_value(usage,'reasoning_tokens','completion_tokens_details'),
            'total_tokens':usage_value(usage,'total_tokens'),'http_seconds':timing.get('http_seconds',row.get('http_seconds'))})
    return entries

@functools.lru_cache(maxsize=1)
def counter():return s.text_counter()

def memory_metrics(body,identity,denominator):
    visible=[m for m in body['messages'] if m['role'] not in ('system','developer')]
    from vendor_vehicle_history_counter import normalize
    working=counter().encoded(json.dumps(normalize(visible),ensure_ascii=False))
    if identity:memory=working;ratio=None
    else:
        assert len(visible)==1 and isinstance(visible[0].get('content'),str),'Unexpected delivered memory shape'
        memory=s.text_tokens(visible[0]['content']);ratio=memory/denominator
    return {'memory_after_tokens':memory,'retention_ratio':ratio,'unified_nonfixed_template_input_tokens':working}

def build(root=ROOT,report=REPORT,verify=True):
    if verify:s.integrity()
    plan=read(root/'plan40.json');compat=s.rows(SOURCE/'stage45_compatibility40.csv')
    assert len(plan)==40 and len({(int(r['scene']),r['group']) for r in plan})==40
    assert {(int(r['scene']),r['group']) for r in plan}=={(int(r['scene']),r['group']) for r in compat}
    config=read(root/'config.json');model=next(m for m in config['models'] if m['alias']=='gpt');entries=collect_ledger(root,model)
    result=[];sources={str((root/'config.json').relative_to(PROJECT)):sha(root/'config.json')} if root.is_relative_to(PROJECT) else {}
    for item in plan:
        scene=int(item['scene']);group=item['group'];rid=item['run_id'];folder=root/'results/runs'/rid
        summary=optional(folder/'summary.json');score=optional(folder/'official_score.json')
        progress=optional(folder/'progress.json');trace=optional(folder/'trajectory.json') or progress
        initial=optional(folder/'initial_memory.json');cp=s.checkpoint(scene)
        continuation=[e for e in entries if e['owner']==rid]
        owner=f'stage45:{scene}:summary_editor' if group=='summary' else f"stage45:{scene}:editor:{group.split('_')[0]}"
        editors=[e for e in entries if e['owner']==owner] if group=='summary' or group.endswith('_delete1') else []
        edit=optional(root/'results/memories'/str(scene)/group/'result.json')
        official=None;error=None
        if score is not None and isinstance(score.get('valid'),bool):
            official=score['valid'];error=score.get('error_type')
            if summary is not None:assert summary.get('official_success')==official,'Official score/summary mismatch'
        status='official_success' if official is True else 'official_failure' if official is False else 'scoring_exception' if summary else 'editor_failure' if edit and edit.get('messages') is None else 'interrupted_or_paused' if progress or continuation or editors else 'not_run'
        row=item|{'group_name':NAMES[group],'status':status,'official_success':official,
            'official_error_type':error,'stop_reason':(summary or {}).get('stop_reason'),
            'source_reference':s.case(scene)['new_reference_run_id'],'breakpoint_request_1based':s.case(scene)['new_breakpoint_request'],
            'original_tool_history_denominator':int(s.case(scene)['checkpoint_tool_history_tokens']),
            'memory_after_tokens':None,'retention_ratio':None,'unified_nonfixed_template_input_tokens':None,
            'memory_measurement':'not_yet_sent','model_rounds':None,'actual_tool_calls':None,'proposed_tool_calls':None,
            'protocol_rejections':None,'continuation_seconds':(progress or {}).get('continuation_wall_seconds'),
            'scoring_seconds':None,'full_end_to_end_seconds':None,'deletion_description':'无' if group=='identity' or group.endswith('_v0') else '尚未生成',
            'same_checkpoint_verified':None,'unknown_cost_requests':sum(e['cost_usd'] is None for e in continuation+editors)}
        prefix=(initial or {}).get('prefix_events',cp['request_index_0based'])
        events=(trace or {}).get('events',[])[prefix:]
        if trace is not None:
            row.update(model_rounds=len(events),actual_tool_calls=sum(e['actual_call_count'] for e in events),
                proposed_tool_calls=sum(len(e.get('calls') or []) for e in events),protocol_rejections=sum(bool(e.get('protocol_rejected')) for e in events))
        if events:
            assert events[0]['state_before']==cp['environment'],'Continuation starts from wrong tool state'
            row['same_checkpoint_verified']=True
            candidates=[e for e in continuation if e['response_id']==events[0]['response'].get('id')]
            assert len(candidates)==1,'Cannot match first real continuation request'
            body=read(root/candidates[0]['request_path']/'request.json')
            row.update(memory_metrics(body,group=='identity',row['original_tool_history_denominator']),memory_measurement='first_saved_real_request')
            row['initial_request_path']=candidates[0]['request_path']+'/request.json'
        if edit and group=='summary':row['deletion_description']='直接摘要；保留可见用户请求原文'
        if edit and group.endswith('_delete1') and edit.get('action'):
            action=edit['action'];method=group.split('_')[0]
            option=next(x for x in read(root/'cases'/str(scene)/'legal_operations.json')[method] if x['target_id']==action.get('target_id'))
            assert action.get('operation')=='delete_exchange_batch'
            names=[x['function']['name'] for x in cp['request']['messages'][option['source_message_index']]['tool_calls']]
            row['deletion_description']='删除整批证据：'+','.join(names)+'（调用及匹配返回）'
            row['legal_edit_verified']=True
        for name,selected,applicable in [('continuation',continuation,True),('editing_summary',editors,group=='summary' or group.endswith('_delete1'))]:
            row.update({name+'_'+k:v for k,v in phase(selected,applicable).items()})
        row['total_known_cost_lower_bound_usd']=str(sum((Decimal(e['cost_usd']) for e in continuation+editors if e['cost_usd'] is not None),Decimal(0))) if continuation or editors else None
        result.append(row)
        for path in (folder/'summary.json',folder/'official_score.json',folder/'initial_memory.json'):
            if path.exists() and path.is_relative_to(PROJECT):sources[path.relative_to(PROJECT).as_posix()]=sha(path)
    methods=[]
    for group,name in NAMES.items():
        rr=[r for r in result if r['group']==group];scored=[r for r in rr if r['official_success'] is not None]
        times=[r['continuation_seconds'] for r in scored if r['continuation_seconds'] is not None]
        entry_c=[e for e in entries if any(e['owner']==r['run_id'] for r in rr)]
        entry_e=[e for e in entries if e['owner'] in [f"stage45:{r['scene']}:summary_editor" if group=='summary' else f"stage45:{r['scene']}:editor:{group.split('_')[0]}" for r in rr]] if group=='summary' or group.endswith('_delete1') else []
        methods.append({'group':group,'group_name':name,'planned':5,'scored':len(scored),'physical_requests':len(entry_c+entry_e),'success':sum(r['official_success'] is True for r in rr),
            'failure':sum(r['official_success'] is False for r in rr),'continuation_mean_seconds':statistics.mean(times) if times else None,
            'continuation_time_coverage':f'{len(times)}/5','continuation_known_cost_lower_bound_usd':phase(entry_c)['known_cost_lower_bound_usd'],
            'editing_summary_known_cost_lower_bound_usd':phase(entry_e,group=='summary' or group.endswith('_delete1'))['known_cost_lower_bound_usd'],
            'unknown_cost_requests':sum(e['cost_usd'] is None for e in entry_c+entry_e)})
    for p in (root/'config.json',root/'freeze.json',root/'plan40.json',root/'results/ledger.json'):
        if p.exists() and p.is_relative_to(PROJECT):sources[p.relative_to(PROJECT).as_posix()]=sha(p)
    proof={'version':config['version'],'planned':40,'scored':sum(r['official_success'] is not None for r in result),
        'success':sum(r['official_success'] is True for r in result),'failure':sum(r['official_success'] is False for r in result),
        'status_counts':dict(collections.Counter(r['status'] for r in result)),'new_physical_requests':len(entries),
        'known_cost_lower_bound_usd':str(sum((Decimal(e['cost_usd']) for e in entries if e['cost_usd'] is not None),Decimal(0))),
        'unknown_cost_requests':sum(e['cost_usd'] is None for e in entries),'old_results_imported':0,
        'tokenizer':'Qwen/Qwen3.8-27B official HF/template, frozen revision 37561816e66b5b9153b1b64c10968c18c1e6f4a0',
        'memory_scope':'Identity: real nonfixed visible-message template; graph/summary: actual delivered memory text including format explanation and visible users',
        'retention_scope':'graph/summary body Qwen tokens / original checkpoint tool-history template difference; Identity not forced to100%',
        'unified_measurement_also_recorded':'all methods nonfixed visible-message Qwen template input',
        'cost_scope':'New40 editor/summary/continuation physical requests; actual usage times frozen prices, not invoice. Cache subset of input. Unknown fees not zero. Prefix600 costs excluded.',
        'time_scope':'recorded continuation active wall time, includes failures; editor HTTP measured separately; end-to-end/scoring not recorded',
        'all_model_settings_frozen':True,'paid_calls_by_reporter':0}
    report.mkdir(parents=True,exist_ok=True);csvout(report/'results40.csv',result);csvout(report/'methods.csv',methods)
    csvout(report/'request_usage.csv',entries or [{'no_new_requests':True}]);save(report/'source_hashes.json',sources)
    save(report/'report_data.json',{'summary':proof,'rows':result,'methods':methods});save(report/'verification.json',proof)
    print(json.dumps(proof,ensure_ascii=False));return proof

if __name__=='__main__':build()
