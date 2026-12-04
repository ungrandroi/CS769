"""All metrics come from matched real request/response files, never snapshots."""
import collections,copy,functools,socket,time
from decimal import Decimal
from shared import *
import vendor_vehicle_history_counter as vc
socket.socket.connect=lambda *a,**k:(_ for _ in ()).throw(RuntimeError('Offline metrics: networking disabled'))

def locate(item,state,proof):
    result=[]
    if proof:
        for event,p in zip(state['events'],proof):
            canonical=Path(p['actual_request']);folder=canonical.parent
            wire=folder/'wire_request.json';actual=wire if wire.exists() else canonical
            response=folder/'response.raw.json' if wire.exists() and (folder/'response.raw.json').exists() else folder/'response.json'
            result.append((event,actual,response,canonical))
    else:
        for event in state['events']:
            logical=CAPTURE/event['request_path']
            hits=[p for p in (logical/'attempts').glob('*/response.json') if read(p).get('id')==event['response'].get('id')]
            if len(hits)!=1:raise RuntimeError('Nonunique actual response '+item['run_id'])
            result.append((event,hits[0].parent/'request.json',hits[0],hits[0].parent/'request.json'))
    return result

def load_state(item):
    if item['action']!='rerun':return capture.load_legacy(item)
    return read(CAPTURE/'results/runs'/item['run_id']/'trajectory.json'),None

def count_metrics(counter,request):
    messages=vc.normalize(request['messages']);no_system=[m for m in messages if m['role'] not in ('system','developer')]
    encoded=lambda msgs:counter.encoded(json.dumps(msgs,ensure_ascii=False))
    visible=encoded(messages);work=encoded(no_system)
    complete=counter.template.render(messages=messages,tools=request.get('tools') or [],enable_thinking=False,
        preserve_thinking=False,add_generation_prompt=True,add_vision_id=False)
    full=len(counter.tokenizer.encode(complete,add_special_tokens=False).ids)
    tool_history=counter.count_messages(messages)
    return {'local_visible_full_input_tokens':full,'local_fixed_input_tokens':full-work,
        'local_fixed_system_tokens':visible-work,'local_fixed_tool_definition_tokens':full-visible,
        'local_history_excluding_fixed_tokens':work,'local_tool_history_tokens':tool_history}

def ledger_inventory():
    files=[('historical_old_model_trial','openrouter',PROJECT/'outputs/bfcl_trading_v1/results/ledger.json'),
        ('historical_formal_and_probes','openrouter',PROJECT/'outputs/bfcl_trading_minreason_v3/results/ledger.json'),
        ('historical_cache_diagnostic','openrouter',PROJECT/'outputs/bfcl_trading_cache_v8/diagnostics/ledger.json'),
        ('historical_cost_sample','openrouter',PROJECT/'outputs/bfcl_trading_cache_v8/cost_sample/results/ledger.json'),
        ('historical_formal','openrouter',PROJECT/'outputs/bfcl_trading_scene123_v9/batch/results/ledger.json'),
        ('historical_formal','openrouter',PROJECT/'outputs/bfcl_trading_remaining540_v10/batch/results/ledger.json'),
        ('historical_native_formal_and_stage45','openai',PROJECT/'outputs/bfcl_trading_dual_v11/results/ledger.openai.json'),
        ('corrected_rerun','mixed',CAPTURE/'results/ledger.json')]
    records=[];by_response={};seen={}
    for phase,platform,path in files:
        if not path.exists():continue
        for row in read(path)['requests']:
            plat=row.get('platform',platform);rid=row.get('response_id') or row.get('generation_id')
            cost=row.get('accounted_cost_usd') if plat=='openai' or platform=='mixed' else row.get('actual_cost_usd')
            if platform=='mixed' and plat=='openrouter':cost=row.get('accounted_cost_usd')
            # Historical native ledger also contains engineering stage4/5 calls.
            category=phase
            if phase=='historical_native_formal_and_stage45':category='historical_stage45' if not str(row['owner']).startswith('multi_turn_') else 'historical_formal'
            elif 'probe' in str(row['owner']):category='historical_probe'
            key=(plat,rid) if rid else (path.relative_to(PROJECT).as_posix(),row['id'])
            if key in seen:
                assert seen[key]['known_cost_usd']==cost,'Duplicate response with inconsistent billing'
                continue
            u=row.get('usage') or {};pd=u.get('prompt_tokens_details') or {};cd=u.get('completion_tokens_details') or {}
            record={'phase':category,'platform':plat,'ledger_path':path.relative_to(PROJECT).as_posix(),'ledger_id':row['id'],
                'owner':row['owner'],'response_id':rid,'status':row['status'],'known_cost_usd':cost,'unknown_cost':cost is None,
                'reservation_usd_not_actual':row.get('reserved_usd'),'input_tokens':u.get('prompt_tokens'),'output_tokens':u.get('completion_tokens'),
                'reasoning_tokens':cd.get('reasoning_tokens'),'cached_input_tokens':pd.get('cached_tokens'),
                'cache_write_tokens':pd.get('cache_write_tokens'),'total_tokens':u.get('total_tokens'),
                'cost_basis':'usage-times-frozen-price, not invoice' if plat=='openai' else 'OpenRouter reported cost'}
            records.append(record);seen[key]=record
            if rid:by_response[rid]=record
    return records,by_response

