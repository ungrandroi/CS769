"""Complete epoch-one validation with identical weights and scoped runtime checks.

The original freeze included independent evidence experiments. Preserve that
manifest and require every state dependency/input to match; never rerun a paid
question or waive changes in any actual imported source.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

from cs769.datasets.graph_risk import sha, write
from cs769.tasks.offline_simulation.common import PROJECT
from . import state_checkpoint_training as state
from . import validate_config, mark
from .metrics import summarize

SCRIPT = PROJECT/'scripts/state_validation_recovery.py'
PROVENANCE = 'metadata/epoch_1_validation_recovery.json'


def verify_state(root):
    sources = json.loads((root/'metadata/runtime_sources.json').read_text())
    allowed = [p for p in sources if p.startswith('tasks/risk_model_training/evidence_')]
    loaded = {str(Path(p).resolve()) for module in list(sys.modules.values())
              if (p := getattr(module,'__file__',None))}
    if any(str((PROJECT/p).resolve()) in loaded for p in allowed):
        raise ValueError('An excluded evidence experiment entered the state runtime')
    changed = [p for p,h in sources.items() if sha(PROJECT/p) != h]
    if any(p not in allowed for p in changed):
        raise ValueError('A state/shared frozen dependency changed: '+repr(changed))
    for name,h in json.loads((root/'metadata/frozen_inputs.json').read_text()).items():
        if sha(root/name) != h: raise ValueError('Frozen input changed: '+name)
    proof = json.loads((root/PROVENANCE).read_text())
    if sha(root/'artifacts/checkpoints/epoch_1.pt') != proof['checkpoint_sha256']:
        raise ValueError('Epoch-one checkpoint changed')
    for name,h in proof['recovery_sources'].items():
        if sha(PROJECT/name) != h: raise ValueError('Recovery source changed')
    return validate_config(json.loads((root/'metadata/config.json').read_text())), changed


def evaluate(root,model):
    config,changed = verify_state(root)
    numbers = json.loads((root/'metadata/splits.json').read_text())['validation']
    outcomes=[]
    for number in numbers:
        folder=root/f'evaluations/validation/epoch_1/learned_operations/question_{number}'
        if folder.exists():
            saved=json.loads((folder/'summary.json').read_text())
            if saved['status']!='complete': raise ValueError('Incomplete attempted trajectory; no automatic retry')
            outcomes.append(saved)
            continue
        log=root/f'logs/epoch_1_validation_recovery_{number}.log'
        command=[str(PROJECT/'.conda/readable/bin/python'),'-u','-B',str(SCRIPT),
                 '_rollout','--root',str(root),'--number',str(number),'--authorize-api']
        with log.open('x') as error_stream:
            worker=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                stderr=error_stream,text=True,bufsize=1,cwd=PROJECT)
            result=None
            try:
                for line in worker.stdout:
                    message=json.loads(line)
                    if message['event']=='score':
                        before=model.inference_tokens
                        scores=model.score(message['texts'])
                        worker.stdin.write(json.dumps({'scores':scores,'input_tokens':model.inference_tokens-before})+'\n')
                        worker.stdin.flush()
                    elif message['event']=='result':result=message['result']
                    else:raise ValueError('Unknown RPC event')
                worker.wait()
                if worker.returncode or result is None:raise RuntimeError('Worker failed: '+str(log))
            except BaseException:
                if worker.poll() is None:worker.terminate();worker.wait(timeout=30)
                raise
        outcomes.append(result)
        write(root/'reports/validation_epoch_1_recovery_progress.json',{'done':len(outcomes),
            'total':len(numbers),'last':result,'checkpoint_updated':False})
        if result['status']!='complete':raise RuntimeError('Incomplete evaluation; preserve attempt')
    failure=json.loads((root/'metadata/failure_penalty.json').read_text())['failure_tokens']
    outputs={'learned_operations':{'metrics':summarize(outcomes,'validation',failure,numbers),'outcomes':outcomes}}
    verify_state(root)
    write(root/'reports/validation_epoch_1.json',outputs)
    write(root/'reports/validation_epoch_1_recovery_complete.json',{'metrics':outputs['learned_operations']['metrics'],
        'checkpoint_sha256':sha(root/'artifacts/checkpoints/epoch_1.pt'),'weights_updated':False,
        'completed_cases_reused':json.loads((root/PROVENANCE).read_text())['completed_cases'],
        'unimported_evidence_sources_changed':changed,'all_state_dependencies_exact':True,
        'epoch_2_started':False})
    mark(root,'epoch_1_validation_complete',error=None)
    return outputs['learned_operations']['metrics']


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['validate','_rollout'])
    parser.add_argument('--root',type=Path,default=state.DEFAULT_ROOT)
    parser.add_argument('--number',type=int)
    parser.add_argument('--authorize-api',action='store_true')
    args=parser.parse_args();root=args.root.resolve()
    if not args.authorize_api:raise ValueError('API authorization required')
    verify_state(root)
    if args.mode=='_rollout':
        from . import solver_execution
        solver_execution.project_request=state.project_request
        solver_execution.worker(root,'validation',1,args.number,'learned_operations',rpc=True)
        verify_state(root)
        return
    from cs769.models.risk_model.operation_reward import OperationRewardModel
    config,_=verify_state(root)
    mark(root,'validating_epoch_1_recovery',error=None)
    try:
        model=OperationRewardModel(config['training'],root/'artifacts/checkpoints/epoch_1.pt')
        result=evaluate(root,model)
    except BaseException as error:
        mark(root,'epoch_1_validation_recovery_stopped',error=type(error).__name__+': '+str(error))
        raise
    print(json.dumps(result),flush=True)
