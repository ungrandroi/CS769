"""Freeze a separate protocol, preserving the original development split."""
import copy, csv, json, shutil
from bootstrap import *

def main():
    if (HERE/'config.json').exists():
        raise RuntimeError('Preparation already saved; no silent config overwrite')
    old = read(HERE.parent/'bfcl_trading_minreason_v3/config.json')
    models = copy.deepcopy(old['models'])
    for model in models:
        if model['alias'] == 'claude':
            cat = read(HERE/'public/haiku_endpoints.json')['data']
            endpoint = next(e for e in cat['endpoints'] if e['tag'] == 'anthropic')
            model_catalog=read(HERE/'public/haiku_model_catalog.json')
            model.update(alias='haiku55', id=cat['id'], canonical_slug=model_catalog['canonical_slug'],
                         provider_name='Anthropic', provider_tag='anthropic', pricing=endpoint['pricing'],
                         context_length=endpoint['context_length'], supported_parameters=endpoint['supported_parameters'],
                         reasoning_request={'enabled': False}, reasoning_mode='off',
                         disable_status='documented_off_live_verification_pending', cache_mode='anthropic_automatic_ephemeral')
        elif model['alias'] == 'gpt':
            model.update(id='gpt-5.1-2025-11-13', canonical_slug='gpt-5.1-2025-11-13',
                         provider_tag='openai_native',provider_name='OpenAI', context_length=400000,
                         pricing={'prompt':'0.00000125','completion':'0.00001','input_cache_read':'0.000000125'},
                         reasoning_mode='off', reasoning_request={'effort':'none'},cache_mode='automatic')
        else:
            cat = read(HERE/f"public/{model['alias']}_endpoints.json")['data']
            endpoint = next(e for e in cat['endpoints'] if e['tag']==model['provider_tag'])
            model.update(pricing=endpoint['pricing'], context_length=endpoint['context_length'],
                         supported_parameters=endpoint['supported_parameters'],
                         cache_mode='provider_default_observed_cache' if model['alias']=='qwen' else 'provider_implicit')
        model['platform'] = 'openai' if model['alias']=='gpt' else 'openrouter'
        model['minimum_interval_seconds'] = 3.2
        model['paid_validation'] = 'not_run'
    cfg = {'version':'bfcl-trading-corrected-v2-r2-20261203', 'seed':42, 'models':models,
           'max_output_tokens':4096, 'max_decisions_per_user_turn':64, 'max_additional_http429_retries':2,
           'budget':{'new_local_cap_usd':None,'authorized_by_user':'2026-12-03 no additional spending cap',
                     'old_ledgers_immutable':True,'unknown_cost_not_zero':True,'platform_quota_errors_pause':True},
           'history':{'counter':'Qwen3.8-27B official HF tokenizer/template; team vehicle delta',
                      'strict_checkpoint_min_exclusive':1200,'terminal_min_exclusive':1200,'minimum_actual_calls':5,
                      'template_tools':[], 'private_reasoning_in_metric':False},
           'selection':'eligible repeats: terminal history desc, actual calls desc, repeat asc; NEVER official success',
           'breakpoint':'before N-1 actual call; if history <=1000 use before N; then STRICT >1200 admission',
           'single_tool':'multiple proposed calls -> zero executed; rejection for each; failed named invocation counts one',
           'scope':'BFCL trading development only; steps1-3. Existing40 stage4/5 pilot remains historical.',
           'reuse':'old observationally compliant single-tool terminal results only; transport version recorded; no relabelling'}
    dump(HERE/'config.json',cfg)
    sel = read(HERE.parent/'bfcl_trading_v1/selection.json')
    shutil.copyfile(HERE.parent/'bfcl_trading_v1/selection.json', HERE/'selection.json')
    audit = {r['run_id']:r for r in csv.DictReader((HERE.parent/'bfcl_md_compliance_20261203/runs600.csv').open(encoding='utf-8-sig'))}
    formal = {r['run_id']:r for r in csv.DictReader((HERE.parent/'bfcl_final_offline_20261128/formal600_with_supplement.csv').open(encoding='utf-8-sig'))}
    plans=[]
    for scene in sel['development']:
        for variant,field in [('base','Multi-turn Base 题目 ID'),('long_context','Multi-turn + Long Context 题目 ID')]:
            for model in models:
                for repeat in (1,2,3):
                    alias=model['alias']; oldalias='claude' if alias=='haiku55' else alias
                    tid=scene[field]; oldid=f'{tid}__{oldalias}__r{repeat}'
                    ar=audit[oldid]; source=PROJECT/ar['source_path']; fr=formal[oldid]
                    reasons=[]
                    if alias=='haiku55':reasons.append('replace_sonnet45_with_haiku55')
                    if ar['observational_single_tool_only']!='True':reasons.append('old_multi_tool_execution')
                    if ar['stop_reason']!='complete':reasons.append('old_turn_limit_or_incomplete')
                    # Native OpenAI fixed snapshot and explicit Alibaba cache are
                    # new controlled conditions; mixed old routes/cache not reused.
                    if alias=='gpt':
                        native=read(HERE.parent/'bfcl_trading_dual_v11/results/ledger.openai.json')['requests']
                        native_ids={r.get('generation_id') for r in native if r.get('accounted_cost_usd') is not None}
                        history=read(source)
                        if not all(e['response'].get('id') in native_ids for e in history['events']):
                            reasons.append('uniform_native_openai_snapshot')
                    # Existing Qwen responses already confirm provider cache reads;
                    # an extra explicit cache mode is unnecessary and not imposed.
                    plan={'run_id':f'{tid}__{alias}__r{repeat}','task_id':tid,'scene':int(scene['场景编号']),
                          'variant':variant,'model':alias,'repeat':repeat,'environment_seed':42,
                          'action':'rerun' if reasons else 'reuse_observed_single_tool', 'rerun_reasons':reasons,
                          'old_run_id':oldid,'old_trajectory':source.relative_to(PROJECT).as_posix(),
                          'old_trajectory_sha256':filehash(source),'old_official_success':fr['official_success'],
                          'old_stop_reason':ar['stop_reason'],'source_score_row':fr}
                    plans.append(plan)
    assert len(plans)==len({r['run_id'] for r in plans})==600
    dump(HERE/'plan.json',plans)
    src=SOURCE_FILE=PROJECT.parents[1]/'CS769-upload/scripts/workflows/vehicle_history_counter.py'
    content=src.read_text(encoding='utf-8').replace(".read_text())", ".read_text(encoding='utf-8'))")
    (HERE/'vendor_vehicle_history_counter.py').write_text(content,encoding='utf-8')
    dump(HERE/'counter_source.json',{'repository':'https://github.com/ungrandroi/CS769',
        'commit':'c50de4d70a004e7a4684d7a4d9817730ea132875',
        'path':'scripts/workflows/vehicle_history_counter.py','original_sha256':filehash(src),
        'local_change':'explicit UTF-8 template read only','local_sha256':filehash(HERE/'vendor_vehicle_history_counter.py')})
    print(json.dumps({'planned_runs':600,'rerun':sum(p['action']=='rerun' for p in plans),
                      'reuse_candidates':sum(p['action']!='rerun' for p in plans)},ensure_ascii=False))

if __name__=='__main__':main()
