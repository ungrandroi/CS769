"""Versioned collector, legacy observations and official evaluator stay separate."""
import copy, csv, json, os, time, traceback, contextlib
from pathlib import Path
from bootstrap import *
from policy import apply_calls, visible_assistant, breakpoint, choose
from history_counter import make_counter
import transport_v2 as net
read=net.read;dump=net.dump

@contextlib.contextmanager
def batch_lock():
    import msvcrt
    p=HERE/'batch.lock'
    with p.open('a+b') as f:
        if p.stat().st_size==0:f.write(b'0');f.flush()
        f.seek(0)
        try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:raise net.Pause('Another corrected collector holds the batch lock')
        try:yield
        finally:f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)

def canonical_messages(items):
    result=copy.deepcopy(items)
    for m in result:
        # Cache annotations alter neither visible text nor simulator input.
        if isinstance(m.get('content'),list) and all(x.get('type')=='text' for x in m['content']):
            m['content']=''.join(x.get('text','') for x in m['content'])
    return result

def load_legacy(item):
    folder=(PROJECT/item['old_trajectory']).parent
    if filehash(folder/'trajectory.json')!=item['old_trajectory_sha256']:raise net.Pause('Old source changed')
    state=read(folder/'trajectory.json')
    from repair import restore_request_snapshots
    events,proof=restore_request_snapshots(folder,state['events'],task(item['task_id']))
    for event in events:
        event['actual_call_count']=sum(bool(c.get('function',{}).get('name')) for c in event['calls'])
        # Old supported expressions are recorded in decoded. Ambiguous malformed
        # calls are not silently treated as actual named invocations.
        if len(event['calls'])>1:raise net.Pause('A multi-call legacy run cannot be imported')
        for call in event['calls']:
            f=call.get('function',{})
            try:args=json.loads(f.get('arguments',''))
            except (ValueError,TypeError):event['actual_call_count']=0;continue
            if f.get('name') not in {x['function']['name'] for x in events[0]['request']['tools']} or not isinstance(args,dict):event['actual_call_count']=0
    state['events']=events
    # Reconstruct terminal history from the last real request plus its response
    # and observations. Never trust old event.request snapshots or future turns.
    final=events[-1];messages=copy.deepcopy(final['request']['messages']);messages.append(visible_assistant(final['response']))
    messages.extend({'role':'tool','tool_call_id':c['id'],'content':out} for c,out in zip(final['calls'],final['outputs']))
    state['messages']=messages
    return state,proof

def import_legacy(item):
    dest=HERE/'results/runs'/item['run_id']
    if (dest/'summary.json').exists():return
    state,proof=load_legacy(item)
    dump(dest/'reuse.json',{'source':item['old_trajectory'],'sha256':item['old_trajectory_sha256'],
                          'observational_not_retroactive_enforcement':True,'real_request_reconstruction':proof,
                          'legacy_transport_and_settings_preserved':True})
    # The source remains external and immutable; copied summary distinguishes it.
    dump(dest/'summary.json',{'run_id':item['run_id'],'task_id':item['task_id'],'model':item['model'],
        'repeat':item['repeat'],'official_success':item['old_official_success']=='True',
        'stop_reason':item['old_stop_reason'],'origin':'compatible_historical_observation',
        'requests':len(state['events']),'actual_tool_calls':sum(e['actual_call_count'] for e in state['events']),
        'source':item['old_trajectory'],'new_paid_requests':0})

