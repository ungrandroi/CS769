"""User-requested fixed epoch-one test while epoch two continues unchanged."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil
import time

from cs769.datasets.graph_risk import write,sha
from cs769.tasks.offline_simulation.common import PROJECT,usage
from . import state_checkpoint_training as state
from . import state_training_resume as resumed
from . import mark

ROOT=state.DEFAULT_ROOT.with_name('travel_fifty_v3_epoch1_test')
SCRIPT=PROJECT/'scripts/state_first_epoch_test.py'


def prepare(root):
    source=state.DEFAULT_ROOT
    resumed.verify_resume(source)
    if root.exists():raise FileExistsError('Preserve previous test; no automatic repeat')
    root.mkdir(parents=True)
    (root/'metadata').mkdir();(root/'reports').mkdir();(root/'logs').mkdir()
    for name in ['config.json','splits.json','failure_penalty.json','cases.json',
                 'runtime_sources.json','frozen_inputs.json','epoch_1_validation_recovery.json','epoch_2_resume.json']:
        shutil.copy2(source/'metadata'/name,root/'metadata'/name)
    shutil.copy2(source/'reports/prepared_data.json',root/'reports/prepared_data.json')
    (root/'data').symlink_to(source/'data',target_is_directory=True)
    checkpoint=root/'artifacts/checkpoints/epoch_1.pt'
    checkpoint.parent.mkdir(parents=True)
    checkpoint.symlink_to(source/'artifacts/checkpoints/epoch_1.pt')
    # Share the still-open original cap and lock; do not create a second budget.
    ledger=source/'metadata/live_budget.json'
    if json.loads(ledger.read_text()).get('not_after_unix') is not None:
        raise ValueError('Original shared ledger is closed')
    (root/'metadata/live_budget.json').symlink_to(ledger)
    selected=deepcopy(next(x for x in json.loads((source/'reports/training_history.json').read_text()) if x['epoch']==1))
    selected.update(selection='user_requested_fixed_epoch_1_interim_test',test_outcomes_used=False,
        frozen_unix=time.time(),data_hashes=json.loads((source/'reports/prepared_data.json').read_text())['data_sha256'])
    if sha(checkpoint)!=selected['checkpoint_sha256']:raise ValueError('Epoch-one weight mismatch')
    write(root/'reports/frozen_selection.json',selected)
    write(root/'metadata/manifest.json',{'task':'risk_model_training','formal_task':True,
        'display_name':'risk model training: fixed epoch-one interim test','status':'prepared',
        'source_training_run':str(source),'model_epoch':1})
    protocol={'requested_before_epoch_2_complete':True,'checkpoint_sha256':sha(checkpoint),
        'source_training_run':str(source),'shared_original_budget':str(ledger),
        'selection_rule_unchanged':'Main run still selects strictly by validation mean penalized tokens.',
        'test_does_not_change_training':True,'gpu':7,
        'sources':{str(p.relative_to(PROJECT)):sha(p) for p in [SCRIPT,PROJECT/'tasks/risk_model_training/state_first_epoch_test.py']}}
    write(root/'metadata/interim_test_protocol.json',protocol)
    state.reuse_baseline(root,1)
    resumed.verify_resume(root)
    return {'root':str(root),'checkpoint':selected['checkpoint_sha256'],'gpu':7}


def verify(root):
    resumed.verify_resume(root)
    protocol=json.loads((root/'metadata/interim_test_protocol.json').read_text())
    for name,h in protocol['sources'].items():
        if sha(PROJECT/name)!=h:raise ValueError('Interim test entry changed')
    if sha(root/'artifacts/checkpoints/epoch_1.pt')!=protocol['checkpoint_sha256']:
        raise ValueError('Fixed interim checkpoint changed')
    return protocol


def run(root,authorize):
    if not authorize:raise ValueError('API authorization required')
    protocol=verify(root)
    from . import training
    training.evaluate_split=resumed.evaluate_split
    result=training.test(root,authorize)
    verify(root)
    state.comparison_report(root)
    # If validation later selects epoch one, reuse exactly these complete
    # outcomes; never purchase a second trajectory for the same fixed policy.
    parent=Path(protocol['source_training_run'])
    if sha(parent/'artifacts/checkpoints/epoch_1.pt')!=protocol['checkpoint_sha256']:
        raise ValueError('Parent checkpoint differs')
    links={}
    for outcome in result['learned_operations']['outcomes']:
        n=outcome['number'];folder=root/f'evaluations/test/epoch_1/learned_operations/question_{n}'
        records=[json.loads(s) for s in (folder/'paid_records.jsonl').read_text().splitlines()]
        if sum(x['total_tokens'] for x in usage(records))!=outcome['total_tokens']:
            raise ValueError('Interim actual token accounting mismatch')
        target=parent/f'evaluations/test/epoch_1/learned_operations/question_{n}'
        target.parent.mkdir(parents=True,exist_ok=True)
        if target.exists():raise FileExistsError('Parent already has an epoch-one test; do not overwrite')
        target.symlink_to(folder,target_is_directory=True)
        links[str(n)]={'source':str(folder),'summary_sha256':sha(folder/'summary.json')}
    write(parent/'reports/epoch_1_interim_test_reuse.json',{
        'checkpoint_sha256':protocol['checkpoint_sha256'],'outcomes':links,
        'selection_still_validation_only':True,'test_performed_early_at_user_request':True})
    write(root/'reports/interim_complete.json',{
        'metrics':result['learned_operations']['metrics'],
        'shared_ledger_closed':False,'reason':'Epoch-two main run continues; same original budget remains open.'})
    return result['learned_operations']['metrics']


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['prepare','run'])
    parser.add_argument('--root',type=Path,default=ROOT)
    parser.add_argument('--authorize-api',action='store_true')
    args=parser.parse_args();root=args.root.resolve()
    if args.mode=='prepare':result=prepare(root)
    else:
        try:result=run(root,args.authorize_api)
        except BaseException as error:
            mark(root,'stopped',error=type(error).__name__+': '+str(error))
            raise
    print(json.dumps(result),flush=True)
