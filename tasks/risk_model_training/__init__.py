"""risk model training: the sole formal graph-operation learning pipeline."""
import argparse
import json
import os
from pathlib import Path
import subprocess

from cs769.datasets.graph_risk import sha, write
from cs769.tasks.offline_simulation.common import PROJECT

CONFIG = PROJECT / 'conf/tasks/risk_model_training/config.json'
DEFAULT_ROOT = PROJECT / 'experiment/graph_risk/risk_model_training/state/executions/travel_fifty'


def mark(root, status, **extra):
    path = root / 'metadata/manifest.json'
    manifest = json.loads(path.read_text())
    manifest.update(status=status, **extra)
    write(path, manifest)


def validate_config(config):
    from cs769.datasets.graph_risk.operation_training import split_families
    if config['task'] != 'risk model training' or config['formal_task'] is not True:
        raise ValueError('This is the sole formal risk model training task')
    if config['graph_mode'] not in ('state', 'event', 'evidence'):
        raise ValueError('Unsupported graph mode')
    split_families(config['dataset']['numbers'], config['dataset']['split_sizes'], config['dataset']['seed'])
    reward = config['reward']
    if not 0 <= reward['other'] < reward['match'] <= 1:
        raise ValueError('BCE reward parameters must satisfy 0 <= other < match <= 1')
    if not config['operations']['stop'] or config['operations']['max_edits_per_request'] < 1:
        raise ValueError('Finite edit policy needs STOP and a positive edit bound')
    if config['training']['initialization'] != 'fresh_base_no_historical_risk_adapter':
        raise ValueError('New split must not inherit historical risk adapter leakage')
    if config['execution']['candidate_selection'] != 'exhaustive_argmax_predicted_reward':
        raise ValueError('Every legal operation must be scored')
    if config['execution']['budget_usd'] <= 0:
        raise ValueError('Live evaluation budget must be positive')
    return config


def freeze_code(root):
    paths = [CONFIG, PROJECT / 'scripts/risk_model_training.py',
             PROJECT / 'models/graph_memory/operation_space.py',
             PROJECT / 'models/graph_memory/pilot_edits.py', PROJECT / 'models/graph_memory/builders.py',
             PROJECT / 'models/risk_model/operation_reward.py', PROJECT / 'models/risk_model/__init__.py',
             PROJECT / 'datasets/graph_risk/operation_training.py']
    paths += sorted((PROJECT / 'tasks/risk_model_training').glob('*.py'))
    paths += [PROJECT / 'models/graph_memory/state_oracle.py',
              PROJECT / 'models/graphs/mixed_domains/mixed_graph.py',
              PROJECT / 'models/graphs/mixed_domains/mixed_state_graph.py',
              PROJECT / 'models/graphs/mixed_domains/mixed_observations.py',
              PROJECT / 'tasks/function_calling/oracle_bfcl/prepare_plans.py',
              PROJECT / 'tests/product/test_operation_training.py']
    hashes = {}
    for path in paths:
        relative = path.relative_to(PROJECT)
        dest = root / 'metadata/source_code' / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(path.read_bytes())
        hashes[str(relative)] = sha(path)
    write(root / 'metadata/runtime_sources.json', hashes)
    inputs = ['metadata/config.json', 'metadata/splits.json', 'metadata/failure_penalty.json',
              'metadata/cases.json', 'reports/prepared_data.json']
    write(root / 'metadata/frozen_inputs.json', {name: sha(root / name) for name in inputs})


def freeze_prepared_runtime(root):
    """Finalize training-only code after data preparation; preserve old snapshots.

Never usable after model precheck, training or evaluation. Teacher code and
frozen data must be identical, so no regenerated labels or paid repeats occur.
"""
    manifest = json.loads((root / 'metadata/manifest.json').read_text())
    if manifest['status'] != 'prepared' or any((root / name).exists() for name in
            ['evaluations', 'artifacts/checkpoints', 'reports/model_precheck.json']):
        raise ValueError('Runtime finalization only allowed before model work')
    previous = json.loads((root / 'metadata/runtime_sources.json').read_text())
    teacher_files = ['datasets/graph_risk/operation_training.py', 'models/graph_memory/operation_space.py',
                     'tasks/risk_model_training/oracle.py', 'models/graph_memory/pilot_edits.py',
                     'models/graph_memory/builders.py']
    if any(sha(PROJECT / name) != previous[name] for name in teacher_files):
        raise ValueError('Teacher changed: prepare a new dataset instead')
    archive = root / 'metadata/preparation_source_code'
    if archive.exists():
        raise FileExistsError('Preserve previous runtime finalization')
    changes = {name: {'before': old, 'after': sha(PROJECT / name)} for name, old in previous.items()
               if sha(PROJECT / name) != old}
    (root / 'metadata/source_code').rename(archive)
    (root / 'metadata/runtime_sources.json').rename(root / 'metadata/preparation_runtime_sources.json')
    freeze_code(root)
    result = {'teacher_code_unchanged': True, 'prepared_data_unchanged': True,
              'changed_runtime_files': changes, 'new_model_calls': 0,
              'original_snapshot_preserved': 'metadata/preparation_source_code'}
    write(root / 'metadata/runtime_finalization.json', result)
    return result


