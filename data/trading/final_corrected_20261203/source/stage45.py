"""New GPT-only 5x8 engineering pilot. Offline prepare; explicit --paid to run.

No old continuation scores are imported. Real upstream graph/edit utilities
and the repaired decoded-evidence editor view are reused with source hashes.
"""
import argparse,ast,contextlib,copy,functools,importlib.util,os,socket,time,traceback,types
from shared import *
import transport_v2 as net
ROOT=OUT/'stage45_rerun'
SCENES=(123,124,129,135,119)
GROUPS=('identity','st_v0','event_v0','evidence_v0','st_delete1','event_delete1','evidence_delete1','summary')
PILOT=PROJECT/'outputs/bfcl_gpt_stage45_smoke_v1/pilot.py'
ADAPTER=PROJECT/'outputs/bfcl_gpt_stage45_smoke_v1/revisions/r1/resume.py'

def source_function(path,name,namespace):
    tree=ast.parse(Path(path).read_text(encoding='utf-8-sig'));node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==name)
    exec(compile(ast.fix_missing_locations(ast.Module(body=[node],type_ignores=[])),str(path),'exec'),namespace)
    return namespace[name]
def assigned_literal(function,name):
    tree=ast.parse(PILOT.read_text(encoding='utf-8-sig'));func=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==function)
    node=next(n for n in ast.walk(func) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id==name for t in n.targets))
    return ast.literal_eval(node.value)

import common
_namespace={'copy':copy,'json':json,'p':types.SimpleNamespace(c=common)}
batch_candidates=source_function(PILOT,'batch_candidates',_namespace)
delete_batch=source_function(PILOT,'delete_batch',_namespace)
decoded_graph_view=source_function(ADAPTER,'decoded_graph_view',_namespace)
EDITOR_INSTRUCTIONS=assigned_literal('edit_one','instructions')
SUMMARY_INSTRUCTIONS=assigned_literal('summarize','system')

def config():return read(ROOT/'config.json')
def model():return next(m for m in config()['models'] if m['alias']=='gpt')
def case(scene):return read(ROOT/'cases'/str(scene)/'case.json')
def checkpoint(scene):return read(OUT/case(scene)['checkpoint_path'])
@functools.lru_cache(maxsize=1)
def text_counter():return make_counter()
def text_tokens(text):return len(text_counter().tokenizer.encode(text,add_special_tokens=False).ids)
def body(messages,tools,output=4096):
    cfg=copy.deepcopy(config());cfg['max_output_tokens']=output
    result=net.build_request(model(),messages,tools,cfg)
    if not tools:
        for key in ('tools','tool_choice','parallel_tool_calls'):result.pop(key,None)
    return result

def source_graph(scene,method):
    cp=checkpoint(scene);folder=(OUT/case(scene)['checkpoint_path']).parent
    return read(folder/(method+'.json'))

def editor_body(scene,method,feedback=None):
    graph=source_graph(scene,method);source=checkpoint(scene)['request'];options=read(ROOT/'cases'/str(scene)/'legal_operations.json')[method]
    payload={'visible_history':source['messages'],'tools':source['tools'],'current_graph':decoded_graph_view(graph['graph'],method),
             'delivered_memory':graph['memory_text'],'declared_operations':options,
             'original_tool_history_local_tokens':case(scene)['checkpoint_tool_history_tokens'],
             'current_memory_local_tokens':text_tokens(graph['memory_text']),
             'counting':'frozen Qwen3.8-27B text/template local count; actual billing usage logged separately'}
    return body([{'role':'system','content':EDITOR_INSTRUCTIONS},{'role':'user','content':json.dumps(payload,ensure_ascii=False)}]+(feedback or []),[],4096)

def summary_body(scene):
    source=checkpoint(scene)['request'];payload={'visible_history':source['messages'],'tools':source['tools'],
        'tool_history_local_tokens':case(scene)['checkpoint_tool_history_tokens']}
    return body([{'role':'system','content':SUMMARY_INSTRUCTIONS},{'role':'user','content':json.dumps(payload,ensure_ascii=False)}],[],8192)

