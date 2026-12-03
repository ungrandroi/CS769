"""One independent entry point: no inference without explicit run --paid."""
import argparse, json, os, sys
from bootstrap import *
import collector as c

def integrity():
    if not (HERE/'freeze.json').exists():raise c.net.Pause('Correction freeze missing')
    frozen=read(HERE/'freeze.json')
    for name,sha in frozen['files'].items():
        if filehash(HERE/name)!=sha:raise c.net.Pause('Frozen file changed: '+name)
    for name,sha in frozen['dependencies'].items():
        if filehash(PROJECT/name)!=sha:raise c.net.Pause('Shared dependency changed: '+name)

def preflight(require_keys=False):
    integrity();cfg=read(HERE/'config.json');plan=read(HERE/'plan.json')
    assert len(plan)==len({r['run_id'] for r in plan})==600
    assert len({r['task_id'] for r in plan})==40
    assert cfg['history']['strict_checkpoint_min_exclusive']==1200
    from history_counter import make_counter
    counter=make_counter();assert counter.count([{'role':'user','content':'probe'}])==0
    problems=[]
    for item in plan:
        p=HERE/'results/runs'/item['run_id']
        if (p/'summary.json').exists():continue
        if (p/'progress.json').exists():
            state=read(p/'progress.json');logical=p/'requests'/f"{len(state['events'])+1:04d}"
            for ad in (logical/'attempts').glob('*/admission.json'):
                folder=ad.parent
                if not (folder/'response.json').exists() and not (folder/'http_error.json').exists():problems.append(item['run_id']+':ambiguous_inflight')
    keys={key:bool(os.environ.get(key)) for key in ('OPENAI_API_KEY','OPENROUTER_API_KEY')}
    if require_keys and not all(keys.values()):problems.append('Both platform credentials must be present in this process')
    status={'version':cfg['version'],'offline_structure':'passed','keys_set':keys,'paid_readiness':'ready' if not problems and all(keys.values()) else 'blocked',
            'blockers':problems or ([] if all(keys.values()) else ['credentials_missing_in_current_process']),
            'planned':600,'new_reruns':sum(i['action']=='rerun' for i in plan),
            'local_budget_cap_usd':cfg['budget']['new_local_cap_usd'],'paid_calls_this_preflight':0}
    dump(HERE/'validation/preflight.json',status);print(json.dumps(status,ensure_ascii=False))
    if problems:raise c.net.Pause('; '.join(problems))

def main():
    parser=argparse.ArgumentParser();parser.add_argument('command',choices=['preflight','reuse','run','resume','status','report','references','request-pause','clear-pause'])
    parser.add_argument('--paid',action='store_true');parser.add_argument('--models',nargs='+');parser.add_argument('--scenes',nargs='+',type=int)
    args=parser.parse_args()
    if args.command=='request-pause':
        (HERE/'PAUSE_AFTER_TASK').write_text('Pause after complete task, evaluation and atomic saves.\n',encoding='utf-8');print('Pause requested');return
    if args.command=='clear-pause':
        (HERE/'PAUSE_AFTER_TASK').unlink(missing_ok=True);print('Pause marker cleared');return
    if args.command in ('status','report'):
        print(json.dumps(c.report(),ensure_ascii=False));return
    with c.batch_lock():
        if args.command=='preflight':preflight();return
        integrity()
        if args.command=='reuse':
            for item in read(HERE/'plan.json'):
                if item['action']!='rerun':c.import_legacy(item)
            print(json.dumps(c.report(),ensure_ascii=False));return
        if args.command=='references':
            refs=c.process_references();print(json.dumps({'groups':len(refs),'validated':sum(r['status']=='validated' for r in refs)}));return
        if not args.paid:raise c.net.Pause('run/resume requires explicit --paid; no inference performed')
        preflight(require_keys=True)
        cfg=read(HERE/'config.json');models={m['alias']:m for m in cfg['models']};plan=read(HERE/'plan.json')
        if args.models:
            unknown=set(args.models)-set(models)
            if unknown:raise c.net.Pause('Unknown models: '+','.join(sorted(unknown)))
        try:
            for n,item in enumerate(plan,1):
                if args.models and item['model'] not in args.models:continue
                if args.scenes and item['scene'] not in args.scenes:continue
                if (HERE/'PAUSE_AFTER_TASK').exists():raise c.net.Pause('Safe pause marker; no next task started')
                if (HERE/'results/runs'/item['run_id']/'summary.json').exists():continue
                print(f"[{n}/600] {item['run_id']} {item['action']}",flush=True)
                if item['action']=='rerun':c.run_case(item,models[item['model']])
                else:c.import_legacy(item)
                c.report()
        finally:c.report()
        c.process_references();c.report()

if __name__=='__main__':
    try:main()
    except c.net.Pause as exc:
        print('BLOCKED: '+str(exc),flush=True);sys.exit(2)

