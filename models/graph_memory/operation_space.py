"""One finite, executable graph-operation space shared by teacher and learner.

Operations edit observed source messages and rebuild the SAME graph type. No
answer access, future access, task identifiers, or outcome-based candidate filter.
"""
from copy import deepcopy
import json

from cs769.models.pilot_edits import (build_version, apply as delete_apply,
                                      candidates as deletion_candidates, compact, digest)
from cs769.models.graph_memory.semantic_candidates import decoded

VERSION = 'source_graph_operations_v1'
PROJECT = 'project_result_field_and_rebuild_graph'
STOP = 'stop_editing'


def canonical(action):
    """Hashes locate a state for execution; they are not a learnable operation feature."""
    return compact({k: v for k, v in action.items()
                    if k not in ('source_graph_sha256', 'source_history_sha256', 'resulting_memory_tokens')})


def check_graph(version, count):
    rebuilt = build_version(version['history'], version['graph_kind'], count, user_layout='single_copy_v1')
    if rebuilt['graph'] != version['graph'] or rebuilt['memory_text'] != version['memory_text']:
        raise ValueError('Graph must exactly match its declared graph builder and renderer')
    if version['graph_kind'] == 'state':
        from cs769.models.graph_memory.state_oracle import validate
        validate(version, count)
    return True


def apply(version, action, count):
    if action.get('source_graph_sha256') != version['graph_sha256']:
        raise ValueError('Stale operation')
    if action['operation'] == STOP:
        return deepcopy(version)
    before = digest(version)
    if action['operation'] == PROJECT:
        history = deepcopy(version['history'])
        receipts = [m for m in history if m.get('role') == 'tool'
                    and m['tool_call_id'] == action['call_id']]
        if len(receipts) != 1:
            raise ValueError('Projection needs exactly one observed receipt')
        value = decoded(receipts[0]['content'])
        field = action['field']
        if not isinstance(value, dict) or field not in value:
            raise ValueError('Projection field absent')
        if field.lower() in ('error', 'success', 'ok') or 'status' in field.lower():
            raise ValueError('Cannot project success/error status off a retained receipt')
        del value[field]
        receipts[0]['content'] = compact(value)
        result = build_version(history, version['graph_kind'], count, user_layout='single_copy_v1')
    elif action['operation'] in ('delete_interaction_and_rebuild_derived_graph',
                                 'delete_assistant_statement_and_rebuild_derived_graph'):
        result = delete_apply(version, action, count)
    else:
        raise ValueError('Operation outside declared finite space')
    if result['seen_user_requests'] != version['seen_user_requests']:
        raise ValueError('Operation changed protected user requests')
    if digest(version) != before:
        raise AssertionError('Input graph mutated')
    check_graph(result, count)
    return result


def enumerate_legal(version, count, options):
    """Exhaust EVERY legal one-step edit plus STOP; no sampling/top-k/risk gate.

All edits must reduce rendered graph tokens, so repeated editing terminates.
Multi-field subsets are reachable as sequences of single-field operations.
"""
    result = []
    for action in deletion_candidates(version, count, include_assistant_statements=options['delete_assistant_statement']):
        if action['operation'].startswith('delete_interaction') and not options['delete_interaction']:
            continue
        after = apply(version, action, count)
        result.append((action, after))
    if options['project_result_field']:
        calls = {c['id']: c['function']['name'] for m in version['history'] for c in m.get('tool_calls', [])}
        for message in version['history']:
            if message.get('role') != 'tool':
                continue
            value = decoded(message['content'])
            if not isinstance(value, dict):
                continue
            for key in value:
                if key.lower() in ('error', 'success', 'ok') or 'status' in key.lower():
                    continue
                action = {'operation': PROJECT, 'source_graph_sha256': version['graph_sha256'],
                          'call_id': message['tool_call_id'], 'tool': calls[message['tool_call_id']], 'field': key}
                after = apply(version, action, count)
                if after['memory_tokens'] < version['memory_tokens']:
                    result.append((action, after))
    if options['stop']:
        result.append(({'operation': STOP, 'source_graph_sha256': version['graph_sha256']}, version))
    keys = [canonical(action) for action, _ in result]
    if len(set(keys)) != len(keys) or not result:
        raise ValueError('Candidate space must be nonempty and have unique operations')
    return sorted(result, key=lambda pair: canonical(pair[0]))


def information(version, native_current_turn):
    # Exactly the visible graph and the unchanged current native interaction.
    return {'graph_mode': version['graph_kind'], 'graph_memory': version['memory_text'],
            'current_turn': deepcopy(native_current_turn)}


def render_input(info, operation):
    """The model has EXACTLY two inputs. No rewards or oracle witnesses here."""
    return compact({'information': info, 'operation': json.loads(canonical(operation))})


def choose_all(version, current, count, options, score):
    pairs = enumerate_legal(version, count, options)
    texts = [render_input(information(version, current), action) for action, _ in pairs]
    values = score(texts)
    import math
    if len(values) != len(pairs) or any(not math.isfinite(v) for v in values):
        raise ValueError('Every legal operation needs a finite predicted reward')
    # Tie-break uses the canonical operation, never oracle labels or future state.
    index = min(range(len(pairs)), key=lambda i: (-values[i], canonical(pairs[i][0])))
    audit = {'candidate_count': len(pairs), 'all_candidates_scored': True,
             'scores': [{'operation': a, 'predicted_reward': p} for (a, _), p in zip(pairs, values)],
             'chosen': pairs[index][0], 'predicted_reward': values[index]}
    return pairs[index][0], pairs[index][1], audit