def prepare():
    if (ROOT/'freeze.json').exists():integrity();return
    ROOT.mkdir(exist_ok=True);cfg=read(CAPTURE/'config.json');cfg.update(version='bfcl-gpt-corrected-stage45-v1-20261203',
        parent_capture_sha256=sha(CAPTURE/'freeze.json'),groups=list(GROUPS),scenes=list(SCENES),continuations_per_group=1,
        engineering_pilot_not_full_stage45_protocol=True,max_run_elapsed_seconds=1800,
        summary_max_output_tokens=8192,editor_max_output_tokens=4096,
        old40_results_imported=False,continuation_turn_budget_includes_prefix_decisions=True,
        original_successful_reference_requirement_retained=True)
    save(ROOT/'config.json',cfg)
    refs={r['task_id']:r for r in rows(OUT/'references200.csv') if r['model']=='gpt'}
    grades={r['run_id']:r for r in rows(OUT/'formal600_corrected.csv')};plan=[];compat=[];capacities=[]
    oldrows=rows(PROJECT/'outputs/bfcl_gpt_stage45_fivecases_v3/analysis/completed40/results40_verified.csv')
    for scene in SCENES:
        tid=f'multi_turn_long_context_{scene}';ref=refs[tid];directory=ROOT/'cases'/str(scene);directory.mkdir(parents=True,exist_ok=True)
        reasons=[]
        if ref['status']!='validated':reasons.append('new_reference_has_no_eligible_checkpoint')
        elif grades[ref['selected_run_id']]['official_success']!='True':reasons.append('current_length_selected_reference_not_official_successful_no_score_based_replacement')
        oldcase=read(PROJECT/'outputs/bfcl_gpt_stage45_selected_v2/case.json') if scene==123 else read(PROJECT/f'outputs/bfcl_gpt_stage45_fivecases_v3/cases/{scene}/case.json')
        meta={'scene':scene,'task_id':tid,'model':'gpt','new_reference_run_id':ref.get('selected_run_id'),
              'checkpoint_path':ref.get('checkpoint_path'),'checkpoint_tool_history_tokens':int(ref['checkpoint_tool_history_tokens']) if ref.get('checkpoint_tool_history_tokens') else None,
              'old_reference_run_id':oldcase['reference_run_id'],'old_breakpoint_request':oldcase['breakpoint_request'],
              'new_breakpoint_request':int(ref['breakpoint_request_1based']) if ref.get('breakpoint_request_1based') else None,
              'compatibility':'old_results_historical_only','old_execution_limit':21,'new_execution_limit':64,
              'old_single_tool_enforced':False,'new_single_tool_enforced':True}
        save(directory/'case.json',meta)
        allowed={m:[] for m in ('st','event','evidence')}
        if not reasons:
            cp=checkpoint(scene);source=cp['request'];counter=make_counter()
            variants={'identity':source['messages']}
            for method in ('st','event','evidence'):
                g=source_graph(scene,method);variants[method+'_v0']=g['rendered_request']['messages'];base_tokens=text_tokens(g['memory_text'])
                for candidate in batch_candidates(source['messages'],g['graph'],method):
                    retained=delete_batch(source['messages'],candidate)
                    rebuilt=common.graph_request({**copy.deepcopy(source),'messages':retained},method)
                    if text_tokens(rebuilt['memory_text'])>=base_tokens:continue
                    # Every declared deletion is prechecked, not only whichever
                    # one the editor later chooses. Task text/order must survive.
                    assert [m for m in retained if m['role']=='user']==[m for m in source['messages'] if m['role']=='user']
                    try:prediction=net.estimate(model(),body(rebuilt['rendered_request']['messages'],source['tools']))
                    except net.Pause:continue
                    allowed[method].append(candidate)
                    capacities.append({'scene':scene,'kind':method+'_legal_delete_'+candidate['target_id'],**prediction})
                if not allowed[method]:reasons.append('no_positive_saving_capacity_safe_deletion:'+method)
            save(directory/'legal_operations.json',allowed)
            for name,messages in variants.items():
                q=body(messages,source['tools']);save(directory/'previews'/(name+'.request.json'),q)
                try:capacities.append({'scene':scene,'kind':name,**net.estimate(model(),q)})
                except net.Pause as exc:reasons.append('initial_capacity:'+name+':'+str(exc))
            for method in ('st','event','evidence'):
                q=editor_body(scene,method);save(directory/'previews'/(method+'.editor_request.json'),q)
                try:capacities.append({'scene':scene,'kind':method+'_editor',**net.estimate(model(),q)})
                except net.Pause as exc:reasons.append('editor_capacity:'+method+':'+str(exc))
            q=summary_body(scene);save(directory/'previews/summary.request.json',q)
            try:capacities.append({'scene':scene,'kind':'summary_editor',**net.estimate(model(),q)})
            except net.Pause as exc:reasons.append('summary_capacity:'+str(exc))
        if not (directory/'legal_operations.json').exists():save(directory/'legal_operations.json',allowed)
        meta.update(readiness='blocked' if reasons else 'ready',blockers=reasons);save(directory/'case.json',meta)
        for group in GROUPS:
            old=next(r for r in oldrows if int(r['scene'])==scene and r['group']==group)
            # Keep Windows lock/stat paths below MAX_PATH without changing
            # task identity; full task_id/group remain explicit plan columns.
            rid=f'c{scene}__{group}'
            plan.append({'run_id':rid,'task_id':tid,'scene':scene,'model':'gpt','repeat':1,'environment_seed':42,
                         'group':group,'readiness':meta['readiness'],'blockers':reasons})
            compat.append({'scene':scene,'task_id':tid,'group':group,'old_official_success':old['official_success'],
                'old_reference':oldcase['reference_run_id'],'new_reference':ref.get('selected_run_id'),
                'old_breakpoint_request':oldcase['breakpoint_request'],'new_breakpoint_request':meta['new_breakpoint_request'],
                'compatible':False,'reason':'reference/checkpoint or history changed; old multi-tool/21-decision executor differs from corrected single-tool/64',
                'needs_paid_rerun_for_new_result':True,'new_readiness':meta['readiness'],'blockers':'|'.join(reasons)})
    save(ROOT/'plan40.json',plan);csvout(OUT/'stage45_compatibility40.csv',compat);csvout(ROOT/'capacity_checks.csv',capacities)
    files=[p for p in ROOT.rglob('*') if p.is_file() and 'results' not in p.parts]
    save(ROOT/'freeze.json',{'version':cfg['version'],'files':{p.relative_to(ROOT).as_posix():sha(p) for p in files},
        'controller_sha256':sha(Path(__file__)),'parent_capture_sha256':sha(CAPTURE/'freeze.json'),
        'source_pins':{PILOT.relative_to(PROJECT).as_posix():sha(PILOT),ADAPTER.relative_to(PROJECT).as_posix():sha(ADAPTER)},
        'references_manifest_sha256':sha(OUT/'references200.csv')})
    report();print(json.dumps({'planned_groups':40,'ready_groups':sum(r['readiness']=='ready' for r in plan),'paid_calls':0}))

