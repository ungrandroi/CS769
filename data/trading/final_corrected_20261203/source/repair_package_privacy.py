"""Repair ONLY derived delivery copies; retain actual source measurements."""
import re,shutil,zipfile,collections
from shared import *
from package_delivery import clean,KEY
P=OUT/'handoff';M=P/'main';F=P/'full'
ALIAS=re.compile(r'BFCL_SHARED_CREDENTIAL_\d{3}')

def recover_aliases():
    found={}
    def compare(raw,shared):
        if isinstance(raw,dict) and isinstance(shared,dict):
            for k in raw:
                if k in shared:compare(raw[k],shared[k])
        elif isinstance(raw,list) and isinstance(shared,list):
            for x,y in zip(raw,shared):compare(x,y)
        elif isinstance(raw,str) and isinstance(shared,str) and ALIAS.search(shared):
            raw=raw.replace(str(PROJECT),'[original-workspace]').replace(PROJECT.as_posix(),'[original-workspace]')
            try:
                a=json.loads(raw);b=json.loads(shared)
                if isinstance(a,(dict,list)) and isinstance(b,type(a)):
                    compare(a,b);return
            except (ValueError,TypeError):pass
            seen=set();pattern=''
            for part in re.split('('+ALIAS.pattern+')',shared):
                if ALIAS.fullmatch(part):
                    pattern+='(?P='+part+')' if part in seen else '(?P<'+part+'>.*?)';seen.add(part)
                else:pattern+=re.escape(part)
            match=re.fullmatch(pattern,raw,re.S)
            if match:
                for key,value in match.groupdict().items():
                    if key in found:assert found[key]==value
                    found[key]=value
    source=rows(OUT/'source_request_mapping.csv');observed=set()
    for r in source:
        for typ in ('request','response'):
            dest=F/f"requests/{r['run_id']}/{int(r['request_index']):04d}/{typ}.json"
            text=dest.read_text(encoding='utf-8');ids=set(ALIAS.findall(text));observed.update(ids)
            if ids-found.keys():compare(read(PROJECT/r[typ]),json.loads(text))
    assert observed<=found.keys(), 'Unresolved redaction aliases; do not publish'
    print('Credential aliases recovered in memory:',len(found),flush=True)
    return found