def main():
    capture_cli.integrity();plan=read(CAPTURE/'plan.json');counter=make_counter()
    ledger,by_response=ledger_inventory();csvout(OUT/'physical_ledger_requests.csv',ledger)
    allrequests=[];runs=[];mapping=[];protected={};started=time.perf_counter()
    cache=OUT/'metrics_cache';cache.mkdir(exist_ok=True)
    for n,item in enumerate(plan,1):
        cachepath=cache/(item['run_id']+'.json')
        source=PROJECT/item['old_trajectory'] if item['action']!='rerun' else CAPTURE/'results/runs'/item['run_id']/'trajectory.json'
        sourcehash=sha(source)
        if cachepath.exists():
            saved=read(cachepath);assert saved['source_sha256']==sourcehash
            runs.append(saved['run']);allrequests.extend(saved['requests']);mapping.extend(dict(run_id=item['run_id'],**r) for r in saved['source_mapping']);protected.update(saved['source_hashes']);continue
        state,proof=load_state(item);request_rows=[];request_objects=[];trace_sources=[];hashes={source.relative_to(PROJECT).as_posix():sourcehash}
        observed_errors=[];protocol_rejections=0
        for event,actual,rp,canonical in locate(item,state,proof):
            request=read(actual);response=read(rp)
            assert response['id']==event['response']['id']
            canonical_request=read(canonical)
            assert digest(canonical_request)==event.get('request_sha256',digest(canonical_request))
            # Wire cleanup can remove empty metadata only; visible text/tools equal.
            assert vc.normalize(request['messages'])==vc.normalize(canonical_request['messages'])
            local=count_metrics(counter,request);u=response.get('usage') or {};pd=u.get('prompt_tokens_details') or {};cd=u.get('completion_tokens_details') or {}
            lr=by_response.get(response['id']);input_tokens=u.get('prompt_tokens');output_tokens=u.get('completion_tokens')
            row={'run_id':item['run_id'],'task_id':item['task_id'],'scene':item['scene'],'model':item['model'],'variant':item['variant'],
                'repeat':item['repeat'],'request_index':event['request_index'],'user_turn_1based':event['turn']+1,
                'response_id':response['id'],'returned_model':response.get('model'),'returned_provider':response.get('provider'),
                **local,'server_input_tokens':input_tokens,'server_output_tokens':output_tokens,
                'server_cached_input_tokens':pd.get('cached_tokens'),'server_cache_write_tokens':pd.get('cache_write_tokens'),
                'server_reasoning_tokens':cd.get('reasoning_tokens'),'server_total_tokens':u.get('total_tokens'),
                'known_cost_usd':lr.get('known_cost_usd') if lr else None,'platform':lr.get('platform') if lr else None,
                'request_seconds':event.get('request_seconds'),'tool_seconds':event.get('tool_seconds'),
                'actual_tools':event['actual_call_count'],'proposed_tools':len(event['calls']),
                'protocol_rejected':event.get('protocol_rejected',False),
                'actual_request_path':actual.relative_to(PROJECT).as_posix(),'actual_response_path':rp.relative_to(PROJECT).as_posix(),
                'request_sha256':sha(actual),'response_sha256':sha(rp),'source_uses_wire_file':actual.name=='wire_request.json'}
            request_rows.append(row);request_objects.append(request)
            for p in (actual,rp,canonical):hashes[p.relative_to(PROJECT).as_posix()]=sha(p)
            trace_sources.append({'request_index':event['request_index'],'request':row['actual_request_path'],'response':row['actual_response_path'],
                                  'request_sha256':row['request_sha256'],'response_sha256':row['response_sha256']})
            protocol_rejections+=bool(event.get('protocol_rejected'))
            observed_errors.extend((event['request_index'],redact(out)[:240]) for out in event['outputs'] if isinstance(out,str) and out.startswith('Error during execution:'))
        point=breakpoint(state['events'],lambda i:request_objects[i],counter)
        terminal=counter.count(state['messages']);actual_calls=sum(e['actual_call_count'] for e in state['events'])
        if terminal<=1200:point.update(eligible=False,reason='terminal_history_not_gt1200')
        point['actual_calls']=actual_calls
        first=request_rows[0];last=request_rows[-1]
        run={'run_id':item['run_id'],'task_id':item['task_id'],'scene':item['scene'],'model':item['model'],'variant':item['variant'],
            'repeat':item['repeat'],'origin':'corrected_rerun' if item['action']=='rerun' else 'compatible_historical_reuse',
            'model_decision_rounds':len(state['events']),'actual_tool_calls':actual_calls,'protocol_rejection_rounds':protocol_rejections,
            'observed_tool_error_count':len(observed_errors),'first_tool_error_request':observed_errors[0][0] if observed_errors else None,
            'first_tool_error_visible_excerpt':observed_errors[0][1] if observed_errors else None,
            'terminal_tool_history_tokens':terminal,'checkpoint_eligible':point['eligible'],'checkpoint_reason':point['reason'],
            'checkpoint_request_index_0based':point.get('request_index'),'checkpoint_before_actual_call_number':point.get('before_actual_call_number'),
            'checkpoint_remaining_actual_calls':point.get('remaining_actual_calls'),'checkpoint_tool_history_tokens':point.get('checkpoint_history_tokens'),
            'checkpoint_MD_fallback':point.get('md_fallback_used'),'source_trajectory_sha256':sourcehash,
            'max_request_tool_history_tokens':max(r['local_tool_history_tokens'] for r in request_rows),
            'max_request_history_tokens':max(r['local_history_excluding_fixed_tokens'] for r in request_rows),
            'max_local_visible_input_tokens':max(r['local_visible_full_input_tokens'] for r in request_rows),
            'max_server_input_tokens':max((r['server_input_tokens'] for r in request_rows if r['server_input_tokens'] is not None),default=None)}
        for prefix,r in [('first',first),('last',last),('checkpoint',request_rows[point['request_index']] if point.get('request_index') is not None else {})]:
            for key in ('local_history_excluding_fixed_tokens','local_tool_history_tokens','local_fixed_input_tokens','local_fixed_system_tokens','local_fixed_tool_definition_tokens','local_visible_full_input_tokens','server_input_tokens'):
                run[prefix+'_'+key]=r.get(key)
        for key in ('server_input_tokens','server_output_tokens','server_cached_input_tokens','server_cache_write_tokens','server_reasoning_tokens','server_total_tokens','request_seconds','tool_seconds'):
            values=[r[key] for r in request_rows];known=[v for v in values if isinstance(v,(int,float))]
            run[key+'_known_sum']=sum(known) if known else None;run[key+'_coverage']=f'{len(known)}/{len(values)}'
        costs=[r['known_cost_usd'] for r in request_rows]
        run['logical_requests_known_cost_usd']=str(sum((Decimal(v) for v in costs if v is not None),Decimal(0)))
        run['logical_requests_cost_coverage']=f'{sum(v is not None for v in costs)}/{len(costs)}'
        result={'source_sha256':sourcehash,'run':run,'requests':request_rows,'source_mapping':trace_sources,'source_hashes':hashes}
        save(cachepath,result);runs.append(run);allrequests.extend(request_rows);mapping.extend(dict(run_id=item['run_id'],**r) for r in trace_sources);protected.update(hashes)
        counter.encoded.cache_clear()
        if n%20==0:print(f'actual request/Qwen counting {n}/600, {time.perf_counter()-started:.1f}s',flush=True)
    csvout(OUT/'history_per_run600.csv',runs);csvout(OUT/'history_per_request.csv',allrequests);csvout(OUT/'source_request_mapping.csv',mapping)
    save(OUT/'actual_source_hashes.json',protected)
    distribution=[]
    for model in ('muse','qwen','gpt','gemini','haiku55'):
        for variant in ('base','long_context'):
            rr=[r for r in runs if r['model']==model and r['variant']==variant]
            assert len(rr)==60
            for metric in ('max_request_tool_history_tokens','max_request_history_tokens','terminal_tool_history_tokens',
                'first_local_fixed_input_tokens','first_local_fixed_tool_definition_tokens','first_local_fixed_system_tokens',
                'checkpoint_tool_history_tokens','checkpoint_local_history_excluding_fixed_tokens','max_server_input_tokens'):
                vals=[r[metric] for r in rr];stats=distributions(vals)
                distribution.append({'model':model,'variant':variant,'metric':metric,**stats,'runs':60,'task_conditions':20,
                    'proportion_le1200':sum(v<=1200 for v in vals if v is not None)/stats['n'] if stats['n'] else None,
                    'proportion_below8192':sum(v<8192 for v in vals if v is not None)/stats['n'] if stats['n'] else None})
    csvout(OUT/'history_distributions.csv',distribution)
    # Aggregate physical cost and usage. Cache input remains a subset of input.
    fee=[]
    for phase,plat in dict.fromkeys((r['phase'],r['platform']) for r in ledger):
        rr=[r for r in ledger if r['phase']==phase and r['platform']==plat]
        row={'phase':phase,'platform':plat,'physical_requests':len(rr),
             'known_cost_lower_bound_usd':str(sum((Decimal(r['known_cost_usd']) for r in rr if r['known_cost_usd'] is not None),Decimal(0))),
             'unknown_cost_requests':sum(r['unknown_cost'] for r in rr),
             'unknown_reservations_not_actual_usd':str(sum((Decimal(r['reservation_usd_not_actual'] or 0) for r in rr if r['unknown_cost']),Decimal(0)))}
        for key in ('input_tokens','output_tokens','reasoning_tokens','cached_input_tokens','cache_write_tokens','total_tokens'):
            vals=[r[key] for r in rr if isinstance(r[key],int)];row[key+'_known']=sum(vals) if vals else None;row[key+'_coverage']=f'{len(vals)}/{len(rr)}'
        fee.append(row)
    csvout(OUT/'cost_by_phase_platform.csv',fee)
    corrected=[r for r in ledger if r['phase']=='corrected_rerun'];actual=read(CAPTURE/'results/status.json')
    assert len(corrected)==actual['new_requests']==2484
    assert sum(r['unknown_cost'] for r in corrected)==1
    assert sum((Decimal(r['known_cost_usd']) for r in corrected if r['known_cost_usd'] is not None),Decimal(0))==Decimal(actual['known_cost_lower_bound_usd'])
    save(OUT/'metrics_validation.json',{'runs':len(runs),'unique_runs':len({r['run_id'] for r in runs}),
        'matched_real_requests':len(allrequests),'counter':'Qwen3.8-27B official HF/template at frozen revision; NOT native billing',
        'histogram_object':'max visible tool-history across actual requests per trajectory; 60 Base+60 Long/model',
        'repetitions_not_independent_tasks':True,'protocol_tool_history':'template(full visible messages,tools=[])-template(remove calls/observations,tools=[])',
        'nonfixed_history':'template(messages without system/developer, tools=[]), including generation/message wrappers',
        'fixed_input':'full visible Qwen rendering with actual tools minus nonfixed history; system/tools telescoping deltas',
        'usage_distinct_from_local_tokens':True,'new_physical_requests':2484,'new_unknown_cost_requests':1,
        'new_known_cost_lower_bound_usd':actual['known_cost_lower_bound_usd'],'paid_calls_this_analysis':0,'seconds':time.perf_counter()-started})
    print(json.dumps(read(OUT/'metrics_validation.json'),ensure_ascii=False))

if __name__=='__main__':main()