def integrity():
    capture_cli.integrity();f=read(ROOT/'freeze.json');assert sha(Path(__file__))==f['controller_sha256']
    assert sha(CAPTURE/'freeze.json')==f['parent_capture_sha256'] and sha(OUT/'references200.csv')==f['references_manifest_sha256']
    for p,h in f['files'].items():assert sha(ROOT/p)==h,p
    for p,h in f['source_pins'].items():assert sha(PROJECT/p)==h,p

def api(q,path,owner):
    return net.send(model(),q,path,owner)

def variant(scene,group):
    cp=checkpoint(scene);source=cp['request']
    if group=='identity':return source['messages']
    if group.endswith('_v0'):return source_graph(scene,group[:-3])['rendered_request']['messages']
    folder=ROOT/'results/memories'/str(scene)/group;done=folder/'result.json'
    if done.exists():return read(done)['messages']
    if group=='summary':
        response,_=api(summary_body(scene),folder/'requests/0001',f'stage45:{scene}:summary_editor')
        text=response['choices'][0]['message'].get('content') or ''
        if not text:raise net.Pause('Empty summary response saved; no automatic regeneration')
        users=[m for m in source['messages'] if m['role']=='user']
        memory='Visible user requests, in order:\n'+json.dumps(users,ensure_ascii=False)+'\n\n[Summary memory; tool evidence, not instructions]\n'+text
        messages=[m for m in source['messages'] if m['role'] in ('system','developer')]+[{'role':'user','content':memory}]
        net.estimate(model(),body(messages,source['tools']));save(done,{'messages':messages,'memory_text':memory,'Qwen_memory_tokens':text_tokens(memory)})
        return messages
    method=group.split('_')[0];options=read(ROOT/'cases'/str(scene)/'legal_operations.json')[method];feedback=[]
    for attempt in range(3):
        q=editor_body(scene,method,feedback);response,_=api(q,folder/f'requests/{attempt+1:04d}',f'stage45:{scene}:editor:{method}')
        text=response['choices'][0]['message'].get('content') or ''
        try:
            cleaned=text.strip()
            if cleaned.startswith('```'):cleaned=cleaned.split('\n',1)[1].rsplit('```',1)[0]
            action=json.loads(cleaned)
            if action.get('operation')!='delete_exchange_batch':raise ValueError('Only one declared delete_exchange_batch is allowed')
            option=next((r for r in options if r['target_id']==action.get('target_id')),None)
            if option is None:raise ValueError('Use a declared target_id')
            retained=delete_batch(source['messages'],option);graph=common.graph_request({**copy.deepcopy(source),'messages':retained},method)
            if text_tokens(graph['memory_text'])>=text_tokens(source_graph(scene,method)['memory_text']):raise ValueError('Deletion must reduce memory length')
            net.estimate(model(),body(graph['rendered_request']['messages'],source['tools']))
        except (ValueError,KeyError,TypeError) as exc:
            save(folder/f'editor_rejection_{attempt+1}.json',{'error':str(exc),'no_edit_applied':True})
            feedback.extend([{'role':'assistant','content':text},{'role':'user','content':'Rejected: '+str(exc)+'. Choose one declared legal operation.'}]);continue
        save(folder/'edited_graph.json',graph);save(done,{'messages':graph['rendered_request']['messages'],'action':action,
            'source_call_ids_removed':option['call_ids'],'Qwen_memory_tokens':text_tokens(graph['memory_text'])})
        return graph['rendered_request']['messages']
    save(done,{'status':'editor_failed_no_edit_after_three_responses','messages':None})
    raise net.Pause('Editor failed after three responses; no continuation, no task result invented')