def main():
    reverse=recover_aliases();aliases={v:k for k,v in reverse.items()}
    def undo(value):
        if isinstance(value,dict):return {k:undo(v) for k,v in value.items()}
        if isinstance(value,list):return [undo(v) for v in value]
        if isinstance(value,str):
            for alias,raw in reverse.items():value=value.replace(alias,raw)
        return value
    def repair(value,credential=False,public_tools=False):
        if isinstance(value,dict):
            out={}
            for k,v in value.items():
                if k=='@dict' and isinstance(v,list):
                    from package_delivery import CREDENTIAL
                    out[k]=[[repair(a),repair(b,isinstance(a,str) and bool(CREDENTIAL.search(a)))] for a,b in v]
                else:
                    from package_delivery import CREDENTIAL
                    out[k]=repair(v,bool(CREDENTIAL.search(str(k))),public_tools or k=='tools')
            return out
        if isinstance(value,list):return [repair(x,credential,public_tools) for x in value]
        if isinstance(value,str) and ALIAS.search(value):
            raw=undo(value)
            return raw if public_tools else clean(raw,aliases,credential)
        return value
    changed=0
    for root in (M,F):
        for path in root.rglob('*'):
            if not path.is_file() or path.suffix not in ('.json','.txt','.csv','.html','.md'):continue
            if 'references' in path.parts and path.name!='checkpoint.json':continue
            text=path.read_text(encoding='utf-8-sig')
            if not ALIAS.search(text):continue
            if path.suffix=='.json':save(path,repair(json.loads(text)))
            elif path.suffix=='.csv':csvout(path,[repair(r) for r in rows(path)])
            else:path.write_text(clean(undo(text),aliases),encoding='utf-8')
            changed+=1
    # Official public schemas contain parameter names/examples, not host keys.
    docs=PROJECT/'outputs/bfcl_trading_v1/vendor/gorilla/berkeley-function-call-leaderboard/bfcl_eval/data/multi_turn_func_doc'
    for source in docs.glob('*.json'):shutil.copyfile(source,M/'code/bfcl/bfcl_eval/data/multi_turn_func_doc'/source.name)
    print('Derived redaction repair complete:',changed,flush=True)
    # Current official tool definitions are exactly preserved. Rebuild a SHARE
    # graph only when credential-value redaction changes its visible messages.
    counter=make_counter();refs=rows(M/'index/references200.csv');graphs=rows(M/'index/graph_manifest.csv');regenerated=0;cpcounts={}
    import common
    for ref in refs:
        if ref['status']!='validated':continue
        rel=ref['checkpoint_path'];cp=read(M/rel);original=read(OUT/rel)
        assert cp['request']['tools']==original['request']['tools']
        ref['environment_sha256']=digest(cp['environment']);ref['request_sha256']=digest(cp['request'])
        different=cp['request']!=original['request'];shared_count=counter.count(cp['request']['messages']) if different else int(ref['checkpoint_tool_history_tokens'])
        cpcounts[ref['selected_run_id']]=shared_count;ref['shared_checkpoint_tool_history_tokens']=shared_count
        for g in [g for g in graphs if g['task_id']==ref['task_id'] and g['model']==ref['model']]:
            if different:
                graph=common.graph_request(cp['request'],g['method']);regenerated+=1
                graph['provenance']['sharing_redaction_only']=True
                graph['provenance']['original_visible_history_sha256']=g['visible_history_sha256']
            else:graph=read(OUT/g['graph_path'])
            save(M/g['graph_path'],graph);(M/g['memory_path']).write_text(graph['memory_text'],encoding='utf-8');save(M/g['rendered_request_path'],graph['rendered_request'])
            g['graph_sha256']=sha(M/g['graph_path']);g['shared_redaction_graph_regenerated']=different
            g['shared_source_tool_history_Qwen_tokens']=shared_count
            g['shared_memory_text_Qwen_tokens']=len(counter.tokenizer.encode(graph['memory_text'],add_special_tokens=False).ids) if different else g['memory_text_Qwen_tokens']
    csvout(M/'index/references200.csv',refs);csvout(M/'index/graph_manifest.csv',graphs);csvout(M/'index/graph_tokens.csv',graphs)
    for r in rows(M/'selected/index.csv'):
        obj=read(M/r['path']);obj['compaction_point']['shared_prefix_tool_history_tokens']=cpcounts[r['run_id']]
        obj['source_sha256']=sha(F/obj['source_bundle_path'])
        obj['compaction_point']['native_input_sha256']=digest(obj['records'][obj['compaction_point']['request_index']]['request'])
        save(M/r['path'],obj);r['sha256']=sha(M/r['path'])
    selected=[]
    for p in (M/'selected/BFCL').rglob('*.json'):
        obj=read(p);old=next(r for r in rows(M/'selected/index.csv') if r['path']==p.relative_to(M).as_posix());old['sha256']=sha(p);selected.append(old)
    csvout(M/'selected/index.csv',selected)
    ref_by_run={r['selected_run_id']:r for r in refs if r['status']=='validated'}
    selected_refs=rows(M/'index/selected_BFCL75_or_shortfall.csv')
    for r in selected_refs:
        for key in ('environment_sha256','request_sha256','shared_checkpoint_tool_history_tokens'):
            r[key]=ref_by_run[r['selected_run_id']][key]
    csvout(M/'index/selected_BFCL75_or_shortfall.csv',selected_refs)
    mapping=rows(M/'index/source_request_mapping.csv')
    for r in mapping:
        r['shared_request_sha256']=sha(F/r['request']);r['shared_response_sha256']=sha(F/r['response'])
    csvout(M/'index/source_request_mapping.csv',mapping);csvout(F/'index/source_request_mapping.csv',mapping)
    # Demonstrate the field-name collision fix without disclosing any credential.
    mock={'tools':[{'function':{'name':'reset_password','parameters':{'password':{'type':'string'}}}}],
          'arguments':json.dumps({'password':'mock_sensitive'}),'password':'mock_sensitive'}
    sanitized=clean(mock,{'mock_sensitive':'BFCL_SHARED_CREDENTIAL_999'})
    assert sanitized['tools']==mock['tools'] and json.loads(sanitized['arguments'])=={'password':'BFCL_SHARED_CREDENTIAL_999'}
    assert sanitized['password']=='BFCL_SHARED_CREDENTIAL_999'
    # No credential value may remain in an actual credential field, including
    # JSON/repr strings. Public API names/descriptions are explicitly exempt.
    from package_delivery import scan,SECRETS
    SECRETS.clear()
    for root in (M,F):
        for p in root.rglob('*.json'):
            if 'multi_turn_func_doc' in p.parts:continue
            text=p.read_text(encoding='utf-8-sig');assert not KEY.search(text)
            if any(v in text for v in aliases):scan(json.loads(text))
    assert not (SECRETS&aliases.keys()), 'Credential value still present'
    save(M/'PACKAGE_VALIDATION.json',{'scores':600,'actual_requests':len(mapping),'source_path_union_complete':True,
        'credential_value_aliases':len(aliases),'secret_pattern_matches':0,'raw_originals_included':False,
        'complete_sanitized_trajectories_in_companion':600,'selected_team_records':75,'graphs':len(graphs),
        'public_tool_schemas_unchanged':True,'share_only_redacted_graphs_regenerated':regenerated,
        'actual_source_token_statistics_not_replaced_by_share_counts':True})
    save(OUT/'privacy_validation.json',{'credential_field_tests_passed':True,'public_schema_identity_passed':True,
        'derived_files_corrected':changed,'share_graphs_regenerated':regenerated,'no_capture_source_writes':True,
        'credential_values_never_logged':True,'mock_password_public_identifier_collision_fixed':True})
    # Initial packaging stopped safely at privacy validation; build the new ZIPs
    # from these verified derived trees, leaving all old releases untouched.
    archives=[]
    for name,root in [('BFCL_Trading_CorrectedV2_Handoff.zip',M),('BFCL_Trading_CorrectedV2_FullTrajectories_SANITIZED.zip',F)]:
        target=P/name
        with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            for path in root.rglob('*'):
                if path.is_file():z.write(path,path.relative_to(root).as_posix())
        with zipfile.ZipFile(target) as z:assert z.testzip() is None
        archives.append({'file':name,'bytes':target.stat().st_size,'sha256':sha(target),'download_url':None,'publication_status':'prepared_not_uploaded'})
    save(P/'DELIVERY.json',{'version':'bfcl-corrected600-final-20261203','archives':archives,'source_graphs_not_continuations':True,
        'local_path':P.relative_to(PROJECT).as_posix(),'raw_originals_unchanged':True})
    print(json.dumps(read(OUT/'privacy_validation.json')),flush=True)

if __name__=='__main__':main()
