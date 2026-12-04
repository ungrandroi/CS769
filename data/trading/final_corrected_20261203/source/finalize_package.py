"""Add final provenance/commands to the derived main ZIP, never the capture."""
import shutil,zipfile
from shared import *

def main():
    root=OUT/'handoff';main=root/'main';full=root/'full';delivery=read(root/'DELIVERY.json')
    for name in ('POWERSHELL_COMMANDS.txt','TESTS.log','SANITIZATION_TESTS.log','COUNTING_SCOPE.json','privacy_validation.json'):
        shutil.copyfile(OUT/name,main/name)
    for source in (OUT/'supplemental_scores').glob('*/original_exception.json'):
        target=main/'supplemental_scores'/source.parent.name/'original_exception.json'
        save(target,json.loads(source.read_text(encoding='utf-8').replace(str(PROJECT),'[original-workspace]')))
        result=read(source.with_name('result.json'));result['source_trajectory']=f'trajectories/{source.parent.name}.json'
        result=json.loads(json.dumps(result,ensure_ascii=False).replace(str(PROJECT).replace('\\','\\\\'),'[original-workspace]'))
        save(target.with_name('result.json'),result)
    shutil.copyfile(PROJECT/'outputs/bfcl_trading_v1/requirements.txt',main/'code/requirements-experiment.txt')
    for label,repo in [('main',PROJECT/'outputs/bfcl_trading_v1/vendor/main'),('ruqi',PROJECT/'outputs/bfcl_trading_v1/vendor/ruqi'),('bfcl',PROJECT/'outputs/bfcl_trading_v1/vendor/gorilla')]:
        for source in repo.glob('LICENSE*'):
            if source.is_file():shutil.copyfile(source,main/'code'/label/source.name)
    readme=main/'README.md';text=readme.read_text(encoding='utf-8')
    text+='\n\n脱敏边界：公开参数名/工具定义保持不变；只替换实际凭证值，不能按子串改写订单ID。原实验评分与token统计基于本机原件；如凭证别名改变消息，references索引另有shared_checkpoint_tool_history_tokens。分享版图仅在可见凭证改变时以同一固定上游重新编码，标记sharing_redaction_only，并保留原SHA。包内restore检查是脱敏快照内部恢复检查，不等于证明脱敏副本与原任务隐藏评分完全等价；原任务官方重评分或本轮40组付费续跑使用本机保留的原始任务/检查点，不把别名数据当作已重新验收的轨迹。\n'
    readme.write_text(text,encoding='utf-8')
    original=read(CAPTURE/'results/ledger.json');entry=next(x for x in original['requests'] if x['id']==601)
    unknown=main/'billing/unknown601';unknown.mkdir(exist_ok=True)
    clean=copy.deepcopy(entry)
    for key in ('path','request_path'):
        if key in clean:clean['original_'+key]=clean.pop(key)
    save(unknown/'ledger_entry.json',clean)
    # The authorized replacement sent exactly the same logical request. Reuse
    # its already-sanitized request, while retaining the original unknown entry.
    matching=next(r for r in rows(main/'index/source_request_mapping.csv') if r['run_id']=='multi_turn_long_context_111__gpt__r1' and int(r['request_index'])==7)
    original_matching=next(r for r in rows(OUT/'source_request_mapping.csv') if r['run_id']==matching['run_id'] and int(r['request_index'])==7)
    assert read(CAPTURE/entry['request_path']/'request.json')==read(PROJECT/original_matching['request'])
    shutil.copyfile(full/matching['request'],unknown/'request.json')
    save(unknown/'admission.json',read(CAPTURE/entry['request_path']/'admission.json'))
    save(unknown/'INDEX.json',{'ledger_entry':'billing/unknown601/ledger_entry.json','saved_request':'billing/unknown601/request.json',
        'admission':'billing/unknown601/admission.json','actual_usage':None,'actual_cost':None,
        'reservation_not_actual_usd':'0.0769735000','response_missing_preserved':True})
    index=rows(main/'selected/index.csv')
    for r in index:
        p=main/r['path'];obj=read(p);obj['source_sha256']=sha(full/obj['source_bundle_path'])
        actual=[]
        for record in obj['records']:
            proposed=record['executed_calls'];record['proposed_calls']=proposed
            record['executed_calls']=proposed if record['actual_call_count']==1 else []
            record['protocol_rejected_without_execution']=len(proposed)>1 and record['actual_call_count']==0
            if record['actual_call_count']:
                assert len(record['executed_calls'])==record['actual_call_count']==1
                actual.append({'request_index':record['request_index'],'call':record['executed_calls'][0],'observations':record['observations']})
        obj['actual_calls_with_observations']=actual
        obj['counter_definition']='Qwen template(all visible messages, tools=[]) minus template(remove tool calls/observations, tools=[])'
        obj['request_format']='actual saved OpenAI-compatible Chat Completions body; source platform/model preserved'
        obj['executor_model']=obj['records'][0]['request']['model']
        save(p,obj);r['sha256']=sha(p)
    csvout(main/'selected/index.csv',index)
    refs={r['selected_run_id']:r for r in rows(main/'index/references200.csv') if r['status']=='validated'}
    chosen=rows(main/'index/selected_BFCL75_or_shortfall.csv')
    for r in chosen:
        for k in ('environment_sha256','request_sha256','shared_checkpoint_tool_history_tokens'):r[k]=refs[r['selected_run_id']][k]
    csvout(main/'index/selected_BFCL75_or_shortfall.csv',chosen)
    for source in OUT.glob('*.py'):
        shutil.copyfile(source,main/'code/delivery'/source.name)
    frozen={p.relative_to(OUT).as_posix():sha(p) for p in OUT.glob('*.py')}
    for rel in ('formal600_corrected.csv','COUNTING_SCOPE.json','reference_quota.csv','selected_BFCL75_or_shortfall.csv','stage45_rerun/freeze.json'):
        frozen[rel]=sha(OUT/rel)
    freeze={'version':'bfcl-corrected600-final-20261203','original_capture_version':'bfcl-trading-corrected-v2-r2-20261203',
        'files':frozen,'paid_calls':0,'only_separate_derived_outputs':True}
    save(OUT/'DERIVED_FREEZE.json',freeze);save(main/'verification/DERIVED_FREEZE.json',freeze)
    shutil.copyfile(OUT/'verify_package_template.py',main/'verify_package.py')
    manifest={p.relative_to(main).as_posix():sha(p) for p in main.rglob('*') if p.is_file() and p.name!='PACKAGE_SHA256.json'}
    manifest.update({p.relative_to(full).as_posix():sha(p) for p in full.rglob('*') if p.is_file()})
    save(main/'PACKAGE_SHA256.json',manifest)
    archive=root/delivery['archives'][0]['file']
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for p in main.rglob('*'):
            if p.is_file():z.write(p,p.relative_to(main).as_posix())
    with zipfile.ZipFile(archive) as z:assert z.testzip() is None
    delivery['archives'][0].update({'bytes':archive.stat().st_size,'sha256':sha(archive)})
    save(root/'DELIVERY.json',delivery)
    print(json.dumps({'main_files':len([p for p in main.rglob('*') if p.is_file()]),'main_bytes':archive.stat().st_size,'unknown601_not_settled':True}))

if __name__=='__main__':main()
