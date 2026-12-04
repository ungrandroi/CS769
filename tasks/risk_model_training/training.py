"""Supervised operation imitation with ACTUAL token-based validation selection."""
from copy import deepcopy
import json
import math
from pathlib import Path
import random
import statistics
import subprocess
import time

from cs769.datasets.graph_risk import sha, write
from cs769.datasets.graph_risk.operation_training import load_decisions
from cs769.models.graph_memory.operation_space import render_input
from cs769.models.risk_model.operation_reward import OperationRewardModel
from cs769.tasks.offline_simulation.common import PROJECT
from .metrics import summarize


def evaluate_split(root, model, split, epoch, authorize_api):
    if not authorize_api:
        raise ValueError('Actual solver validation/test requires --authorize-api; no simulated checkpoint selection')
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
            log = root / 'logs' / f'{split}_epoch_{epoch}_{arm}_{number}.log'
            log.parent.mkdir(exist_ok=True)
            command = [str(PROJECT / '.conda/readable/bin/python'), '-B',
                       str(PROJECT / 'scripts/risk_model_training.py'), '_rollout',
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


def model_input_audit(root, model, splits=('train', 'validation')):
    result = {}
    for split in splits:
        rows = load_decisions(root, split)
        lengths = []
        for row in rows:
            for candidate in row['candidates']:
                text = render_input(row['information'], candidate['operation'])
                lengths.append(len(model.ids(text)))
        if not lengths:
            raise ValueError('Empty decision split')
        result[split] = {'decisions': len(rows), 'candidate_inputs': len(lengths),
                         'min_tokens': min(lengths), 'max_tokens': max(lengths),
                         'mean_tokens': statistics.mean(lengths), 'truncated': 0}
    write(root / 'reports/model_input_audit.json', result)
    return result


def precheck(root):
    config = json.loads((root / 'metadata/config.json').read_text())
    model = OperationRewardModel(config['training'])
    audit = model_input_audit(root, model)
    rows = load_decisions(root, 'train')
    # A real forward/backward/optimizer step; restore tensors before returning.
    torch = model.torch
    parameters = [p for p in model.model.parameters() if p.requires_grad]
    saved = {k: p.detach().cpu().clone() for k, p in model.model.named_parameters() if p.requires_grad}
    optimizer = torch.optim.AdamW(parameters, lr=config['training']['learning_rate'])
    sample = max(rows, key=lambda r: len(r['information']['graph_memory']))
    positive = next(c for c in sample['candidates'] if c['reward'] == config['reward']['match'])
    negatives = [c for c in sample['candidates'] if c['reward'] == config['reward']['other']]
    selected = [positive] + negatives[:1]
    optimizer.zero_grad(set_to_none=True)
    model.model.train()
    losses = []
    for candidate in selected:
        ids = model.ids(render_input(sample['information'], candidate['operation']))
        logit = model.logit(ids)
        target = torch.tensor(candidate['reward'], dtype=torch.float32, device='cuda')
        loss = torch.nn.functional.binary_cross_entropy_with_logits(logit, target)
        if not math.isfinite(float(loss.detach())):
            raise ValueError('Nonfinite precheck loss')
        (loss / len(selected)).backward()
        losses.append(float(loss.detach()))
    torch.nn.utils.clip_grad_norm_(parameters, 1.)
    optimizer.step()
    with torch.no_grad():
        for name, p in model.model.named_parameters():
            if name in saved:
                p.copy_(saved[name].to(p.device))
                if not torch.equal(p.detach().cpu(), saved[name]):
                    raise ValueError('Precheck failed to restore model weights')
    predictions = model.score([render_input(sample['information'], c['operation']) for c in selected])
    result = {'passed': True, 'input_audit': audit, 'real_forward_backward_optimizer': True,
              'trainable_parameters': sum(p.numel() for p in parameters), 'losses': losses,
              'predicted_rewards': predictions, 'weights_restored': True, 'new_solver_calls': 0}
    write(root / 'reports/model_precheck.json', result)
    from . import mark
    mark(root, 'prechecked')
    return result


def train(root, authorize_api=False):
    config = json.loads((root / 'metadata/config.json').read_text())
    if not (root / 'reports/model_precheck.json').exists():
        raise ValueError('Run the real model precheck first')
    if (root / 'artifacts/checkpoints').exists():
        raise FileExistsError('Preserve previous training; no automatic resume or overwrite')
    if not authorize_api:
        raise ValueError('Training selects checkpoints by actual validation rollouts; use --authorize-api')
    from . import mark
    mark(root, 'training')
    model = OperationRewardModel(config['training'])
    torch = model.torch
    rows = load_decisions(root, 'train')
    if any(r['split'] != 'train' for r in rows):
        raise ValueError('Nontraining labels in optimizer data')
    parameters = [p for p in model.model.parameters() if p.requires_grad]
    optimizer = torch.optim.AdamW(parameters, lr=config['training']['learning_rate'], weight_decay=.01)
    scaler = torch.amp.GradScaler('cuda', init_scale=128.)
    epoch_reports, best = [], None
    started = time.monotonic()
    for epoch in range(1, config['training']['epochs'] + 1):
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
    best.update(selection='minimum_validation_mean_penalized_actual_tokens',
                test_outcomes_used=False, frozen_unix=time.time(),
                data_hashes=json.loads((root / 'reports/prepared_data.json').read_text())['data_sha256'])
    write(root / 'reports/frozen_selection.json', best)
    write(root / 'reports/training_complete.json', {'status': 'trained_validation_selected',
        'epochs': len(epoch_reports), 'training_seconds': time.monotonic() - started,
        'optimizer_split': 'train_only', 'selection_split': 'validation_only'})
    mark(root, 'trained_validation_selected')
    return best


def test(root, authorize_api=False):
    from . import mark
    frozen_path = root / 'reports/frozen_selection.json'
    frozen = json.loads(frozen_path.read_text())
    checkpoint = root / frozen['checkpoint']
    if sha(checkpoint) != frozen['checkpoint_sha256']:
        raise ValueError('Selected checkpoint changed')
    frozen_hash = sha(frozen_path)
    config = json.loads((root / 'metadata/config.json').read_text())
    mark(root, 'testing')
    model = OperationRewardModel(config['training'], checkpoint)
    # Check loading parity on TRAIN material before any test rollout.
    train_probe = load_decisions(root, 'train')[0]
    probe = render_input(train_probe['information'], train_probe['candidates'][0]['operation'])
    import hashlib
    if hashlib.sha256(probe.encode()).hexdigest() != frozen['reload_probe']['input_sha256']:
        raise ValueError('Checkpoint probe input changed')
    difference = abs(model.score([probe])[0] - frozen['reload_probe']['predicted_reward'])
    if difference > 1e-6:
        raise ValueError('Reloaded checkpoint predictions differ')
    write(root / 'reports/test_reload_parity.json', {'max_difference': difference, 'probe_split': 'train'})
    results = evaluate_split(root, model, 'test', frozen['epoch'], authorize_api)
    if sha(frozen_path) != frozen_hash:
        raise ValueError('Frozen selection changed during test')
    write(root / 'reports/test_complete.json', {'selection_sha256': frozen_hash, 'results': results,
                                               'test_failed_tokens_penalized': False})
    numbers = json.loads((root / 'metadata/splits.json').read_text())['test']
    cases = [c for c in json.loads((root / 'metadata/cases.json').read_text()) if c['number'] in numbers]
    comparison = [{'arm': 'identity_historical', 'pass_rate': statistics.mean(c['identity_passed'] for c in cases),
                   'actual_total_tokens': sum(c['identity_tokens'] for c in cases),
                   'actual_mean_tokens': statistics.mean(c['identity_tokens'] for c in cases)}]
    comparison += [dict(arm=arm, **result['metrics']) for arm, result in results.items()]
    write(root / 'reports/final_comparison.json', {'test_numbers': numbers, 'rows': comparison,
        'test_penalty_applied': False, 'identity_protocol_note': 'Historical identity permits parallel tools; new graph arms share the configured single-tool protocol.'})
    lines = ['# risk model training：测试结果', '',
             '测试前冻结验证选择。失败按真实token计数，无失败惩罚替换。历史identity协议与本轮graph协议差异单列。', '',
             '| 方法 | 通过率 | 实际累计token | 实际平均token |', '|---|---:|---:|---:|']
    for row in comparison:
        lines.append(f"| {row['arm']} | {row['pass_rate']:.2%} | {row['actual_total_tokens']:,} | {row['actual_mean_tokens']:,.1f} |")
    (root / 'reports/final_report.md').write_text('\n'.join(lines) + '\n')
    mark(root, 'complete')
    return results