def run_case(item,model,send=net.send):
    dest=HERE/'results/runs'/item['run_id'];sp=dest/'summary.json';progress=dest/'progress.json'
    if sp.exists():return
    cfg=read(HERE/'config.json');t=task(item['task_id']);env=Environment(t,item['environment_seed'])
    if progress.exists():
        state=read(progress);env.restore(state['environment'])
        if env.snapshot()!=state['environment']:raise net.Pause('Checkpoint restore mismatch')
    else:
        state={'messages':copy.deepcopy(t['question'][0]),'turn':0,'turn_decisions':0,
               'decoded':[[] for _ in t['question']],'events':[],'environment':env.snapshot(),'elapsed_seconds':0}
        dump(progress,state)
    reason='complete'
    while state['turn']<len(t['question']):
        if (HERE/'PAUSE_AFTER_TASK').exists() and not state['events']:raise net.Pause('Pause marker prevents starting another task')
        if state['turn_decisions']>=cfg['max_decisions_per_user_turn']:
            reason='max_64_decisions_per_user_turn';break
        index=len(state['events']);folder=dest/'requests'/f'{index+1:04d}'
        body=net.build_request(model,state['messages'],tools_for(t),cfg)
        print(f"{item['run_id']} user {state['turn']+1}/{len(t['question'])} request {index+1} decision {state['turn_decisions']+1}/64",flush=True)
        # Persist complete pre-tool state first. On restart send() reuses a saved
        # response; only uncommitted simulated tools are re-applied to this saved
        # state. Completed event checkpoints never re-execute their tools.
        dump(progress,state)
        response,http_seconds=send(model,body,folder,item['run_id'])
        message=visible_assistant(response);calls=message.get('tool_calls') or []
        began=time.perf_counter();result=apply_calls(env,calls);tool_seconds=time.perf_counter()-began
        row={'request_index':index+1,'turn':state['turn'],'request_path':folder.relative_to(HERE).as_posix(),
             'request_sha256':digest(body),'response':copy.deepcopy(response),'calls':copy.deepcopy(calls),
             **result,'request_seconds':http_seconds,'tool_seconds':tool_seconds}
        state['messages'].append(message)
        state['messages'].extend({'role':'tool','tool_call_id':c['id'],'content':out} for c,out in zip(calls,result['outputs']))
        state['decoded'][state['turn']].append(result['expressions']);state['events'].append(row)
        state['turn_decisions']+=1;state['environment']=env.snapshot();state['elapsed_seconds']+=http_seconds+tool_seconds
        if not calls:
            state['turn']+=1;state['turn_decisions']=0
            if state['turn']<len(t['question']):state['messages'].extend(copy.deepcopy(t['question'][state['turn']]))
        dump(progress,state)
    dump(dest/'trajectory.json',state);dump(dest/'trajectory.share.json',redact(state))
    try:
        score=official_score(t,state['decoded']);dump(dest/'official_score.json',score)
        success=bool(score['valid']);error=None
    except Exception:
        success=None;error=redact(traceback.format_exc());dump(dest/'score_error.json',{'traceback':error})
    dump(sp,{'run_id':item['run_id'],'task_id':item['task_id'],'model':item['model'],'repeat':item['repeat'],
        'origin':'corrected_rerun','stop_reason':reason,'official_success':success,'score_error':error,
        'requests':len(state['events']),'actual_tool_calls':sum(e['actual_call_count'] for e in state['events']),
        'protocol_rejection_rounds':sum(e['protocol_rejected'] for e in state['events']),
        'elapsed_seconds':state['elapsed_seconds'],'model_id':model['id'],'provider':model['provider_tag'],
        'config_sha256':filehash(HERE/'config.json')})

def get_state(item):
    if item['action']!='rerun':return load_legacy(item)[0]
    return read(HERE/'results/runs'/item['run_id']/'trajectory.json')

def event_request(item,event):
    if 'request' in event:return copy.deepcopy(event['request'])
    logical=HERE/event['request_path'];candidates=sorted((logical/'attempts').glob('*/response.json'))
    matched=[p.parent/'request.json' for p in candidates if read(p).get('id')==event['response'].get('id')]
    if len(matched)!=1:raise net.Pause('Cannot uniquely locate actual saved request')
    body=read(matched[0])
    if digest(body)!=event['request_sha256']:raise net.Pause('Request hash mismatch')
    return body

