"""Offline official score supplements and a unique, authoritative corrected600."""
import collections,copy,socket,time,traceback
from decimal import Decimal
from shared import *
socket.socket.connect=lambda *a,**k:(_ for _ in ()).throw(RuntimeError('Offline reconciliation: networking disabled'))

def main():
    with capture.batch_lock():
        capture_cli.integrity();plan=read(CAPTURE/'plan.json')
        assert len(plan)==len({r['run_id'] for r in plan})==600
        protected=[CAPTURE/'config.json',CAPTURE/'freeze.json',CAPTURE/'plan.json',CAPTURE/'results/ledger.json']
        for item in plan:
            folder=CAPTURE/'results/runs'/item['run_id']
            protected.extend(p for p in (folder/'summary.json',folder/'official_score.json',folder/'score_error.json',folder/'trajectory.json') if p.exists())
        if not (OUT/'preservation_before.json').exists():save(OUT/'preservation_before.json',{p.relative_to(PROJECT).as_posix():sha(p) for p in protected})
        old={r['run_id']:r for r in rows(PROJECT/'outputs/bfcl_final_offline_20261128/formal600_with_supplement.csv')}
        results=[];supplement=[]
        for item in plan:
            rid=item['run_id'];folder=CAPTURE/'results/runs'/rid;summary=read(folder/'summary.json');score=None
            if (folder/'official_score.json').exists():score=read(folder/'official_score.json')
            elif item['action']!='rerun':
                original=old[item['old_run_id']];sp=Path(original.get('supplemental_score_path') or Path(original['original_summary_path']).parent/'official_score.json')
                if sp.exists():score=read(sp)
            valid=summary.get('official_success');score_source='frozen_run_summary_and_official_record'
            if valid is None:
                state=read(folder/'trajectory.json')
                if summary['stop_reason']!='complete' or state['turn']!=len(task(item['task_id'])['question']):
                    raise RuntimeError('Incomplete trajectory is not an offline score candidate: '+rid)
                dest=OUT/'supplemental_scores'/rid
                if (dest/'result.json').exists():grade=read(dest/'result.json');score=read(dest/'official_score.json')
                else:
                    started=time.perf_counter();raw=official_score(task(item['task_id']),state['decoded']);score=safe(raw)
                    assert score['valid']==raw['valid']
                    save(dest/'official_score.json',score);save(dest/'official_score.typed.json',pack(raw))
                    grade={'run_id':rid,'official_success':bool(raw['valid']),'evaluator_seconds':time.perf_counter()-started,
                        'official_evaluator_unchanged':True,'model_rerun':False,'source_trajectory':(folder/'trajectory.json').relative_to(PROJECT).as_posix(),
                        'trajectory_sha256':sha(folder/'trajectory.json'),'decoded_sha256':digest(state['decoded']),
                        'original_summary_sha256':sha(folder/'summary.json'),'original_error_sha256':sha(folder/'score_error.json'),
                        'original_exception':'TypeError: Object of type set is not JSON serializable','serialization':'@set/@tuple tags; typed complete return also saved'}
                    save(dest/'result.json',grade)
                    save(dest/'original_exception.json',read(folder/'score_error.json'))
                valid=grade['official_success'];supplement.append(grade);score_source='offline_official_supplement_set_serialization'
            if score is not None and isinstance(score.get('valid'),bool):assert score['valid']==valid,rid
            error_type=((score or {}).get('error_type') or old[item['old_run_id']].get('official_error_type') if item['action']!='rerun' else (score or {}).get('error_type')) if not valid else None
            stop=summary.get('stop_reason')
            # Observed checker/stop categories, not invented causal attribution.
            if valid:failure='success'
            elif stop and stop!='complete':failure='run_limit_or_stop:'+stop
            elif error_type:failure='official_acceptance:'+str(error_type)
            else:failure='official_failure_details_not_recorded'
            oldrow=old[item['old_run_id']]
            results.append({'run_id':rid,'task_id':item['task_id'],'scene':item['scene'],'variant':item['variant'],
                'model':item['model'],'model_name':'Claude Haiku5.5' if item['model']=='haiku55' else item['model'],
                'repeat':item['repeat'],'origin':'corrected_rerun' if item['action']=='rerun' else 'compatible_historical_reuse',
                'official_success':valid,'status':'official_success' if valid else 'official_failure','score_source':score_source,
                'stop_reason':stop,'official_error_type':error_type,'observed_failure_category':failure,
                'old_run_id':item['old_run_id'],'old_model':'Claude Sonnet4.5' if item['model']=='haiku55' else item['model'],
                'old_official_success':oldrow['official_success']=='True','same_base_model_for_comparison':item['model']!='haiku55',
                'source_summary':(folder/'summary.json').relative_to(PROJECT).as_posix(),
                'source_trajectory':item['old_trajectory'] if item['action']!='rerun' else (folder/'trajectory.json').relative_to(PROJECT).as_posix(),
                'effective_score':(OUT/'supplemental_scores'/rid/'official_score.json').relative_to(PROJECT).as_posix() if score_source.startswith('offline') else None})
        assert len(results)==600 and all(isinstance(r['official_success'],bool) for r in results)
        csvout(OUT/'formal600_corrected.csv',results);csvout(OUT/'supplemental9.csv',supplement)
        for fields,name in [(('model',),'by_model.csv'),(('model','variant'),'by_model_variant.csv'),(('scene','model','variant'),'by_scene_model_variant.csv'),(('scene',),'by_scene.csv'),(('origin',),'by_origin.csv')]:
            groups=collections.defaultdict(list)
            for row in results:groups[tuple(row[f] for f in fields)].append(row)
            table=[]
            for keys,rr in groups.items():
                successes=sum(r['official_success'] for r in rr);oldsuccess=sum(r['old_official_success'] for r in rr)
                table.append(dict(zip(fields,keys))|{'scored':len(rr),'success':successes,'failure':len(rr)-successes,
                    'success_rate':successes/len(rr),'distinct_task_conditions':len({r['task_id'] for r in rr}),
                    'distinct_scenes':len({r['scene'] for r in rr}),'old_success':oldsuccess,'old_success_rate':oldsuccess/len(rr),
                    'mixed_models_comparison_warning':'Sonnet4.5 -> Haiku5.5 is a model change, not a paired same-model performance claim' if any(r['model']=='haiku55' for r in rr) else ''})
            csvout(OUT/name,table)
        fail=collections.Counter((r['model'],r['variant'],r['observed_failure_category']) for r in results)
        csvout(OUT/'failure_categories.csv',[{'model':k[0],'variant':k[1],'observed_category':k[2],'runs':n} for k,n in fail.items()])
        save(OUT/'score_validation.json',{'planned':600,'unique_runs':600,'scored':600,'success':sum(r['official_success'] for r in results),
            'failure':sum(not r['official_success'] for r in results),'supplemented_offline':len(supplement),'old_success':445,
            'corrected_reruns':sum(r['origin']=='corrected_rerun' for r in results),'historical_reused':sum(r['origin']!='corrected_rerun' for r in results),
            'original_summaries_not_overwritten':True,'no_model_calls':True})
        before=read(OUT/'preservation_before.json');assert all(sha(PROJECT/p)==h for p,h in before.items())
        print(json.dumps(read(OUT/'score_validation.json'),ensure_ascii=False))

if __name__=='__main__':main()
