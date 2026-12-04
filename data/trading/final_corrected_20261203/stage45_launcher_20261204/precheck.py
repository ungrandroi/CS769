"""No inference: frozen configuration, exact fixed40 and cooperative lock."""
import json,sys
from summarize import s,ROOT,SOURCE,HERE,read,save
def main():
    if (HERE/'freeze.json').exists():
        for name,value in read(HERE/'freeze.json')['helper_files'].items():assert s.sha(HERE/name)==value,'Reporting helper changed: '+name
    s.integrity();plan=read(ROOT/'plan40.json');compat=s.rows(SOURCE/'stage45_compatibility40.csv')
    expected={(int(r['scene']),r['group']) for r in compat}
    assert len(plan)==len(compat)==len(expected)==40
    assert expected=={(int(r['scene']),r['group']) for r in plan}
    assert all(r['readiness']=='ready' for r in plan)
    with s.capture.batch_lock():pass
    model=s.model();assert model['platform']=='openai' and model['id']=='gpt-5.1-2025-11-13'
    result={'planned':40,'ready':40,'model':model['id'],'platform':'openai','reasoning_effort':'none',
        'openai_api_key_set':bool(s.os.environ.get('OPENAI_API_KEY')),'cooperative_collector_lock_free':True,
        'existing_terminal_summaries':sum((ROOT/'results/runs'/r['run_id']/'summary.json').exists() for r in plan),
        'old600_recollection':False,'paid_calls':0,'execution_config_changed':False}
    save(HERE/'readiness.json',result);print(json.dumps(result))
if __name__=='__main__':
    try:main()
    except (AssertionError,s.net.Pause) as e:print('BLOCKED: '+str(e));sys.exit(2)