def process_references():
    counter=make_counter();plan=read(HERE/'plan.json');groups={}
    for item in plan:groups.setdefault((item['task_id'],item['model']),[]).append(item)
    refs=[]
    for (tid,alias),items in groups.items():
        dest=HERE/'results/references'/f'{tid}__{alias}'
        if (dest/'validation.json').exists():refs.append(read(dest/'validation.json'));continue
        if not all((HERE/'results/runs'/i['run_id']/'summary.json').exists() for i in items):
            refs.append({'task_id':tid,'model':alias,'status':'waiting_for_three_terminal_runs'});continue
        if any(read(HERE/'results/runs'/i['run_id']/'summary.json')['official_success'] is None for i in items):
            refs.append({'task_id':tid,'model':alias,'status':'scoring_exception_requires_offline_repair'});continue
        candidates=[];states={}
        for item in items:
            state=get_state(item);states[item['run_id']]=state
            final=counter.count(state['messages'])
            point=breakpoint(state['events'],lambda n:event_request(item,state['events'][n]),counter)
            candidate={**point,'run_id':item['run_id'],'task_id':tid,'model':alias,'repeat':item['repeat'],
                       'terminal_history_tokens':final}
            if final<=1200:candidate.update(eligible=False,reason='terminal_history_not_gt1200')
            candidates.append(candidate)
        selected=choose(candidates);dump(dest/'candidates.json',candidates)
        if selected is None:
            row={'task_id':tid,'model':alias,'status':'no_eligible_repeat','reasons':[c['reason'] for c in candidates]}
            dump(dest/'validation.json',row);refs.append(row);continue
        item=next(i for i in items if i['run_id']==selected['run_id']);state=states[item['run_id']]
        index=selected['request_index'];events=state['events'];source_request=event_request(item,events[index])
        cfg=read(HERE/'config.json') if (HERE/'config.json').exists() else read(Path(__file__).parent/'config.json')
        model=next(m for m in cfg['models'] if m['alias']==alias)
        req=net.build_request(model,canonical_messages(source_request['messages']),source_request['tools'],cfg)
        # Replay only already-visible tools and compare every observation/state.
        env=Environment(task(tid),item['environment_seed'])
        for event in events[:index]:
            before=event['state_before'];expected=event['state_after']
            if env.snapshot()!=before:raise net.Pause('Reference replay pre-state mismatch')
            result=apply_calls(env,event['calls'])
            if result['outputs']!=event['outputs'] or env.snapshot()!=expected:raise net.Pause('Reference replay output/post-state mismatch')
        expected=events[index]['state_before']
        if env.snapshot()!=expected:raise net.Pause('Breakpoint state mismatch')
        clone=Environment(task(tid),item['environment_seed']);clone.restore(expected)
        if clone.snapshot()!=expected:raise net.Pause('Breakpoint restore mismatch')
        aa=apply_calls(env,events[index]['calls']);bb=apply_calls(clone,events[index]['calls'])
        if aa!=bb or aa['outputs']!=events[index]['outputs'] or aa['state_after']!=events[index]['state_after']:
            raise net.Pause('Breakpoint next-call output/state validation mismatch')
        dump(dest/'checkpoint.json',{'selection':selected,'request':req,'environment':expected,
             'executed_actual_calls':sum(e.get('actual_call_count',len(e['calls'])) for e in events[:index]),
             'turn':events[index]['turn'],'source_run_id':item['run_id'],'future_information_in_request':False,
             'source_canonical_request':source_request,'current_frozen_route_applied_without_visible_text_change':True,
             'task_remaining_questions_not_in_model_input':True})
        # Upstream real graph implementations and pins are retained. Graphs are
        # generated from precisely this request, never the terminal history.
        import common
        for method in ('st','event','evidence'):
            graph=common.graph_request(req,method)
            graph['counting'].update(qwen_template_history_tokens=selected['checkpoint_history_tokens'],
                                     local_qwen_memory_text_tokens=len(counter.tokenizer.encode(graph['memory_text'],add_special_tokens=False).ids),
                                     local_not_server_usage=True)
            dump(dest/(method+'.json'),graph);dump(dest/(method+'.share.json'),redact(graph))
        row={'task_id':tid,'model':alias,'status':'validated','selected_run':item['run_id'],
             'checkpoint':selected,'graphs':3,'replay_and_restore_outputs_and_state_equal':True}
        dump(dest/'validation.json',row);refs.append(row)
    dump(HERE/'results/references.json',refs)
    chosen=[];quota={}
    for alias in ('muse','qwen','gpt','gemini','haiku55'):
        pool=[r for r in refs if r['model']==alias and r['status']=='validated']
        pool.sort(key=lambda r:(-r['checkpoint']['terminal_history_tokens'],-r['checkpoint']['actual_calls'],r['task_id']))
        quota[alias]={'eligible_cases':len(pool),'target':15,'missing':max(0,15-len(pool))}
        chosen.extend(pool[:15])
    complete=all(r['status']!='waiting_for_three_terminal_runs' for r in refs) and all(q['missing']==0 for q in quota.values())
    dump(HERE/'results/selected_BFCL75.json',{'complete':complete,'quota':quota,'selected':chosen,
         'partial_not_final':not complete,'AppWorld50_not_in_this_trading_scope':True,
         'no_new_questions_or_favourable_score_selection':True})
    return refs

