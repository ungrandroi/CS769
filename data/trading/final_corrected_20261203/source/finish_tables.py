"""Join observed resources/trace errors to final scores; do not infer causes."""
import collections
from decimal import Decimal
from shared import *

def main():
    grades=rows(OUT/'formal600_corrected.csv');metrics={r['run_id']:r for r in rows(OUT/'history_per_run600.csv')}
    physical=rows(OUT/'physical_ledger_requests.csv');complete=[]
    for grade in grades:
        row=grade|metrics[grade['run_id']]
        row['failure_interpretation']='Observed official error/stop category; visible tool errors are supporting observations, not proven root cause'
        new=[p for p in physical if p['phase']=='corrected_rerun' and p['owner']==row['run_id']]
        row['new_physical_requests']=len(new)
        row['new_known_cost_lower_bound_usd']=str(sum((Decimal(p['known_cost_usd']) for p in new if p['known_cost_usd']),Decimal(0)))
        row['new_unknown_cost_requests']=sum(not p['known_cost_usd'] for p in new)
        complete.append(row)
    csvout(OUT/'results_resources600.csv',complete)
    csvout(OUT/'failure_evidence.csv',[r for r in complete if r['official_success']=='False'])
    output=[]
    for fields in [('model','variant'),('model','origin'),('model','official_success')]:
        groups=collections.defaultdict(list)
        for row in complete:groups[tuple(row[k] for k in fields)].append(row)
        for keys,rr in groups.items():
            result=dict(zip(fields,keys));result['grouping']='|'.join(fields);result['runs']=len(rr)
            result['success']=sum(r['official_success']=='True' for r in rr)
            result['model_rounds']=sum(int(r['model_decision_rounds']) for r in rr)
            result['actual_tools']=sum(int(r['actual_tool_calls']) for r in rr)
            for metric in ('server_input_tokens','server_output_tokens','server_cached_input_tokens','server_cache_write_tokens','server_reasoning_tokens','server_total_tokens','request_seconds','tool_seconds'):
                vals=[float(r[metric+'_known_sum']) for r in rr if r[metric+'_known_sum']]
                result[metric+'_known_sum']=sum(vals) if vals else None
                result[metric+'_runs_with_measurement']=len(vals)
            result['input_per_round_total_over_total']=result['server_input_tokens_known_sum']/result['model_rounds'] if result['server_input_tokens_known_sum'] is not None else None
            runmeans=[float(r['server_input_tokens_known_sum'])/int(r['model_decision_rounds']) for r in rr if r['server_input_tokens_known_sum']]
            result['mean_of_run_mean_input']=sum(runmeans)/len(runmeans) if runmeans else None
            result['logical_requests_attributed_known_cost_usd']=str(sum((Decimal(r['logical_requests_known_cost_usd']) for r in rr),Decimal(0)))
            result['new_physical_requests']=sum(int(r['new_physical_requests']) for r in rr)
            result['new_known_cost_lower_bound_usd']=str(sum((Decimal(r['new_known_cost_lower_bound_usd']) for r in rr),Decimal(0)))
            result['new_unknown_cost_requests']=sum(int(r['new_unknown_cost_requests']) for r in rr)
            result['end_to_end_wall_seconds']=None
            result['timing_basis']='recorded transport/tool sums; legacy transport may include rate wait; no common end-to-end wall clock'
            result['cache_is_input_subset']=True
            output.append(result)
    csvout(OUT/'resources_by_model_variant_origin_outcome.csv',output)
    print('Resource joins complete, 600 rows; successful/failed runs shown separately')

if __name__=='__main__':main()
