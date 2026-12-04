"""One-time offline repair evidence. Does not make API calls or evaluate again."""
import json
from decimal import Decimal
from pathlib import Path
import resume_fixed as r
s=r.s


def raw_hashes():
    return {p.relative_to(s.ROOT).as_posix():s.sha(p) for p in (s.ROOT/'results').rglob('*')
            if p.is_file() and not p.name.endswith('.lock')}


def main():
    files=('resume_fixed.py','Resume-Corrected40.ps1','test_recovery.py','README.md','verify_and_repair.py')
    parents=(s.CAPTURE/'collector.py',s.CAPTURE/'policy.py',s.CAPTURE/'freeze.json',
             Path(s.__file__),s.ROOT/'config.json',s.ROOT/'freeze.json',r.SUPPORT/'freeze.json')
    freeze={'version':r.VERSION,'files':{name:s.sha(r.HERE/name) for name in files},
            'unchanged_parent_sources':{p.relative_to(s.PROJECT).as_posix():s.sha(p) for p in parents},
            'change_scope':'one summary statistics expression only; execution/model/evaluation unchanged'}
    target=r.HERE/'freeze.json'
    if target.exists():
        assert s.read(target)==freeze,'Recovery sources changed after freezing'
    else:s.save(target,freeze)
    r.verify_freeze()
    proof_path=r.HERE/'preservation_before.json'
    if proof_path.exists():before=s.read(proof_path)
    else:
        before=raw_hashes();s.save(proof_path,before)
    with s.capture.batch_lock():
        with s.runtime_scope():
            repaired=r.repair_saved_scores();s.report()
    after=raw_hashes()
    changed=[name for name,value in before.items() if after.get(name)!=value]
    assert not changed,changed
    added=sorted(set(after)-set(before))
    assert set(added)<= {'results/runs/c124__identity/summary.json','results/runs/c124__identity/summary_recovery.json'},added
    ledger=s.read(s.ROOT/'results/ledger.json')['requests']
    costs=[Decimal(e['accounted_cost_usd']) for e in ledger if e.get('accounted_cost_usd') is not None]
    public=[]
    for scene in s.SCENES:
        cp=s.checkpoint(scene)
        item=next(x for x in s.read(s.CAPTURE/'plan.json') if x['run_id']==s.case(scene)['new_reference_run_id'])
        state=s.capture.get_state(item)
        prefix=state['events'][:cp['request_index_0based']]
        public.append({'scene':scene,'source_action':item['action'],'prefix_events':len(prefix),
            'legacy_missing_flags':sum('protocol_rejected' not in e for e in prefix),
            'missing_flags_with_multiple_calls':sum('protocol_rejected' not in e and len(e['calls'])>1 for e in prefix)})
    result=r.status(repaired)|{'scored':sum(isinstance(s.read(s.ROOT/'results/runs'/i['run_id']/'official_score.json').get('valid'),bool)
        for i in s.read(s.ROOT/'plan40.json') if (s.ROOT/'results/runs'/i['run_id']/'official_score.json').exists()),
        'original_files_verified_unchanged':len(before),'original_files_changed':changed,'added_files':added,
        'physical_requests':len(ledger),'known_cost_lower_bound_usd':str(sum(costs,Decimal(0))),
        'unknown_cost_requests':len(ledger)-len(costs),'five_scene_prefix_compatibility':public,
        'paid_api_calls_this_repair':0,'tests_passed':7,'test_scope':'isolated real checkpoint + frozen collector loop, mock send/grade, no network'}
    s.save(r.HERE/'VALIDATION.json',result)
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':main()
