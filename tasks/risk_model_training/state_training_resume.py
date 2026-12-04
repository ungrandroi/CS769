"""Resume the authorized v3 training from epoch-one weights after validation.

Adam moments, scaler and RNG were not saved by the original implementation.
Reinitialize them explicitly; preserve all old weights, data and paid attempts.
From this recovery onwards, persist complete local restart checkpoints.
"""
import argparse
from copy import deepcopy
import json
import math
from pathlib import Path
import random
import statistics
import subprocess
import time

from cs769.datasets.graph_risk import write,sha
from cs769.datasets.graph_risk.operation_training import load_decisions
from cs769.models.graph_memory.operation_space import render_input
from cs769.models.risk_model.operation_reward import OperationRewardModel
from cs769.tasks.offline_simulation.common import PROJECT
from .metrics import summarize
from . import state_checkpoint_training as state
from .state_validation_recovery import verify_state
from . import mark

SCRIPT=PROJECT/'scripts/state_training_resume.py'
PROVENANCE='metadata/epoch_2_resume.json'


def verify_resume(root):
    config,changed=verify_state(root)
    proof=json.loads((root/PROVENANCE).read_text())
    for name,h in proof['resume_sources'].items():
        if sha(PROJECT/name)!=h:raise ValueError('Resume source changed: '+name)
    return config


def save_full_state(root,model,optimizer,scaler,done,order,losses):
    torch=model.torch
    destination=root/'artifacts/full_training_state'/f'epoch_2_decisions_{done:04d}.pt'
    if destination.exists():raise FileExistsError('Preserve previous restart checkpoint')
    destination.parent.mkdir(exist_ok=True)
    state_dict={k:p.detach().cpu().clone() for k,p in model.model.named_parameters() if p.requires_grad}
    content={'model':state_dict,'optimizer':optimizer.state_dict(),'scaler':scaler.state_dict(),
        'torch_rng':torch.get_rng_state(),'cuda_rng':torch.cuda.get_rng_state_all(),
        'python_rng':random.getstate(),'epoch':2,'decisions_done':done,
        'decision_order':order,'candidate_losses':losses,
        'data_sha256':json.loads((root/'reports/prepared_data.json').read_text())['data_sha256'],
        'resume_provenance':PROVENANCE}
    temporary=destination.with_suffix('.writing')
    torch.save(content,temporary)
    temporary.rename(destination)
    write(root/'reports/latest_full_training_state.json',{
        'path':str(destination.relative_to(root)),'sha256':sha(destination),
        'epoch':2,'decisions_done':done,'optimizer_scaler_rng_saved':True})


