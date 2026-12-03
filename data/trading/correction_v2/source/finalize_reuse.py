"""One pre-freeze evidence refinement; no score- or outcome-based selection."""
from bootstrap import *

def main():
    if (HERE/'freeze.json').exists() or (HERE/'results').exists():
        raise RuntimeError('Must finalize reuse before freezing or starting corrected results')
    plan=read(HERE/'plan.json');backup=HERE/'plan_before_native_reuse.json'
    if backup.exists():raise RuntimeError('Reuse refinement already saved')
    native=read(HERE.parent/'bfcl_trading_dual_v11/results/ledger.openai.json')['requests']
    ids={r.get('generation_id') for r in native if r.get('accounted_cost_usd') is not None}
    dump(backup,plan);reused=[]
    for item in plan:
        if item['model']!='gpt' or item['rerun_reasons']!=['uniform_native_openai_snapshot']:continue
        state=read(PROJECT/item['old_trajectory'])
        if all(e['response'].get('id') in ids for e in state['events']):
            item.update(action='reuse_observed_single_tool',rerun_reasons=[],
                additional_reuse_basis='Every saved response ID has settled native OpenAI ledger evidence; fixed snapshot, none, single-call, complete')
            reused.append(item['run_id'])
    dump(HERE/'plan.json',plan)
    dump(HERE/'planning_revision.json',{'preliminary_reruns':389,'final_reruns':sum(i['action']=='rerun' for i in plan),
        'additional_native_gpt_reuse':reused,'selection_reads_scores':False,'changed_before_freeze_and_before_any_new_run':True})
    print('Additional fully-native GPT reused:',len(reused))

if __name__=='__main__':main()