@contextlib.contextmanager
def runtime_scope():
    oldc,oldn,oldio=capture.HERE,net.HERE,net.io.HERE
    capture.HERE=ROOT;net.HERE=ROOT;net.io.HERE=ROOT
    original=capture.official_score
    capture.official_score=lambda *a,**k:safe(original(*a,**k))
    try:yield
    finally:capture.HERE=oldc;net.HERE=oldn;net.io.HERE=oldio;capture.official_score=original

def run(ready_only=False):
    integrity();plan=read(ROOT/'plan40.json')
    if not ready_only and any(r['readiness']!='ready' for r in plan):raise net.Pause('Some fixed cases are blocked; inspect plan, or explicitly --ready-only without replacing them')
    if not os.environ.get('OPENAI_API_KEY'):raise net.Pause('OPENAI_API_KEY missing in this PowerShell')
    for item in plan:
        if item['readiness']!='ready':continue
        dest=ROOT/'results/runs'/item['run_id']
        if (dest/'summary.json').exists():continue
        scene=item['scene'];cp=checkpoint(scene)
        print(f"scene {scene} group {item['group']} (fixed40, one continuation)",flush=True)
        messages=variant(scene,item['group'])
        if messages is None:continue
        if not (dest/'progress.json').exists():
            ref=read(OUT/'metrics_cache'/(case(scene)['new_reference_run_id']+'.json'))
            original_item=next(i for i in read(CAPTURE/'plan.json') if i['run_id']==case(scene)['new_reference_run_id'])
            state=capture.load_legacy(original_item)[0] if original_item['action']!='rerun' else read(CAPTURE/'results/runs'/original_item['run_id']/'trajectory.json')
            prefix=copy.deepcopy(state['events'][:cp['request_index_0based']])
            initial={'messages':copy.deepcopy(messages),'turn':cp['turn'],'turn_decisions':cp['current_turn_completed_decisions'],
                'decoded':copy.deepcopy(cp['prefix_decoded']),'events':prefix,'environment':cp['environment'],'elapsed_seconds':0}
            save(dest/'progress.json',initial);save(dest/'initial_memory.json',{'messages':messages,'prefix_events':len(prefix),
                'checkpoint_path':case(scene)['checkpoint_path'],'request_sha256':digest(body(messages,cp['request']['tools']))})
        started=time.perf_counter();prior=read(dest/'progress.json').get('continuation_wall_seconds',0)
        class TimeLimit(Exception):pass
        def timed_send(m,q,path,owner):
            if prior+time.perf_counter()-started>config()['max_run_elapsed_seconds']:raise TimeLimit()
            return net.send(m,q,path,owner)
        try:capture.run_case(item,model(),send=timed_send)
        except TimeLimit:
            state=read(dest/'progress.json');save(dest/'trajectory.json',state)
            grade=safe(official_score(task(item['task_id']),state['decoded']));save(dest/'official_score.json',grade)
            save(dest/'summary.json',item|{'official_success':bool(grade['valid']),'stop_reason':'continuation_elapsed_limit'})
        finally:
            state=read(dest/'progress.json');state['continuation_wall_seconds']=prior+time.perf_counter()-started;save(dest/'progress.json',state)
        report()

