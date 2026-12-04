"""Verify a merged corrected handoff, with optional local tool/RNG restores."""
import argparse,csv,hashlib,json,socket,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent
socket.socket.connect=lambda *a,**k:(_ for _ in ()).throw(RuntimeError('Package verification is offline'))
def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def rows(path):
    with Path(path).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def main():
    p=argparse.ArgumentParser();p.add_argument('--companion',type=Path);p.add_argument('--restore',action='store_true');p.add_argument('--tokens',action='store_true');a=p.parse_args()
    roots=[ROOT]+([a.companion.resolve()] if a.companion else [])
    def path(rel):
        if Path(rel).is_absolute() or '\\' in rel:raise ValueError('Not a portable relative index: '+rel)
        for root in roots:
            candidate=(root/rel).resolve()
            if not candidate.is_relative_to(root.resolve()):raise ValueError('Path escape')
            if candidate.is_file():return candidate
        raise FileNotFoundError(rel+' (extract companion into the same root)')
    manifest=read(ROOT/'PACKAGE_SHA256.json')
    for name,h in manifest.items():assert hashlib.sha256(path(name).read_bytes()).hexdigest()==h,name
    scores=rows(ROOT/'index/formal600_corrected.csv');assert len(scores)==len({r['run_id'] for r in scores})==600
    assert sum(r['official_success']=='True' for r in scores)==411
    for row in scores:
        for field in ('source_summary','source_trajectory','effective_score'):path(row[field])
    refs=rows(ROOT/'index/references200.csv');assert len(refs)==200
    graphs=rows(ROOT/'index/graph_manifest.csv')
    for row in graphs:
        for field in ('graph_path','memory_path','rendered_request_path'):path(row[field])
        assert hashlib.sha256(path(row['graph_path']).read_bytes()).hexdigest()==row['graph_sha256']
    for row in rows(ROOT/'index/history_per_request.csv'):
        path(row['actual_request_path']);path(row['actual_response_path'])
    for row in rows(ROOT/'index/physical_ledger_requests.csv'):path(row['ledger_path'])
    selected=rows(ROOT/'selected/index.csv');assert len(selected)==75
    for row in selected:
        record=read(path(row['path']));cp=record['compaction_point'];index=cp['request_index']
        assert sum(bool(r.get('compaction_before')) for r in record['records'])==1
        assert record['records'][index]['compaction_before']
        assert cp['prefix_tool_history_tokens']>1200 and record['actual_tool_calls']>=5
        assert len(record['all_repeats'])==3
        assert all(r['actual_call_count']<=1 for r in record['records'])
        assert all(len(r['executed_calls'])==r['actual_call_count'] for r in record['records'])
        assert len(record['actual_calls_with_observations'])==record['actual_tool_calls']
        assert hashlib.sha256(path(row['path']).read_bytes()).hexdigest()==row['sha256']
    restored=0;counted=0
    if a.restore:
        sys.path.insert(0,str(ROOT/'code/local'));import common
        common.BFCL=ROOT/'code/bfcl'
        sys.path.insert(0,str(common.BFCL))
        for row in refs:
            if row['status']!='validated':continue
            checkpoint=read(path(row['checkpoint_path']));t=read(path('public_tasks/'+row['task_id']+'.json'))
            env=common.Environment(t,checkpoint['environment_seed']);env.restore(checkpoint['environment'])
            assert env.snapshot()==checkpoint['environment'];restored+=1
        import bfcl_eval
        assert Path(bfcl_eval.__file__).resolve().is_relative_to((ROOT/'code/bfcl').resolve())
    if a.tokens:
        sys.path.insert(0,str(ROOT/'code/corrected'))
        from vendor_vehicle_history_counter import Counter
        counter=Counter(ROOT/'code/corrected/tokenizer')
        for row in refs:
            if row['status']!='validated':continue
            checkpoint=read(path(row['checkpoint_path']))
            actual=counter.count(checkpoint['request']['messages'])
            expected=int(row.get('shared_checkpoint_tool_history_tokens') or row['checkpoint_tool_history_tokens'])
            assert actual==expected>1200;counted+=1
    print(json.dumps({'files_verified':len(manifest),'scores':600,'success':411,'failure':189,
        'graphs':len(graphs),'selected_team_records':len(selected),'restored':restored,'Qwen_checkpoints_counted':counted,'no_network_or_API':True}))
if __name__=='__main__':main()
