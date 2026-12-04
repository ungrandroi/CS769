"""Versioned sanitized ZIPs, relative indices and exhaustive member hashes."""
import ast,collections,copy,io,re,shutil,socket,time,zipfile
from shared import *
socket.socket.connect=lambda *a,**k:(_ for _ in ()).throw(RuntimeError('Offline packaging: network disabled'))
PACKAGE=OUT/'handoff';MAIN=PACKAGE/'main';FULL=PACKAGE/'full'
KEY=re.compile(r'(?<![A-Za-z0-9_])(?:sk-or-v1-|sk-proj-|sk-)[A-Za-z0-9_-]{16,}')
CREDENTIAL=re.compile(r'(?i)(password|passwd|passphrase|access.?token|refresh.?token|auth.?token|api.?key|authorization|client.?secret|secret.?key)|^token$')
SECRETS=set()

def scan(value):
    if isinstance(value,dict):
        for k,v in value.items():
            if k=='tools':continue
            if CREDENTIAL.search(str(k)) and isinstance(v,str) and v and not v.startswith(('[REDACTED','BFCL_SHARED_')):SECRETS.add(v)
            if k=='@dict' and isinstance(v,list):
                for pair in v:
                    if isinstance(pair,list) and len(pair)==2 and isinstance(pair[0],str) and CREDENTIAL.search(pair[0]) and isinstance(pair[1],str) and pair[1]:SECRETS.add(pair[1])
            scan(v)
    elif isinstance(value,(list,tuple)):
        for v in value:scan(v)
    elif isinstance(value,str):
        if not CREDENTIAL.search(value) and not KEY.search(value):return
        SECRETS.update(m.group(0) for m in KEY.finditer(value))
        if value.lstrip().startswith(('{','[')):
            try:parsed=json.loads(value)
            except ValueError:
                try:parsed=ast.literal_eval(value)
                except (ValueError,TypeError,SyntaxError,RecursionError):return
            if isinstance(parsed,(dict,list)):scan(parsed)

def clean(value,aliases,credential=False):
    if isinstance(value,dict):
        out={}
        for k,v in value.items():
            if k=='tools':out[k]=copy.deepcopy(v);continue
            if k=='@dict' and isinstance(v,list):
                out[k]=[[clean(pair[0],aliases),clean(pair[1],aliases,isinstance(pair[0],str) and bool(CREDENTIAL.search(pair[0])))] for pair in v]
            else:out[k]=clean(v,aliases,bool(CREDENTIAL.search(str(k))))
        return out
    if isinstance(value,list):return [clean(v,aliases,credential) for v in value]
    if isinstance(value,str):
        if value in aliases and credential:return aliases[value]
        if value.lstrip().startswith(('{','[')):
            try:parsed=json.loads(value);mode='json'
            except ValueError:
                try:parsed=ast.literal_eval(value);mode='repr'
                except (ValueError,TypeError,SyntaxError,RecursionError):parsed=None
            if isinstance(parsed,(dict,list)):
                changed=clean(parsed,aliases)
                if changed!=parsed:return json.dumps(changed,ensure_ascii=False) if mode=='json' else repr(changed)
                return value
        for raw,alias in aliases.items():
            # Only an explicit credential VALUE, never a matching order ID,
            # numeric JSON token, public parameter, or function name.
            label=r'(?:password|passwd|passphrase|access.?token|refresh.?token|api.?key|authorization|client.?secret)'
            pattern=r'(?i)('+label+r'\s*(?::|=|\bis\b)\s*[\"\x27]?)'+re.escape(raw)+r'(?=[\"\x27\s,;)}\]]|$)'
            value=re.sub(pattern,lambda m:m.group(1)+alias,value)
        value=KEY.sub('[REDACTED_API_KEY]',value)
        return value.replace(str(PROJECT),'[original-workspace]').replace(PROJECT.as_posix(),'[original-workspace]')
    return value

def write_json(root,rel,value,aliases):save(root/rel,clean(value,aliases))

