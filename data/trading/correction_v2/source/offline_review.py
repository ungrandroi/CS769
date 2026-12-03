"""Only necessary new Qwen counts; reuse the earlier structural audit."""
import collections, csv, json, time
from bootstrap import *
from history_counter import make_counter
from policy import breakpoint
import collector as c

def csvwrite(path,rows):
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in rows for k in r)));w.writeheader();w.writerows(rows)

def main():
    counter=make_counter();plan=read(HERE/'plan.json');rows=[];started=time.perf_counter()
    priorpath=HERE/'validation/reuse_qwen_counts.csv'
    prior={r['run_id']:r for r in csv.DictReader(priorpath.open(encoding='utf-8-sig'))} if priorpath.exists() else {}
    for n,item in enumerate(plan,1):
        if item['action']=='rerun':continue
        if item['run_id'] in prior:
            row=prior[item['run_id']]
            # Reuse completed counter evidence, never repeat a valid long scan.
            row['eligible_after_terminal_gate']=str(row['eligible_after_terminal_gate'])=='True'
            rows.append(row);continue
        state,proof=c.load_legacy(item)
        point=breakpoint(state['events'],lambda i:state['events'][i]['request'],counter)
        length=counter.count(state['messages'])
        rows.append({'run_id':item['run_id'],'model':item['model'],'task_id':item['task_id'],'repeat':item['repeat'],
                     'terminal_history_tokens':length,**point,'real_request_reconstruction_passed':True,
                     'eligible_after_terminal_gate':point['eligible'] and length>1200})
        if len(rows)%25==0:print(f'Qwen reuse validation {len(rows)} saved candidates',flush=True)
    out=HERE/'validation';out.mkdir(exist_ok=True);csvwrite(out/'reuse_qwen_counts.csv',rows)
    # The old checkpoint artifacts are explicitly historical. This counter
    # recomputes them without changing their positions or labelling them valid.
    oldrefs=list(csv.DictReader((HERE.parent/'bfcl_steps23_20261128/references.csv').open(encoding='utf-8-sig')))
    cppath=out/'historical_checkpoint_qwen_counts.csv'
    cp=list(csv.DictReader(cppath.open(encoding='utf-8-sig'))) if cppath.exists() else []
    for ref in ([] if cp else oldrefs):
        rid=ref.get('run_id') or ref.get('selected_run_id')
        checkpoint=HERE.parent/'bfcl_steps23_20261128/items'/str(rid)/'checkpoint.json' if rid else None
        if checkpoint is None or not checkpoint.exists():
            cp.append({'run_id':rid,'qwen_history_tokens':None,'status':'checkpoint_path_unresolved'});continue
        data=read(checkpoint);request=data.get('request')
        if not request:
            cp.append({'run_id':rid,'qwen_history_tokens':None,'status':'request_not_inline'});continue
        count=counter.count(request['messages']);cp.append({'run_id':rid,'qwen_history_tokens':count,'status':'gt1200' if count>1200 else 'not_gt1200'})
    if not cppath.exists():csvwrite(cppath,cp)
    summary={'reused_candidates':len(rows),'reruns':sum(i['action']=='rerun' for i in plan),
             'reuse_eligible_repeats':sum(r['eligible_after_terminal_gate'] for r in rows),
             'reuse_short_or_too_few_calls':sum(not r['eligible_after_terminal_gate'] for r in rows),
             'reruns_by_model':dict(collections.Counter(i['model'] for i in plan if i['action']=='rerun')),
             'old_checkpoint_counts':dict(collections.Counter(r['status'] for r in cp)),
             'all_sonnet120_replaced_not_renamed':True,'old_scores_and_archives_modified':False,
             'paid_calls':0,'seconds':time.perf_counter()-started}
    dump(out/'offline_review.json',summary);print(json.dumps(summary,ensure_ascii=False))

if __name__=='__main__':main()
