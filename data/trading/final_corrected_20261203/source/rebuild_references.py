"""Select without scores; verify all eligible prefixes, reuse identical graphs."""
import collections,copy,shutil,socket,time
from shared import *
socket.socket.connect=lambda *a,**k:(_ for _ in ()).throw(RuntimeError('Offline graph rebuilding: networking disabled'))

def main():
    capture_cli.integrity();plan=read(CAPTURE/'plan.json');metrics={r['run_id']:r for r in rows(OUT/'history_per_run600.csv')}
    grades={r['run_id']:r for r in rows(OUT/'formal600_corrected.csv')};groups=collections.defaultdict(list)
    for item in plan:groups[(item['task_id'],item['model'])].append(item)
    references=[];manifest=[];counter=make_counter();started=time.perf_counter()
    for number,((tid,model),items) in enumerate(groups.items(),1):
        candidates=[]
        for item in items:
            r=metrics[item['run_id']]
            candidates.append({'run_id':item['run_id'],'task_id':tid,'model':model,'repeat':item['repeat'],
                'eligible':r['checkpoint_eligible']=='True','reason':r['checkpoint_reason'],
                'terminal_history_tokens':int(r['terminal_tool_history_tokens']),'actual_calls':int(r['actual_tool_calls']),
                'request_index':int(r['checkpoint_request_index_0based']) if r['checkpoint_request_index_0based'] else None,
                'checkpoint_history_tokens':int(r['checkpoint_tool_history_tokens']) if r['checkpoint_tool_history_tokens'] else None,
                'remaining_actual_calls':int(r['checkpoint_remaining_actual_calls']) if r['checkpoint_remaining_actual_calls'] else None})
        selected=choose(candidates);dest=OUT/'references'/f'{tid}__{model}';done=dest/'validation.json'
        if selected is None:
            references.append({'task_id':tid,'model':model,'status':'no_eligible_repeat','selected_run_id':None,
                'reasons':'|'.join(sorted({r['reason'] for r in candidates})),'graph_count':0})
            continue
        if done.exists():
            validation=read(done);assert validation['selection']==selected
            references.append(validation['reference']);manifest.extend(validation['graphs']);continue
        item=next(i for i in items if i['run_id']==selected['run_id']);state=capture.get_state(item)
        index=selected['request_index'];events=state['events'];assert len(events)>index
        source=capture.event_request(item,events[index]);cfg=read(CAPTURE/'config.json');m=next(m for m in cfg['models'] if m['alias']==model)
        request=capture.net.build_request(m,capture.canonical_messages(source['messages']),source['tools'],cfg)
        assert counter.count(request['messages'])==selected['checkpoint_history_tokens']>1200
        env=Environment(task(tid),item['environment_seed'])
        for event in events[:index]:
            assert env.snapshot()==event['state_before']
            result=apply_calls(env,event['calls']);assert result['outputs']==event['outputs'] and env.snapshot()==event['state_after']
        snapshot=events[index]['state_before'];assert env.snapshot()==snapshot
        clone=Environment(task(tid),item['environment_seed']);clone.restore(snapshot);assert clone.snapshot()==snapshot
        first=apply_calls(env,events[index]['calls']);second=apply_calls(clone,events[index]['calls'])
        assert first==second and first['outputs']==events[index]['outputs'] and first['state_after']==events[index]['state_after']
        # Snapshot is captured BEFORE that validation call; validation occurs only
        # in independent simulated environments, never in a paid continuation.
        save(dest/'checkpoint.json',{'task_id':tid,'model':model,'source_run_id':item['run_id'],'selection':selected,
            'request':request,'environment':snapshot,'turn':events[index]['turn'],'environment_seed':item['environment_seed'],
            'prefix_decoded':[[e['expressions'] if 'expressions' in e else _expressions(e,env) for e in events[:index] if e['turn']==turn] for turn in range(len(task(tid)['question']))],
            'current_turn_completed_decisions':sum(e['turn']==events[index]['turn'] for e in events[:index]),
            'source_trajectory_sha256':metrics[item['run_id']]['source_trajectory_sha256'],
            'request_index_0based':index,'request_contains_only_already_visible_turns':True,
            'restored_state_and_RNG_equal':True,'prefix_and_next_call_outputs_equal':True})
        ref={'task_id':tid,'model':model,'status':'validated','selected_run_id':item['run_id'],'repeat':selected['repeat'],
            'terminal_tool_history_tokens':selected['terminal_history_tokens'],'checkpoint_tool_history_tokens':selected['checkpoint_history_tokens'],
            'breakpoint_request_1based':index+1,'remaining_actual_calls':selected['remaining_actual_calls'],'graph_count':3,
            'official_success_descriptive_only':grades[item['run_id']]['official_success'],
            'checkpoint_path':(dest/'checkpoint.json').relative_to(OUT).as_posix(),'environment_sha256':digest(snapshot),
            'request_sha256':digest(request),'prefix_replay_restore_next_call_pass':True}
        graphs=[]
        old=CAPTURE/'results/references'/f'{tid}__{model}'
        same=False
        if (old/'checkpoint.json').exists():
            previous=read(old/'checkpoint.json');same=previous['source_run_id']==item['run_id'] and previous['selection']['request_index']==index and previous['environment']==snapshot and previous['request']==request
        for method in ('st','event','evidence'):
            oldfile=old/(method+'.json');reuse=same and oldfile.exists()
            if reuse:
                graph=read(oldfile);assert graph['provenance']['visible_history_sha256']==digest(request['messages'])
                target=dest/(method+'.json');target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(oldfile,target)
            else:
                import common
                graph=common.graph_request(request,method);save(dest/(method+'.json'),graph)
            assert graph['provenance']['rendered_request_was_sent'] is False
            assert graph['provenance']['visible_history_sha256']==digest(request['messages'])
            (dest/(method+'.txt')).write_text(graph['memory_text'],encoding='utf-8')
            save(dest/(method+'.rendered_request.json'),graph['rendered_request'])
            memory_tokens=len(counter.tokenizer.encode(graph['memory_text'],add_special_tokens=False).ids)
            normalized=__import__('vendor_vehicle_history_counter').normalize(graph['rendered_request']['messages'])
            rendered=counter.template.render(messages=normalized,tools=graph['rendered_request'].get('tools') or [],enable_thinking=False,preserve_thinking=False,add_generation_prompt=True,add_vision_id=False)
            row={'task_id':tid,'model':model,'selected_run_id':item['run_id'],'method':method,'status':'generated_not_executed',
                'graph_path':(dest/(method+'.json')).relative_to(OUT).as_posix(),
                'memory_path':(dest/(method+'.txt')).relative_to(OUT).as_posix(),
                'rendered_request_path':(dest/(method+'.rendered_request.json')).relative_to(OUT).as_posix(),
                'graph_sha256':sha(dest/(method+'.json')),'visible_history_sha256':digest(request['messages']),
                'memory_text_Qwen_tokens':memory_tokens,'source_tool_history_Qwen_tokens':selected['checkpoint_history_tokens'],
                'memory_to_tool_history_ratio':memory_tokens/selected['checkpoint_history_tokens'],
                'rendered_visible_Qwen_input_tokens':len(counter.tokenizer.encode(rendered,add_special_tokens=False).ids),
                'server_native_graph_input_tokens':None,'rendered_request_actually_sent':False,'unchanged_graph_reused':reuse}
            graphs.append(row)
        save(dest/'validation.json',{'selection':selected,'reference':ref,'graphs':graphs,
            'full_visible_prefix_replay_verified':True,'snapshot_restore_RNG_verified':True,'next_call_old_and_two_restores_equal':True})
        references.append(ref);manifest.extend(graphs);counter.encoded.cache_clear()
        if number%10==0:print(f'reference verification {number}/200, {len(manifest)} graphs',flush=True)
    csvout(OUT/'references200.csv',references);csvout(OUT/'graph_manifest.csv',manifest);csvout(OUT/'graph_tokens.csv',manifest)
    selected75=[];quota=[]
    for model in ('muse','qwen','gpt','gemini','haiku55'):
        pool=[r for r in references if r['model']==model and r['status']=='validated']
        pool.sort(key=lambda r:(-r['terminal_tool_history_tokens'],-int(metrics[r['selected_run_id']]['actual_tool_calls']),r['task_id']))
        chosen=pool[:15];selected75.extend(chosen);quota.append({'model':model,'candidate_groups':40,'eligible_groups':len(pool),'target':15,'selected':len(chosen),'shortfall':max(0,15-len(chosen))})
    csvout(OUT/'selected_BFCL75_or_shortfall.csv',selected75);csvout(OUT/'reference_quota.csv',quota)
    save(OUT/'references_validation.json',{'candidate_groups':200,'valid_checkpoints':sum(r['status']=='validated' for r in references),
        'restore_verified':sum(r['status']=='validated' for r in references),'ineligible':sum(r['status']!='validated' for r in references),
        'graphs':len(manifest),'reused_unchanged_graphs':sum(r['unchanged_graph_reused'] for r in manifest),
        'new_graphs':sum(not r['unchanged_graph_reused'] for r in manifest),'selected_for_team':len(selected75),
        'team_quota_met':all(q['shortfall']==0 for q in quota),'no_score_based_reference_selection':True,'paid_graph_continuations':0,
        'original_raw_artifacts_overwritten':False,'seconds':time.perf_counter()-started})
    print(json.dumps(read(OUT/'references_validation.json'),ensure_ascii=False))

def _expressions(event,env):
    # Historical decoded expressions can be reconstructed without executing a
    # tool: names/kwargs checked exactly as the frozen simulator does.
    result=[]
    for call in event['calls']:
        f=call['function']
        try:args=json.loads(f['arguments'])
        except (ValueError,TypeError):continue
        if f['name'] in env.methods and isinstance(args,dict) and all(k.isidentifier() and not k.startswith('_') for k in args):
            result.append(f['name']+'('+','.join(k+'='+repr(v) for k,v in args.items())+')')
    return result

if __name__=='__main__':main()