def train(root, authorize_api=False):
    config = json.loads((root / 'metadata/config.json').read_text())
    if not (root / 'reports/model_precheck.json').exists():
        raise ValueError('Run the real model precheck first')
    if (root / 'artifacts/checkpoints/epoch_2.pt').exists():
        raise FileExistsError('Epoch two already saved; do not retrain it')
    if not authorize_api:
        raise ValueError('Training selects checkpoints by actual validation rollouts; use --authorize-api')
    from . import mark
    mark(root, 'training')
    model = OperationRewardModel(config['training'],root/'artifacts/checkpoints/epoch_1.pt')
    torch = model.torch
    rows = load_decisions(root, 'train')
    if any(r['split'] != 'train' for r in rows):
        raise ValueError('Nontraining labels in optimizer data')
    parameters = [p for p in model.model.parameters() if p.requires_grad]
    optimizer = torch.optim.AdamW(parameters, lr=config['training']['learning_rate'], weight_decay=.01)
    scaler = torch.amp.GradScaler('cuda', init_scale=128.)
    # Epoch-one validation is complete. No optimizer/scaler/RNG state was
    # saved before the independent-code freeze interruption; disclose this
    # recovery rather than call it an uninterrupted two-epoch run.
    first = json.loads((root/'reports/validation_epoch_1.json').read_text())['learned_operations']['metrics']
    probe = render_input(rows[0]['information'],rows[0]['candidates'][0]['operation'])
    import hashlib
    first_row = {'epoch':1,'checkpoint':'artifacts/checkpoints/epoch_1.pt',
        'checkpoint_sha256':sha(root/'artifacts/checkpoints/epoch_1.pt'),
        'validation_mean_penalized_tokens':first['selection_mean_tokens'],
        'mean_bce':json.loads((root/PROVENANCE).read_text())['epoch_1_progress']['mean_bce'],
        'reload_probe':{'input_sha256':hashlib.sha256(probe.encode()).hexdigest(),
                        'predicted_reward':model.score([probe])[0]}}
    epoch_reports, best = [first_row], deepcopy(first_row)
    write(root/'reports/training_history.json',epoch_reports)
    save_full_state(root,model,optimizer,scaler,0,[],[])
    started = time.monotonic()
    for epoch in [2]:
        order = list(range(len(rows)))
        random.Random(config['training']['seed'] + epoch).shuffle(order)
        accumulation = config['training']['gradient_accumulation']
        losses = []
        for start in range(0, len(order), accumulation):
            group = order[start:start + accumulation]
            optimizer.zero_grad(set_to_none=True)
            for index in group:
                row = rows[index]
                positive = [c for c in row['candidates'] if c['reward'] == config['reward']['match']]
                negative = [c for c in row['candidates'] if c['reward'] == config['reward']['other']]
                if len(positive) != 1:
                    raise ValueError('Exactly one matching teacher operation required')
                model.model.train()
                for candidates, mass in [(positive, .5 if negative else 1.), (negative, .5)]:
                    for candidate in candidates:
                        ids = model.ids(render_input(row['information'], candidate['operation']))
                        logit = model.logit(ids)
                        target = torch.tensor(candidate['reward'], dtype=torch.float32, device='cuda')
                        loss = torch.nn.functional.binary_cross_entropy_with_logits(logit, target)
                        if not math.isfinite(float(loss.detach())):
                            raise ValueError('Nonfinite training loss')
                        scaler.scale(loss * mass / len(candidates) / len(group)).backward()
                        losses.append(float(loss.detach()))
            scaler.unscale_(optimizer)
            norm = torch.nn.utils.clip_grad_norm_(parameters, 1.)
            if not math.isfinite(float(norm)):
                raise ValueError('Nonfinite gradient')
            scaler.step(optimizer)
            scaler.update()
            done = min(start+accumulation,len(order))
            if done % 64 == 0 or done == len(order):
                save_full_state(root,model,optimizer,scaler,done,order,losses)
                verify_resume(root)
            write(root / 'reports/training_progress.json', {'epoch': epoch,
                'decisions_done': min(start + accumulation, len(order)), 'decisions_total': len(order),
                'mean_bce': statistics.mean(losses), 'seconds': time.monotonic() - started})
        checkpoint = root / 'artifacts/checkpoints' / f'epoch_{epoch}.pt'
        model.save(checkpoint)
        evaluation = evaluate_split(root, model, 'validation', epoch, authorize_api)
        metric = evaluation['learned_operations']['metrics']['selection_mean_tokens']
        row = {'epoch': epoch, 'checkpoint': str(checkpoint.relative_to(root)),
               'checkpoint_sha256': sha(checkpoint), 'validation_mean_penalized_tokens': metric,
               'mean_bce': statistics.mean(losses)}
        probe = render_input(rows[0]['information'], rows[0]['candidates'][0]['operation'])
        import hashlib
        row['reload_probe'] = {'input_sha256': hashlib.sha256(probe.encode()).hexdigest(),
                               'predicted_reward': model.score([probe])[0]}
        epoch_reports.append(row)
        write(root / 'reports/training_history.json', epoch_reports)
        if best is None or (metric, epoch) < (best['validation_mean_penalized_tokens'], best['epoch']):
            best = deepcopy(row)
    best.update(resumed_after_epoch_1=True,optimizer_reinitialized_before_epoch_2=True,selection='minimum_validation_mean_penalized_actual_tokens',
                test_outcomes_used=False, frozen_unix=time.time(),
                data_hashes=json.loads((root / 'reports/prepared_data.json').read_text())['data_sha256'])
    write(root / 'reports/frozen_selection.json', best)
    write(root / 'reports/training_complete.json', {'status': 'trained_validation_selected',
        'epochs': len(epoch_reports), 'training_seconds': time.monotonic() - started,
        'optimizer_split': 'train_only', 'selection_split': 'validation_only',
        'resumed_after_epoch_1':True,'optimizer_reinitialized_before_epoch_2':True,
        'scaler_and_dropout_rng_reinitialized_before_epoch_2':True,
        'training_seconds_scope':'Epoch-two training and validation only; epoch one preserved separately'})
    mark(root, 'trained_validation_selected')
    return best


