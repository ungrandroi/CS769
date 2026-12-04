"""Cheap joins on completed counts; never re-tokenizes or reruns trajectories."""
from shared import *
import collections

def main():
    refs=[r for r in rows(OUT/'references200.csv') if r['status']=='validated']
    selected=rows(OUT/'selected_BFCL75_or_shortfall.csv')
    metrics={r['run_id']:r for r in rows(OUT/'history_per_run600.csv')}
    output=[]
    for label,rr in [('all_validated_84',refs),('team_selected_75',selected)]:
        for model in ('muse','qwen','gpt','gemini','haiku55'):
            for variant in ('base','long_context'):
                group=[r for r in rr if r['model']==model and metrics[r['selected_run_id']]['variant']==variant]
                for metric in ('checkpoint_tool_history_tokens','terminal_tool_history_tokens'):
                    output.append({'population':label,'model':model,'variant':variant,'metric':metric,**distributions([int(r[metric]) for r in group])})
    csvout(OUT/'reference_length_distributions.csv',output)
    rules={'tokenizer':'Qwen/Qwen3.8-27B','revision':'37561816e66b5b9153b1b64c10968c18c1e6f4a0',
           'tools_history':'template(full visible messages, tools=[]) minus template(remove calls and observations, tools=[])',
           'all_history':'template(remove system/developer messages, tools=[])',
           'fixed_input':'template(actual messages, actual tools) minus all_history',
           'checkpoint_population_note':'history_distributions contains per-repeat protocol candidates, including ineligible repeats; only reference_length_distributions describes validated/selected reference checkpoints',
           'selected_total':len(selected),'selected_base':sum(metrics[r['selected_run_id']]['variant']=='base' for r in selected),
           'selected_long_context':sum(metrics[r['selected_run_id']]['variant']=='long_context' for r in selected),
           'no_service_token_or_cost_equivalence_claim':True}
    save(OUT/'COUNTING_SCOPE.json',rules)
    print(json.dumps({'validated':len(refs),'selected':len(selected),'selected_long':rules['selected_long_context'],'source_counts_recomputed':False}))

if __name__=='__main__':main()
