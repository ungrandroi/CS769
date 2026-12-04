"""Actual solver rollouts; learned policy has no oracle or reference-plan access."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import time

from cs769.datasets.graph_risk import sha, write
from cs769.models.pilot_edits import as_chat, build_version
from cs769.models.graph_memory.operation_space import STOP, check_graph, choose_all
from cs769.tasks.offline_simulation.common import PROJECT, encoder, usage


class PolicyFailure(RuntimeError):
    """A completed failed attempt, distinct from transport/infrastructure loss."""


def append(path, row):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a') as stream:
        stream.write(json.dumps(row, ensure_ascii=False, separators=(',', ':')) + '\n')


def project_request(request, config, score, count):
    """Same visible graph/control protocol for learned and unedited graph arms."""
    from cs769.tasks.risk_graph_comparison.graph import response_items
    native = as_chat(request['input'])
    boundary = max(i for i, m in enumerate(native) if m.get('role') == 'user')
    if boundary == 0:
        return deepcopy(request), {'edits': [], 'graph': None, 'current_turn_exact': True}
    prefix, current = native[:boundary], native[boundary:]
    version = build_version(prefix, config['graph_mode'], count, user_layout='single_copy_v1')
    original_hash = version['graph_sha256']
    check_graph(version, count)
    edits = []
    if score is not None:
        for step in range(config['operations']['max_edits_per_request'] + 1):
            action, after, audit = choose_all(version, current, count, config['operations'], score)
            edits.append(audit)
            if action['operation'] == STOP:
                break
            if step == config['operations']['max_edits_per_request']:
                raise PolicyFailure('Learned policy exceeded edit bound; do not silently override argmax')
            version = after
        else:
            raise ValueError('No STOP from learned policy')
    check_graph(version, count)
    delivered = [{'role': 'user', 'content': version['memory_text']}] + deepcopy(current)
    assert delivered[1:] == current
    outgoing = deepcopy(request)
    outgoing['input'] = response_items(delivered)
    return outgoing, {'edits': edits, 'original_graph_sha256': original_hash,
                      'graph': version, 'current_turn_exact': True, 'graph_mode': config['graph_mode']}


def worker(root, split, epoch, number, arm, rpc=False):
    """A fresh process per question, keeping BFCL simulator state isolated."""
    from cs769.runtime.config import ExperimentConfig
    from cs769.runtime.execution.budget import PersistentBudget
    from cs769.runtime.files import counter
    from cs769.models.http_transport import HTTPTransport
    from cs769.models.provider import ProviderTransport
    from cs769.tasks.function_calling import BFCLRunner, official_score
    config = json.loads((root / 'metadata/config.json').read_text())
    splits = json.loads((root / 'metadata/splits.json').read_text())
    if number not in splits[split] or split not in ('validation', 'test'):
        raise ValueError('Evaluation question outside requested split')
    if split == 'test':
        frozen = json.loads((root / 'reports/frozen_selection.json').read_text())
        checkpoint = root / frozen['checkpoint']
        if epoch != frozen['epoch'] or sha(checkpoint) != frozen['checkpoint_sha256']:
            raise ValueError('Test requires frozen validation-selected checkpoint')
    folder = root / 'evaluations' / split / f'epoch_{epoch}' / arm / f'question_{number}'
    if folder.exists():
        raise FileExistsError('No automatic repeat of an attempted solver trajectory')
    folder.mkdir(parents=True)
    write(folder / 'summary.json', {'number': number, 'status': 'running', 'passed': None})
    # Deliberately read only identity location from case metadata. Plans/rewards
    # never enter project_request, scorer, solver input, or candidate selection.
    case = next(c for c in json.loads((root / 'metadata/cases.json').read_text()) if c['number'] == number)
    identity_folder = Path(case['identity_folder'])
    cfg = ExperimentConfig.from_dict(json.loads((identity_folder / 'effective_config.json').read_text()))
    cfg.model['name'] = config['execution']['solver']
    cfg.model['sampling'] = deepcopy(config['execution']['sampling'])
    cfg.execution['max_requests'] = config['execution']['max_requests']
    cfg.validate()
    budget = PersistentBudget(root / 'metadata/live_budget.json', config['execution']['budget_usd'], config['execution']['rates'])
    http = HTTPTransport(config['execution']['provider'], Path(config['execution']['credential_file']),
                         budget, authorized=True, timeout=180,
                         record=lambda row: append(folder / 'http.jsonl', row))
    provider = ProviderTransport(cfg, http)
    enc = encoder()
    count = lambda text: len(enc.encode(text, disallowed_special=()))
    wire_stdout = sys.stdout
    scoring_tokens, scoring_calls, scoring_seconds = 0, 0, 0.
    def score(texts):
        nonlocal scoring_tokens, scoring_calls, scoring_seconds
        if not rpc:
            raise ValueError('Learned rollout needs live reward-model scoring')
        t = time.monotonic()
        wire_stdout.write(json.dumps({'event': 'score', 'texts': texts}, ensure_ascii=False) + '\n')
        wire_stdout.flush()
        line = sys.stdin.readline()
        if not line:
            raise RuntimeError('Reward scoring connection closed')
        response = json.loads(line)
        if 'error' in response:
            raise RuntimeError(response['error'])
        scoring_calls += len(texts)
        scoring_tokens += response['input_tokens']
        scoring_seconds += time.monotonic() - t
        return response['scores']
    scorer = score if arm == 'learned_operations' else None
    records = []
    from .recovery import PaidPrefixReplay
    replay_spec = config['execution'].get('recovery_prefixes', {}).get(
        f'{split}/epoch_{epoch}/{arm}/question_{number}')
    replay = PaidPrefixReplay(replay_spec) if replay_spec else None
    class Transport:
        previous = None
        repeats = 0
        halt = None
        policy_halt = False
        def send(self, request):
            if self.halt is not None:
                if self.policy_halt:
                    raise PolicyFailure(self.halt)
                raise RuntimeError(self.halt)
            try:
                return self._send(request)
            except BaseException as error:
                self.halt = type(error).__name__ + ': ' + str(error)
                self.policy_halt = isinstance(error, PolicyFailure)
                raise
        def _send(self, request):
            if provider.index >= config['execution']['max_requests']:
                raise PolicyFailure('Solver request cap')
            if replay is not None and provider.index < len(replay.records):
                outgoing, audit, saved = replay.project(provider.index, request, config, count)
                response, raw = deepcopy(saved['response']), deepcopy(saved['raw_response'])
                provider.index += 1
                provider.last_raw = deepcopy(raw)
                self.last_raw, self.last_source = deepcopy(raw), 'replayed_paid_prefix'
                source = 'replayed_paid_prefix'
            else:
                outgoing, audit = project_request(request, config, scorer, count)
                response = provider.send(outgoing)
                self.last_raw, self.last_source = provider.last_raw, 'live'
                raw = deepcopy(provider.last_raw)
                source = 'live'
            append(folder / 'graph_operations.jsonl', audit)
            append(folder / 'delivered_requests.jsonl', outgoing)
            records.append({'request': outgoing, 'raw_response': raw, 'response': response, 'turn': 0,
                            'source': source})
            append(folder / 'paid_records.jsonl', records[-1])
            if not raw.get('model', '').startswith(config['execution']['solver']):
                raise RuntimeError('Unexpected solver model identity')
            calls = [item for item in response['output'] if item.get('type') == 'function_call']
            if len(calls) > 1:
                raise PolicyFailure('Expected single-tool solver protocol')
            if calls:
                key = (calls[0]['name'], calls[0]['arguments'])
                self.repeats = self.repeats + 1 if key == self.previous else 0
                self.previous = key
                if self.repeats >= 2:
                    raise PolicyFailure('Repeated identical tool loop; no automatic retry')
            return response
    summary = {'number': number, 'arm': arm, 'split': split, 'epoch': epoch, 'status': 'running', 'passed': None}
    try:
        from contextlib import redirect_stdout
        with redirect_stdout(sys.stderr):
            got = BFCLRunner(cfg, counter('o200k_base')).run(f'multi_turn_long_context_{number}',
                    'multi_turn_long_context', Transport(), emit=lambda event: append(folder / 'driver_events.jsonl', event))
            score_result = official_score(f'multi_turn_long_context_{number}', 'multi_turn_long_context', got['result'], model=cfg.model['name'])
        write(folder / 'score.json', score_result)
        write(folder / 'full.json', {'result': got['result'], 'metadata': got['metadata']})
        summary.update(status='complete', passed=score_result['passed'],
                       total_tokens=sum(row['total_tokens'] for row in usage(records)),
                       requests=len(records), tool_calls=got['tool_calls'])
    except PolicyFailure as error:
        summary.update(status='complete', passed=False, termination='policy_failure',
                       error=str(error), total_tokens=sum(row['total_tokens'] for row in usage(records)),
                       official_score_available=False, requests=len(records))
    except BaseException as error:
        # BFCL may wrap the callback exception after catching it internally.
        policy_stop = 'PolicyFailure:' in str(error) or str(error) == 'Configured model request limit reached'
        if policy_stop:
            summary.update(status='complete', passed=False, termination='policy_failure', error=str(error),
                           total_tokens=sum(row['total_tokens'] for row in usage(records)),
                           official_score_available=False, requests=len(records))
        else:
            summary.update(status='stopped', passed=None, error=type(error).__name__ + ': ' + str(error),
                           total_tokens=None, known_partial_tokens=sum(row['total_tokens'] for row in usage(records)))
    summary.update(reward_model_input_tokens=scoring_tokens, reward_model_candidate_scores=scoring_calls,
                   reward_model_seconds=scoring_seconds)
    if replay is not None:
        summary.update(replayed_paid_requests=sum(r['source'] == 'replayed_paid_prefix' for r in records),
                       new_paid_requests=sum(r['source'] == 'live' for r in records),
                       reward_model_accounting_note='Live suffix only; cached prefix decisions reused with exact checks.')
    write(folder / 'summary.json', summary)
    wire_stdout.write(json.dumps({'event': 'result', 'result': summary}) + '\n')
    wire_stdout.flush()
    return summary