def report():
    plan=read(HERE/'plan.json');rows=[]
    for item in plan:
        folder=HERE/'results/runs'/item['run_id'];path=folder/'summary.json'
        s=read(path) if path.exists() else {}
        status=('scoring_exception' if s.get('official_success') is None else 'official_success' if s['official_success'] else 'official_failure') if s else ('interrupted_or_paused' if (folder/'progress.json').exists() else 'not_run')
        rows.append({k:item[k] for k in ('run_id','task_id','scene','variant','model','repeat','action')}|{'status':status,**s})
    out=HERE/'results';out.mkdir(exist_ok=True)
    fields=list(dict.fromkeys(k for r in rows for k in r))
    with (out/'results.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)
    ledger=read(out/'ledger.json')['requests'] if (out/'ledger.json').exists() else []
    status={'planned':600,'rerun_planned':sum(i['action']=='rerun' for i in plan),
            'historical_reuse_planned':sum(i['action']!='rerun' for i in plan),
            'scored':sum(r['status'] in ('official_success','official_failure') for r in rows),
            'success':sum(r['status']=='official_success' for r in rows),'failure':sum(r['status']=='official_failure' for r in rows),
            'not_run':sum(r['status']=='not_run' for r in rows),'interrupted_or_paused':sum(r['status']=='interrupted_or_paused' for r in rows),
            'new_requests':len(ledger),'known_cost_lower_bound_usd':str(sum((net.Decimal(r['accounted_cost_usd']) for r in ledger if r.get('accounted_cost_usd') is not None),net.Decimal(0))),
            'unknown_cost_requests':sum(r.get('accounted_cost_usd') is None for r in ledger),
            'old_scores_not_relabelled':True,'keys_set':{k:bool(os.environ.get(k)) for k in ('OPENAI_API_KEY','OPENROUTER_API_KEY')}}
    dump(out/'status.json',status)
    (out/'REPORT.md').write_text('# BFCL证券交易修正版状态\n\n旧结果保持历史身份；本轮采用新单工具执行、Qwen差分长度和严格断点门槛。\n\n```json\n'+json.dumps(status,ensure_ascii=False,indent=2)+'\n```\n\n实际费用为已知下界，未知不按零结算；缓存输入是输入子集。新旧配置不合并为同条件成功率。\n',encoding='utf-8')
    return status