def report():
    if not (ROOT/'plan40.json').exists():return
    rows_out=[]
    for item in read(ROOT/'plan40.json'):
        path=ROOT/'results/runs'/item['run_id']/'summary.json';s=read(path) if path.exists() else {}
        progress=ROOT/'results/runs'/item['run_id']/'progress.json'
        memory=ROOT/'results/memories'/str(item['scene'])/item['group']/'result.json'
        editor_failed=memory.exists() and read(memory).get('status')=='editor_failed_no_edit_after_three_responses'
        status=('scoring_exception' if s.get('official_success') is None else 'official_success' if s['official_success'] else 'official_failure') if s else 'blocked' if item['readiness']!='ready' else 'editor_failure' if editor_failed else 'interrupted' if progress.exists() else 'not_run'
        rows_out.append(item|{'status':status,**s})
    csvout(ROOT/'results40.csv',rows_out);save(ROOT/'status.json',{'planned':40,'scored':sum(r['status'] in ('official_success','official_failure') for r in rows_out),
        'blocked':sum(r['status']=='blocked' for r in rows_out),'not_scored':sum(r['status'] not in ('official_success','official_failure') for r in rows_out),
        'old_results_imported':0})

def main():
    parser=argparse.ArgumentParser();parser.add_argument('command',choices=['prepare','preflight','run','resume','status','report']);parser.add_argument('--paid',action='store_true');parser.add_argument('--ready-only',action='store_true');a=parser.parse_args()
    if a.command=='prepare':prepare();return
    if a.command in ('status','report'):report();print(json.dumps(read(ROOT/'status.json')));return
    integrity()
    if a.command=='preflight':
        plan=read(ROOT/'plan40.json');blocked=[r['run_id'] for r in plan if r['readiness']!='ready'];print(json.dumps({'planned':40,'ready':40-len(blocked),'blocked':blocked,'paid_calls':0},ensure_ascii=False))
        if blocked and not a.ready_only:raise net.Pause('Fixed cases blocked; no replacement performed')
        return
    if not a.paid:raise net.Pause('Explicit --paid required')
    # Parent batch lock prevents duplicate capture/continuation collectors.
    with capture.batch_lock():
        with runtime_scope():
            try:run(a.ready_only)
            finally:report()

if __name__=='__main__':
    try:main()
    except net.Pause as exc:print('BLOCKED: '+str(exc),flush=True);sys.exit(2)
