"""Explicit recovery of interrupted validation, preserving paid prefixes and weights."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import time

from cs769.datasets.graph_risk import sha, write
from cs769.models.graph_memory.operation_space import canonical


class PaidPrefixReplay:
    """No API calls: rebuild cached decisions and require exact outgoing requests."""

    def __init__(self, spec):
        folder = Path(spec['folder'])
        for name, expected in spec['sha256'].items():
            if sha(folder / name) != expected:
                raise ValueError('Paid prefix changed after recovery freeze')
        self.records = [json.loads(s) for s in (folder / 'paid_records.jsonl').read_text().splitlines()]
        self.audits = [json.loads(s) for s in (folder / 'graph_operations.jsonl').read_text().splitlines()]
        if len(self.records) != len(self.audits) or not self.records:
            raise ValueError('Recovery requires a complete recorded request/audit prefix')

    def project(self, index, request, config, count):
        from .solver_execution import project_request
        expected = self.audits[index]
        steps = iter(expected['edits'])

        def cached_scores(texts):
            step = next(steps)
            operations = [json.loads(text)['operation'] for text in texts]
            stored = [json.loads(canonical(s['operation'])) for s in step['scores']]
            if operations != stored or not step['all_candidates_scored']:
                raise ValueError('Recovery candidate space differs from paid prefix')
            return [s['predicted_reward'] for s in step['scores']]

        outgoing, audit = project_request(request, config, cached_scores, count)
        if next(steps, None) is not None or audit != expected or outgoing != self.records[index]['request']:
            raise ValueError('Recovery graph, current information or outgoing request differs from paid prefix')
        return outgoing, audit, deepcopy(self.records[index])


def validate_remaining(root, authorize_api):
    """Use trained epoch 2; reuse complete cases and continue the exact paid prefix."""
    from cs769.models.risk_model.operation_reward import OperationRewardModel
    from cs769.datasets.graph_risk.operation_training import load_decisions
    from cs769.models.graph_memory.operation_space import render_input
    from . import mark
    from .training import evaluate_split
    config = json.loads((root / 'metadata/config.json').read_text())
    provenance = json.loads((root / 'metadata/recovery_provenance.json').read_text())
    for name, expected in provenance['checkpoint_sha256'].items():
        if sha(root / name) != expected:
            raise ValueError('Trained checkpoint changed')
    if (root / 'reports/validation_recovery_complete.json').exists():
        raise FileExistsError('Validation recovery already complete')
    mark(root, 'validating_recovery')
    model = OperationRewardModel(config['training'], root / 'artifacts/checkpoints/epoch_2.pt')
    # Exercise the actual longer-than-original input before making any API request.
    rows = load_decisions(root, 'train')
    probe = render_input(rows[0]['information'], rows[0]['candidates'][0]['operation'])
    probe_text = json.loads(probe)
    base_memory = probe_text['information']['graph_memory']
    while len(model.ids(json.dumps(probe_text, ensure_ascii=False))) < 17000:
        probe_text['information']['graph_memory'] += base_memory
    long_probe = json.dumps(probe_text, ensure_ascii=False)
    started = time.monotonic()
    prediction = model.score([long_probe])[0]
    write(root / 'reports/long_input_precheck.json', {'input_tokens': len(model.ids(long_probe)),
        'predicted_reward': prediction, 'seconds': time.monotonic() - started,
        'input_truncated': False, 'weights_updated': False, 'solver_api_calls': 0})
    epoch2 = evaluate_split(root, model, 'validation', 2, authorize_api)
    epoch1 = json.loads((root / 'reports/validation_epoch_1.json').read_text())
    history = json.loads((root / 'reports/training_history.json').read_text())
    entry = {'epoch': 2, 'checkpoint': 'artifacts/checkpoints/epoch_2.pt',
        'checkpoint_sha256': sha(root / 'artifacts/checkpoints/epoch_2.pt'),
        'validation_mean_penalized_tokens': epoch2['learned_operations']['metrics']['selection_mean_tokens'],
        'mean_bce': provenance['epoch_2_mean_bce'],
        'reload_probe': {'input_sha256': hashlib.sha256(probe.encode()).hexdigest(),
                         'predicted_reward': model.score([probe])[0]}}
    history.append(entry)
    write(root / 'reports/training_history.json', history)
    best = deepcopy(min(history, key=lambda r: (r['validation_mean_penalized_tokens'], r['epoch'])))
    best.update(selection='minimum_validation_mean_penalized_actual_tokens', test_outcomes_used=False,
        frozen_unix=time.time(), data_hashes=json.loads((root / 'reports/prepared_data.json').read_text())['data_sha256'])
    write(root / 'reports/frozen_selection.json', best)
    identity_cases = [c for c in json.loads((root / 'metadata/cases.json').read_text())
                      if c['number'] in json.loads((root / 'metadata/splits.json').read_text())['validation']]
    report = {'status': 'validation_complete_test_not_started', 'selected_epoch': best['epoch'],
        'epochs': {'1': epoch1['learned_operations']['metrics'], '2': epoch2['learned_operations']['metrics']},
        'historical_identity_reference': {'passed': sum(c['identity_passed'] for c in identity_cases),
            'questions': len(identity_cases), 'actual_total_tokens': sum(c['identity_tokens'] for c in identity_cases)},
        'note': 'Historical identity has a different tool protocol. No new unedited graph validation arm or test was run.',
        'training_repeated': False, 'input_limit_only_changed': True}
    write(root / 'reports/validation_recovery_complete.json', report)
    mark(root, 'validation_complete_test_not_started')
    return report