def verify(root):
    hashes = json.loads((root / 'metadata/runtime_sources.json').read_text())
    if any(sha(PROJECT / path) != value for path, value in hashes.items()):
        raise ValueError('Frozen pipeline code changed; preserve this run and prepare a new one')
    inputs = json.loads((root / 'metadata/frozen_inputs.json').read_text())
    if any(sha(root / name) != value for name, value in inputs.items()):
        raise ValueError('Frozen dataset configuration, split or penalty changed')
    return validate_config(json.loads((root / 'metadata/config.json').read_text()))


def launch_model(mode, root, gpu, authorize_api):
    config = verify(root)
    env = os.environ.copy()
    env['CUDA_VISIBLE_DEVICES'] = str(gpu)
    env['TOKENIZERS_PARALLELISM'] = 'false'
    command = [config['training']['python'], '-u', '-B', str(PROJECT / 'scripts/risk_model_training.py'),
               '_' + mode, '--root', str(root)]
    if authorize_api:
        command.append('--authorize-api')
    result = subprocess.run(command, cwd=PROJECT, env=env)
    if result.returncode:
        raise RuntimeError(f'{mode} model worker exited {result.returncode}')
    return {'stage': mode, 'completed': True, 'root': str(root)}


def status(root):
    return {name: json.loads((root / path).read_text()) if (root / path).exists() else None
            for name, path in [('manifest', 'metadata/manifest.json'),
                              ('preparation', 'reports/prepare_progress.json'),
                              ('model_precheck', 'reports/model_precheck.json'),
                              ('training_progress', 'reports/training_progress.json'),
                              ('selected_checkpoint', 'reports/frozen_selection.json'),
                              ('test', 'reports/test_complete.json')]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['prepare', 'freeze', 'precheck', 'train', 'test', 'run', 'status',
                                        'validate_resume', '_validate_resume',
                                        '_precheck', '_train', '_test', '_rollout'])
    parser.add_argument('--config', type=Path, default=CONFIG)
    parser.add_argument('--root', type=Path, default=DEFAULT_ROOT)
    parser.add_argument('--gpu', type=int, default=0)
    parser.add_argument('--authorize-api', action='store_true')
    parser.add_argument('--split', choices=['validation', 'test'])
    parser.add_argument('--epoch', type=int)
    parser.add_argument('--number', type=int)
    parser.add_argument('--arm', choices=['unedited_graph', 'learned_operations'])
    parser.add_argument('--rpc', action='store_true')
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if args.mode == 'status':
        result = status(root)
    elif args.mode == 'freeze':
        result = freeze_prepared_runtime(root)
    elif args.mode == 'prepare':
        from cs769.tasks.offline_simulation.common import disable_network
        disable_network()
        from cs769.datasets.graph_risk.operation_training import prepare
        result = prepare(validate_config(json.loads(args.config.read_text())), root)
        freeze_code(root)
    elif args.mode == 'run':
        if not args.authorize_api:
            raise ValueError('Full run includes actual validation/test solver calls: --authorize-api required')
        if not root.exists():
            main(['prepare', '--config', str(args.config), '--root', str(root)])
        launch_model('precheck', root, args.gpu, False)
        launch_model('train', root, args.gpu, True)
        result = launch_model('test', root, args.gpu, True)
    elif args.mode in ('precheck', 'train', 'test', 'validate_resume'):
        result = launch_model(args.mode, root, args.gpu, args.authorize_api)
    elif args.mode == '_rollout':
        if not args.authorize_api:
            raise ValueError('Rollout worker requires API authorization')
        verify(root)
        from .solver_execution import worker
        worker(root, args.split, args.epoch, args.number, args.arm, args.rpc)
        return
    else:
        verify(root)
        from . import training
        if args.mode == '_validate_resume':
            from .recovery import validate_remaining
            result = validate_remaining(root, args.authorize_api)
        elif args.mode == '_precheck':
            from cs769.tasks.offline_simulation.common import disable_network
            disable_network()
            result = training.precheck(root)
        elif args.mode == '_train':
            result = training.train(root, args.authorize_api)
        else:
            result = training.test(root, args.authorize_api)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return result