def evaluate_split(root, model, split, epoch, authorize_api):
    if not authorize_api:
        raise ValueError('Actual solver validation/test requires --authorize-api; no simulated checkpoint selection')
    verify_resume(root)
    config = json.loads((root / 'metadata/config.json').read_text())
    splits = json.loads((root / 'metadata/splits.json').read_text())
    penalty = json.loads((root / 'metadata/failure_penalty.json').read_text())['failure_tokens']
    arms = ['learned_operations'] if split == 'validation' else config['execution']['test_arms']
    outputs = {}
    for arm in arms:
        outcomes = []
        for number in splits[split]:
            folder = root / 'evaluations' / split / f'epoch_{epoch}' / arm / f'question_{number}'
            if folder.exists():
                saved = json.loads((folder / 'summary.json').read_text())
                if saved.get('status') != 'complete':
                    raise ValueError('Previous attempt incomplete; preserve it, do not automatically retry')
                outcomes.append(saved)
                continue
            log = root / 'logs' / f'resumed_{split}_epoch_{epoch}_{arm}_{number}.log'
            log.parent.mkdir(exist_ok=True)
            command = [str(PROJECT / '.conda/readable/bin/python'), '-B',
                       str(PROJECT / 'scripts/state_training_resume.py'), '_rollout',
                       '--root', str(root), '--split', split, '--epoch', str(epoch),
                       '--number', str(number), '--arm', arm, '--rpc', '--authorize-api']
            with log.open('x') as stderr:
                process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                           stderr=stderr, text=True, bufsize=1, cwd=PROJECT)
                result = None
                try:
                    for line in process.stdout:
                        message = json.loads(line)
                        if message['event'] == 'score':
                            before = model.inference_tokens
                            values = model.score(message['texts'])
                            reply = {'scores': values, 'input_tokens': model.inference_tokens - before}
                            process.stdin.write(json.dumps(reply) + '\n')
                            process.stdin.flush()
                        elif message['event'] == 'result':
                            result = message['result']
                        else:
                            raise ValueError('Unknown rollout/scorer RPC event')
                    process.wait()
                    if process.returncode or result is None:
                        raise RuntimeError(f'Rollout worker failed; see {log}')
                except BaseException:
                    process.terminate()
                    process.wait(timeout=30)
                    raise
            outcomes.append(result)
            write(root / 'reports' / f'{split}_epoch_{epoch}_{arm}_progress.json',
                  {'done': len(outcomes), 'total': len(splits[split]), 'last': result})
            if result['status'] != 'complete':
                raise RuntimeError('Infrastructure/incomplete rollout stops evaluation; not a zero-token failure')
        outputs[arm] = {'metrics': summarize(outcomes, split, penalty, splits[split]), 'outcomes': outcomes}
    write(root / 'reports' / f'{split}_epoch_{epoch}.json', outputs)
    return outputs




def pipeline(root,authorize_api):
    verify_resume(root)
    from . import training
    training.evaluate_split=evaluate_split
    selected=train(root,authorize_api)
    import gc
    import torch
    gc.collect();torch.cuda.empty_cache()
    state.reuse_baseline(root,selected['epoch'])
    result=training.test(root,authorize_api)
    state.comparison_report(root)
    from cs769.runtime.execution.budget import PersistentBudget
    config=verify_resume(root)
    budget=PersistentBudget(root/'metadata/live_budget.json',config['execution']['budget_usd'],config['execution']['rates'])
    with budget.locked() as ledger:
        ledger['not_after_unix']=time.time()
        ledger['closed_reason']='Authorized v3 resumed epoch-two training, validation and test completed.'
        write(root/'reports/financial_complete.json',{'ledger_closed':True,
            'requests':len(ledger['requests']),
            'actual_usd':sum(x.get('actual_usd',0) for x in ledger['requests'].values()),
            'uncertain':sum(x['status']!='settled' for x in ledger['requests'].values())})
    return result


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['run','_rollout'])
    parser.add_argument('--root',type=Path,default=state.DEFAULT_ROOT)
    parser.add_argument('--split');parser.add_argument('--epoch',type=int)
    parser.add_argument('--number',type=int);parser.add_argument('--arm')
    parser.add_argument('--rpc',action='store_true');parser.add_argument('--authorize-api',action='store_true')
    args=parser.parse_args();root=args.root.resolve()
    verify_resume(root)
    if not args.authorize_api:raise ValueError('API authorization required')
    if args.mode=='_rollout':
        from . import solver_execution
        solver_execution.project_request=state.project_request
        solver_execution.worker(root,args.split,args.epoch,args.number,args.arm,args.rpc)
        verify_resume(root)
        return
    try:result=pipeline(root,args.authorize_api)
    except BaseException as error:
        mark(root,'epoch_2_resume_stopped',error=type(error).__name__+': '+str(error))
        raise
    print(json.dumps(result),flush=True)
