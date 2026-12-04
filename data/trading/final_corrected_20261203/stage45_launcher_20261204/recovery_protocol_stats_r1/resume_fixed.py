"""Statistics-only legacy-event compatibility; original frozen engine stays intact."""
import argparse
import contextlib
import inspect
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUPPORT = HERE.parent
PROJECT = SUPPORT.parents[1]
sys.path.insert(0, str(PROJECT / 'outputs/bfcl_corrected_final_20261203'))
import stage45 as s

VERSION = 'bfcl-stage45-legacy-event-stats-r1-20261204'
OLD = "e['protocol_rejected']"
NEW = '_legacy_protocol_rejected(e)'


def protocol_rejected(event):
    """This flag means batch-policy rejection, not tool/API failure."""
    if 'protocol_rejected' in event:
        value = event['protocol_rejected']
        if not isinstance(value, bool):
            raise s.net.Pause('Invalid protocol_rejected type; no inferred replacement')
        return value
    calls = event.get('calls')
    if not isinstance(calls, list) or len(calls) > 1:
        raise s.net.Pause('Legacy rejection metadata missing for ambiguous/multi-call event')
    # load_legacy imports at most one call; policy.apply_calls rejects only >1.
    # A one-call tool failure is still NOT a protocol batch rejection.
    return False


def patched_source():
    source = inspect.getsource(s.capture.run_case)
    if source.count(OLD) != 1:
        raise s.net.Pause('Unexpected collector source: require exactly one statistics expression')
    return source, source.replace(OLD, NEW)


@contextlib.contextmanager
def statistics_overlay():
    original = s.capture.run_case
    _, source = patched_source()
    # Resolve HERE/official_score only after entering runtime_scope; no stale
    # capture-root path or unwrapped evaluator is captured in this namespace.
    namespace = dict(s.capture.__dict__, _legacy_protocol_rejected=protocol_rejected)
    exec(compile(source, str(HERE / 'collector_statistics_overlay.py'), 'exec'), namespace)
    s.capture.run_case = namespace['run_case']
    try:
        yield
    finally:
        s.capture.run_case = original


def verify_freeze():
    s.integrity()
    freeze = s.read(HERE / 'freeze.json')
    for relative, value in freeze['files'].items():
        if s.sha(HERE / relative) != value:
            raise s.net.Pause('Recovery source hash changed: ' + relative)
    for relative, value in freeze['unchanged_parent_sources'].items():
        if s.sha(PROJECT / relative) != value:
            raise s.net.Pause('Frozen parent changed: ' + relative)
    patched_source()


def completed_summary(item):
    """Recover only a fully terminal, already-scored run. Never reevaluate."""
    folder = s.ROOT / 'results/runs' / item['run_id']
    if (folder / 'summary.json').exists():
        return None
    score_path = folder / 'official_score.json'
    if not score_path.exists():
        return None
    score = s.read(score_path)
    if not isinstance(score.get('valid'), bool):
        raise s.net.Pause('Existing score is not a valid official boolean')
    progress = s.read(folder / 'progress.json')
    trajectory = s.read(folder / 'trajectory.json')
    for name in ('turn', 'decoded', 'events', 'messages', 'environment'):
        if progress[name] != trajectory[name]:
            raise s.net.Pause('Terminal score/checkpoint disagreement: ' + name)
    if progress['turn'] != len(s.task(item['task_id'])['question']):
        raise s.net.Pause('Scored state is not a completed user-turn terminal; needs separate review')
    memory = s.read(folder / 'initial_memory.json')
    continuation = progress['events'][memory['prefix_events']:]
    cp = s.checkpoint(item['scene'])
    if not continuation or continuation[0]['state_before'] != cp['environment']:
        raise s.net.Pause('Continuation does not begin at the frozen checkpoint')
    summary = {
        'run_id': item['run_id'], 'task_id': item['task_id'], 'model': item['model'],
        'repeat': item['repeat'], 'origin': 'corrected_rerun', 'stop_reason': 'complete',
        'official_success': score['valid'], 'score_error': None,
        'requests': len(progress['events']),
        'actual_tool_calls': sum(e['actual_call_count'] for e in progress['events']),
        'protocol_rejection_rounds': sum(protocol_rejected(e) for e in progress['events']),
        'elapsed_seconds': progress['elapsed_seconds'],
        'model_id': s.model()['id'], 'provider': s.model()['provider_tag'],
        'config_sha256': s.sha(s.ROOT / 'config.json'),
    }
    proof = {
        'version': VERSION, 'run_id': item['run_id'], 'reused_saved_official_score': True,
        'api_requests_sent': 0, 'tools_executed': 0, 'evaluator_invocations': 0,
        'terminal_user_turns': progress['turn'], 'prefix_events': memory['prefix_events'],
        'legacy_missing_flags': [i + 1 for i, e in enumerate(progress['events']) if 'protocol_rejected' not in e],
        'missing_flag_semantics': 'non-multicall legacy event: no batch-policy rejection; tool success is independent',
        'source_hashes': {p.name: s.sha(p) for p in (score_path, folder/'progress.json', folder/'trajectory.json', folder/'initial_memory.json')},
    }
    return folder, summary, proof


def repair_saved_scores():
    repaired = []
    for item in s.read(s.ROOT / 'plan40.json'):
        result = completed_summary(item)
        if result is None:
            continue
        folder, summary, proof = result
        # Existing score, trajectory, checkpoint, ledger and response stay byte-identical.
        s.net.dump(folder / 'summary_recovery.json', proof)
        s.net.dump(folder / 'summary.json', summary)
        repaired.append(item['run_id'])
    return repaired


def status(repaired):
    plan = s.read(s.ROOT / 'plan40.json')
    terminal = [r['run_id'] for r in plan if (s.ROOT/'results/runs'/r['run_id']/'summary.json').exists()]
    return {'version': VERSION, 'planned': len(plan), 'terminal_summaries': len(terminal),
            'remaining': len(plan)-len(terminal), 'summaries_recovered_offline': repaired,
            'openai_api_key_set': bool(os.environ.get('OPENAI_API_KEY')),
            'execution_protocol_changed': False, 'model_or_scoring_changed': False}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=('inspect', 'repair', 'resume'))
    parser.add_argument('--paid', action='store_true')
    args = parser.parse_args()
    verify_freeze()
    if args.command == 'inspect':
        with s.capture.batch_lock():
            pending = [r['run_id'] for r in s.read(s.ROOT/'plan40.json') if completed_summary(r) is not None]
        print(json.dumps(status([]) | {'saved_scores_ready_for_offline_recovery': pending}))
        return
    if args.command == 'resume' and not args.paid:
        raise s.net.Pause('Explicit --paid required')
    # Same cooperative lock as the original capture, before HERE is redirected.
    with s.capture.batch_lock():
        with s.runtime_scope():
            repaired = repair_saved_scores()
            s.report()
            print(json.dumps(status(repaired)), flush=True)
            if args.command == 'resume':
                if not os.environ.get('OPENAI_API_KEY'):
                    raise s.net.Pause('OPENAI_API_KEY missing; saved scores repaired offline, no request sent')
                with statistics_overlay():
                    try:
                        s.run()
                    finally:
                        s.report()


if __name__ == '__main__':
    try:
        main()
    except s.net.Pause as exc:
        print('BLOCKED: ' + str(exc), flush=True)
        sys.exit(2)