def main():
    if (PACKAGE/'DELIVERY.json').exists():
        print('Completed package already exists; verify/reuse it, never overwrite');return
    MAIN.mkdir(parents=True,exist_ok=True);FULL.mkdir(parents=True,exist_ok=True)
    plan=read(CAPTURE/'plan.json');items={i['run_id']:i for i in plan};maps=collections.defaultdict(list)
    for row in rows(OUT/'source_request_mapping.csv'):maps[row['run_id']].append(row)
    # One necessary privacy pass over the selected 600 sources; only visible
    # records/state are examined. No environment variables or host keys read.
    for i,item in enumerate(plan,1):
        state=capture.get_state(item);scan(state)
        if i%100==0:print(f'privacy corpus pass {i}/600',flush=True)
    for v in ('True','False','none','null','[REDACTED]','[REDACTED_API_KEY]'):SECRETS.discard(v)
    aliases={v:f'BFCL_SHARED_CREDENTIAL_{n:03d}' for n,v in enumerate(sorted(SECRETS),1)}
    shared_source_map=[];scores=rows(OUT/'formal600_corrected.csv');by_score={r['run_id']:r for r in scores}
    metrics={r['run_id']:r for r in rows(OUT/'history_per_run600.csv')}
    for n,item in enumerate(plan,1):
        rid=item['run_id'];state=capture.get_state(item);sources=sorted(maps[rid],key=lambda r:int(r['request_index']))
        assert len(sources)==len(state['events'])
        for event,source in zip(state['events'],sources):
            index=int(source['request_index']);req=read(PROJECT/source['request']);resp=read(PROJECT/source['response'])
            assert event['response']['id']==resp['id']
            request_member=f'requests/{rid}/{index:04d}/request.json';response_member=f'requests/{rid}/{index:04d}/response.json'
            write_json(FULL,request_member,req,aliases);write_json(FULL,response_member,resp,aliases)
            event['request']=clean(req,aliases);event['request_path']=request_member
            shared_source_map.append({'run_id':rid,'request_index':index,'request':request_member,'response':response_member,
                'original_request_sha256':source['request_sha256'],'original_response_sha256':source['response_sha256'],
                'shared_request_sha256':sha(FULL/request_member),'shared_response_sha256':sha(FULL/response_member)})
        write_json(FULL,f'trajectories/{rid}.json',state,aliases)
        grade=by_score[rid]
        write_json(MAIN,f'runs/{rid}/summary.json',{'run_id':rid,'task_id':item['task_id'],'model':item['model'],
            'repeat':item['repeat'],'origin':grade['origin'],'official_success':grade['official_success']=='True',
            'official_error_type':grade['official_error_type'],'score_source':grade['score_source'],
            'source_summary_sha256':sha(CAPTURE/'results/runs'/rid/'summary.json'),
            'hidden_evaluator_expected_values_not_in_share':True},aliases)
        grade['source_summary']=f'runs/{rid}/summary.json';grade['source_trajectory']=f'trajectories/{rid}.json';grade['effective_score']=grade['source_summary']
        if n%100==0:print(f'portable complete trajectory/request export {n}/600',flush=True)
    csvout(MAIN/'index/formal600_corrected.csv',scores);csvout(FULL/'index/source_request_mapping.csv',shared_source_map)
    # Team-compatible records schema. Full records are an analysis artifact;
    # only the marked request's already-visible prefix may enter a compressor.
    selected_index=[]
    for ref in rows(OUT/'selected_BFCL75_or_shortfall.csv'):
        rid=ref['selected_run_id'];item=items[rid];state=read(FULL/f'trajectories/{rid}.json');metric=metrics[rid]
        cp=read(OUT/ref['checkpoint_path']);ci=cp['request_index_0based'];calls_before=sum(e['actual_call_count'] for e in state['events'][:ci])
        key='gpt51' if ref['model']=='gpt' else ref['model'];scene=item['task_id'].rsplit('_',1)[1]
        member=f'selected/BFCL/multi_turn/{key}/BFCL_{scene}_long_context_{key}.json'
        records=[]
        for index,e in enumerate(state['events']):
            records.append({'request':e['request'],'native_request':e['request'],'response':e['response'],
                'turn':e['turn'],'request_index':index,'request_number':index+1,'compaction_before':index==ci,
                'observations':e['outputs'],'executed_calls':e['calls'],'actual_call_count':e['actual_call_count']})
        all_repeats=[]
        for candidate in [p for p in plan if p['task_id']==item['task_id'] and p['model']==item['model']]:
            m=metrics[candidate['run_id']];g=by_score[candidate['run_id']]
            all_repeats.append({'run_id':candidate['run_id'],'repeat':candidate['repeat'],'official_passed':g['official_success']=='True',
                'tool_history_tokens':int(m['terminal_tool_history_tokens']),'actual_tool_calls':int(m['actual_tool_calls']),
                'eligible':m['checkpoint_eligible']=='True','reason':m['checkpoint_reason'],'origin':g['origin']})
        record={'schema_version':'bfcl-trading-selected-corrected-v2','dataset':'BFCL','task_type':'multi_turn','domain':'trading',
            'task_id':item['task_id'],'condition':'long_context','model_key':key,'model':ref['model'],'selected_repeat':item['repeat'],
            'repeat':item['repeat'],'status':'complete','official_passed':by_score[rid]['official_success']=='True',
            'termination_reason':by_score[rid].get('stop_reason'),'actual_tool_calls':int(metric['actual_tool_calls']),
            'tool_history_tokens':int(metric['terminal_tool_history_tokens']),'eligible':True,
            'compaction_point':{'position':'before_model_request','request_index':ci,'request_number':ci+1,
                'before_actual_call_number':calls_before+1,'completed_actual_calls':calls_before,
                'remaining_actual_calls':int(ref['remaining_actual_calls']),'prefix_tool_history_tokens':int(ref['checkpoint_tool_history_tokens']),
                'history_tokens':int(ref['checkpoint_tool_history_tokens']),'rule':'MD N-1, <=1000 fallback N; final strict >1200',
                'native_input_sha256':digest(records[ci]['request'])},
            'records':records,'all_repeats':all_repeats,'metrics':metric,
            'counter_provenance':read(CAPTURE/'tokenizer/provenance.json'),
            'source_bundle_path':f'trajectories/{rid}.json','source_sha256':sha(FULL/f'trajectories/{rid}.json'),
            'original_source_sha256':metric['source_trajectory_sha256'],
            'sharing_note':'Sanitized complete record; future records, final score and state are never compressor input'}
        write_json(MAIN,member,record,aliases)
        selected_index.append({'task_id':item['task_id'],'model_key':key,'repeat':item['repeat'],'run_id':rid,'path':member,
            'sha256':sha(MAIN/member),'tool_history_tokens':metric['terminal_tool_history_tokens'],
            'cp_request_number':ci+1,'cp_before_actual_call_number':calls_before+1,'cp_completed_actual_calls':calls_before,
            'cp_history_tokens':ref['checkpoint_tool_history_tokens'],'official_passed':record['official_passed']})
    csvout(MAIN/'selected/index.csv',selected_index)
    csvout(MAIN/'selected/all-runs.csv',[{k:r[k] for k in ('run_id','task_id','model','repeat','origin','official_success')}|{k:metrics[r['run_id']][k] for k in ('terminal_tool_history_tokens','actual_tool_calls','checkpoint_eligible','checkpoint_reason')} for r in scores])
    # All graph/checkpoint paths remain relative to the UNION of the two ZIPs.
    for path in (OUT/'references').rglob('*'):
        if not path.is_file():continue
        rel=path.relative_to(OUT)
        if path.suffix=='.json':write_json(MAIN,rel,read(path),aliases)
        else:
            target=MAIN/rel;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(clean(path.read_text(encoding='utf-8'),aliases),encoding='utf-8')
    for name in ('references200.csv','graph_manifest.csv','graph_tokens.csv','selected_BFCL75_or_shortfall.csv','reference_quota.csv',
        'history_per_run600.csv','history_distributions.csv','by_model.csv','by_model_variant.csv','by_scene.csv','by_scene_model_variant.csv',
        'by_origin.csv','cost_by_phase_platform.csv','physical_ledger_requests.csv','resources_by_model_variant_origin_outcome.csv',
        'failure_categories.csv','failure_evidence.csv','supplemental9.csv','stage45_compatibility40.csv','reference_length_distributions.csv'):
        data=rows(OUT/name)
        for row in data:
            rid=row.get('run_id')
            if rid:
                for key in ('source_summary','effective_score'):
                    if row.get(key):row[key]=f'runs/{rid}/summary.json'
                if row.get('source_trajectory'):row['source_trajectory']=f'trajectories/{rid}.json'
            if name=='physical_ledger_requests.csv':
                ledger_source=PROJECT/row['ledger_path'];member='billing/'+ledger_source.parent.parent.name+'_'+ledger_source.name
                # Disambiguate identical directory names deterministically.
                member='billing/'+hashlib.sha256(row['ledger_path'].encode()).hexdigest()[:12]+'.json'
                if not (MAIN/member).exists():
                    ledger_data=copy.deepcopy(read(ledger_source))
                    for entry in ledger_data.get('requests',[]):
                        for field in ('path','request_path'):
                            if field in entry:entry['original_'+field]=entry.pop(field)
                    write_json(MAIN,member,ledger_data,aliases)
                row['original_ledger_namespace']=row['ledger_path'];row['ledger_path']=member
            if name in ('graph_manifest.csv','graph_tokens.csv'):
                row['original_graph_sha256']=row['graph_sha256'];row['graph_sha256']=sha(MAIN/row['graph_path'])
            if name in ('references200.csv','selected_BFCL75_or_shortfall.csv') and row.get('status')=='validated':
                cp=read(MAIN/row['checkpoint_path'])
                for field,value in [('environment_sha256',cp['environment']),('request_sha256',cp['request'])]:
                    row['original_'+field]=row[field];row[field]=digest(value)
        csvout(MAIN/'index'/name,[clean(r,aliases) for r in data])
    # Per-request token CSV has real portable request/response references.
    mapping={(r['run_id'],int(r['request_index'])):r for r in shared_source_map}
    perrequest=rows(OUT/'history_per_request.csv')
    for row in perrequest:
        m=mapping[(row['run_id'],int(row['request_index']))]
        row['actual_request_path']=m['request'];row['actual_response_path']=m['response']
    csvout(MAIN/'index/history_per_request.csv',perrequest)
    for name in ('score_validation.json','metrics_validation.json','references_validation.json','COUNTING_SCOPE.json'):
        write_json(MAIN/'verification',name,read(OUT/name),aliases)
    for name in ('REPORT.html','REPORT.md','TEAM_BRIEF.md'):
        (MAIN/name).write_text(clean((OUT/name).read_text(encoding='utf-8'),aliases),encoding='utf-8')
    for path in (OUT/'figures').glob('*'):
        if path.is_file():target=MAIN/'figures'/path.name;target.parent.mkdir(exist_ok=True);shutil.copyfile(path,target)
    # Frozen local controller, true upstream graph sources and official simulator
    # Python/public tool docs. Hidden possible_answer files are NOT copied.
    paths=list(CAPTURE.glob('*.py'))+[CAPTURE/'config.json',CAPTURE/'plan.json',CAPTURE/'freeze.json',CAPTURE/'selection.json',CAPTURE/'counter_source.json',CAPTURE/'tokenizer/provenance.json']
    for path in paths:
        rel='code/corrected/'+path.relative_to(CAPTURE).as_posix()
        if path.suffix=='.json':write_json(MAIN,rel,read(path),aliases)
        else:target=MAIN/rel;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(path,target)
    for path in OUT.glob('*.py'):
        target=MAIN/'code/delivery'/path.name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(path,target)
    for name,folder in [('main',PROJECT/'outputs/bfcl_trading_v1/vendor/main/scripts'),('ruqi',PROJECT/'outputs/bfcl_trading_v1/vendor/ruqi/src'),('bfcl',PROJECT/'outputs/bfcl_trading_v1/vendor/gorilla/berkeley-function-call-leaderboard')]:
        for path in folder.rglob('*.py'):
            if '__pycache__' in path.parts:continue
            target=MAIN/'code'/name/path.relative_to(folder);target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(path,target)
    for path in (PROJECT/'outputs/bfcl_trading_v1/vendor/gorilla/berkeley-function-call-leaderboard/bfcl_eval/data/multi_turn_func_doc').glob('*.json'):
        target=MAIN/'code/bfcl/bfcl_eval/data/multi_turn_func_doc'/path.name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(path,target)
    for name in ('common.py','repair.py'):
        target=MAIN/'code/local'/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(PROJECT/'outputs/bfcl_trading_remaining540_v10'/name,target)
    shutil.copyfile(PROJECT/'outputs/bfcl_trading_dual_v11/atomic_io.py',MAIN/'code/local/atomic_io.py')
    for name in ('tokenizer.json','tokenizer_config.json','chat_template.jinja'):
        target=MAIN/'code/corrected/tokenizer'/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(CAPTURE/'tokenizer'/name,target)
    (MAIN/'code/corrected/requirements-counter.txt').write_text('tokenizers==0.23.3\nJinja2==3.1.6\n',encoding='utf-8')
    write_json(MAIN,'config/upstream_pins.json',read(PROJECT/'outputs/bfcl_trading_v1/upstream_pins.json'),aliases)
    for tid in dict.fromkeys(i['task_id'] for i in plan):write_json(MAIN,f'public_tasks/{tid}.json',task(tid),aliases)
    # Small future-run previews/config are provided without any model calls.
    for path in (OUT/'stage45_rerun').rglob('*'):
        if not path.is_file() or path.suffix not in ('.json','.csv') or 'results' in path.relative_to(OUT/'stage45_rerun').parts or path.name.startswith('freeze.before_'):continue
        rel=Path('stage45_rerun')/path.relative_to(OUT/'stage45_rerun')
        if path.suffix=='.json':write_json(MAIN,rel,read(path),aliases)
        else:target=MAIN/rel;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(path,target)
    # The unknown interrupted request is retained independently of its later
    # successful replacement. Reservation remains evidence, not actual cost.
    unknown=next(r for r in rows(OUT/'physical_ledger_requests.csv') if r['phase']=='corrected_rerun' and r['ledger_id']=='601')
    raw_ledger=read(PROJECT/unknown['ledger_path']);entry=next(r for r in raw_ledger['requests'] if str(r['id'])=='601')
    provenance_entry=copy.deepcopy(entry)
    for key in ('path','request_path'):
        if key in provenance_entry:provenance_entry['original_'+key]=provenance_entry.pop(key)
    write_json(MAIN,'billing/unknown601/ledger_entry.json',provenance_entry,aliases)
    req_dir=CAPTURE/entry.get('request_path',entry.get('path',''))
    if req_dir and req_dir.is_dir():
        for name in ('request.json','admission.json'):
            if (req_dir/name).exists():write_json(MAIN,'billing/unknown601/'+name,read(req_dir/name),aliases)
    readme='''# BFCL证券交易corrected_v2修正版交接

600项有效官方评分：411成功、189失败；233项重采、367项兼容复用。9项set保存异常由原官方checker离线补评为失败；原异常/私有评分细节仍在原项目保留，分享包不分发隐藏expected值。旧Sonnet120成绩未改名，新Haiku120为重新采集。

selected/按团队records格式导出75条：每模型15条、全部Long Context，每条包含三次成绩与长度、原始来源SHA、实际逐请求输入输出及compaction_before标记。index/reference_length_distributions.csv只统计84个有效和75个入选断点；history_distributions.csv中的逐重复候选断点不得混同为有效参考。

main和full两个ZIP解压到同一短目录，合并相对目录即可。main包括报告、五模型图、600项清单、合格断点/工具状态/RNG、三图与未实际发送的渲染请求、固定源码和公开任务；full包括600条完整结构脱敏轨迹及6465份实际请求/响应。原始逐字节日志未包含：这是独立脱敏传输副本，原件和旧ZIP全部留在原工作区。所有路径索引按包根解析，不含API密钥、环境变量或认证日志。

token口径：固定开源Qwen3.8-27B词表/模板；工具history为去工具调用/返回前后模板差；另列去固定输入的全部history、固定工具/system和原生usage。原始实验计数与服务端usage保留；若脱敏改动文字，分享文本不一定有相同token数，不能冒充实际计费原件。

先运行python verify_package.py；加--restore可在原BFCL依赖环境验证全部合格快照；安装requirements-counter.txt中的两项依赖后加--tokens可复核全部断点Qwen长度。源码版本见config/upstream_pins.json和code/corrected/freeze.json。三个固定tokenizer文件已附在code/corrected/tokenizer，不含模型权重或venv。独立官方重评分还需同commit的官方possible_answer数据（本包不含），绝不将这些数据送入模型。

全轨迹包含断点之后内容，仅供离线分析。压缩器/续跑模型输入只能取对应checkpoint.request或graph rendered_request，禁止用完整轨迹/环境状态/评分作prompt。旧40组34成功6失败仍是历史实验，新40组未执行，准确兼容性表和独立入口见index/stage45_compatibility40.csv、code/delivery/stage45.py；不可把旧成绩贴到新图。

费用：本次已知下界$5.166424920，账本601费用未知，$0.0769735为风险预留非消费；历史费用分开。OpenRouter reported cost与OpenAI usage计价分开，未核对实际账单。3次重复不是3个独立任务；该证券交易开发集合不能代表全部BFCL。
'''
    (MAIN/'README.md').write_text(readme,encoding='utf-8')
    shutil.copyfile(OUT/'verify_package_template.py',MAIN/'verify_package.py')
    csvout(MAIN/'index/source_request_mapping.csv',shared_source_map)
    # No known credential value/key-pattern may survive any shared text/data.
    secret_hits=[]
    for root in (MAIN,FULL):
        for path in root.rglob('*'):
            if not path.is_file() or path.suffix not in ('.json','.txt','.md','.html','.csv','.py'):continue
            text=path.read_text(encoding='utf-8-sig')
            if KEY.search(text):secret_hits.append(path.relative_to(root).as_posix())
            # Public schema identifiers may equal mock passwords; credential-value
            # checks are performed structurally in repair_package_privacy.py.
    assert not secret_hits,secret_hits[:5]
    for entry in shared_source_map:
        for field in ('request','response'):assert (FULL/entry[field]).is_file()
    for row in rows(MAIN/'index/references200.csv'):
        if row['status']=='validated':assert (MAIN/row['checkpoint_path']).is_file()
    for row in rows(MAIN/'index/graph_manifest.csv'):
        for key in ('graph_path','memory_path','rendered_request_path'):assert (MAIN/row[key]).is_file()
    save(MAIN/'PACKAGE_VALIDATION.json',{'scores':600,'actual_requests':len(shared_source_map),'source_path_union_complete':True,
        'credential_value_aliases':len(aliases),'secret_pattern_matches':0,'raw_originals_included':False,
        'complete_sanitized_trajectories_in_companion':600,'selected_team_records':len(selected_index),'graphs':len(rows(OUT/'graph_manifest.csv'))})
    union={p.relative_to(MAIN).as_posix():sha(p) for p in MAIN.rglob('*') if p.is_file()}
    union.update({p.relative_to(FULL).as_posix():sha(p) for p in FULL.rglob('*') if p.is_file()})
    save(MAIN/'PACKAGE_SHA256.json',union)
    archives=[]
    for name,root in [('BFCL_Trading_CorrectedV2_Handoff.zip',MAIN),('BFCL_Trading_CorrectedV2_FullTrajectories_SANITIZED.zip',FULL)]:
        target=PACKAGE/name
        with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            for path in root.rglob('*'):
                if path.is_file():z.write(path,path.relative_to(root).as_posix())
        with zipfile.ZipFile(target) as z:assert z.testzip() is None
        archives.append({'file':name,'bytes':target.stat().st_size,'sha256':sha(target),'download_url':None,'publication_status':'prepared_not_uploaded'})
    save(PACKAGE/'DELIVERY.json',{'version':'bfcl-corrected600-final-20261203','archives':archives,'source_graphs_not_continuations':True,
        'local_path':PACKAGE.relative_to(PROJECT).as_posix(),'raw_originals_unchanged':True})
    print(json.dumps(read(PACKAGE/'DELIVERY.json'),ensure_ascii=False))

if __name__=='__main__':main()
