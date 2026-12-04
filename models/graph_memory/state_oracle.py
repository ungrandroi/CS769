"""Source-backed edits that retain the existing state-graph builder and renderer.

No task answers are read here. The experiment task supplies oracle constraints.
Edits change source evidence, then rebuild the complete derived state chain.
"""
from copy import deepcopy
import json

from cs769.models.pilot_edits import build_version, candidates, apply as pilot_apply, digest, compact


def validate(version, count):
    if version['graph_kind'] != 'state':
        raise ValueError('Expected state graph')
    rebuilt = build_version(version['history'], 'state', count, user_layout='single_copy_v1')
    if rebuilt['graph'] != version['graph'] or rebuilt['memory_text'] != version['memory_text']:
        raise ValueError('Graph or rendered text differs from state builder')
    graph = version['graph']
    if graph.get('method') != 'v1-compact' or graph.get('semantic_schema_version') != 'mixed-state-transition-1':
        raise ValueError('Unexpected state schema')
    nodes, edges, sources = graph['state_nodes'], graph['tool_call_edges'], graph['source_messages']
    previous = 's0'
    if 's0' not in nodes or len(nodes) != len(edges) + 1:
        raise ValueError('Invalid state chain size')
    for edge in edges.values():
        if edge['from'] != previous or edge['to'] not in nodes:
            raise ValueError('Broken state transition')
        if nodes[edge['to']].get('inherits') != previous:
            raise ValueError('Broken state inheritance')
        if edge['input_message'] not in sources or edge['return_message'] not in sources:
            raise ValueError('Missing source evidence')
        previous = edge['to']
    if graph['current_state'] != previous:
        raise ValueError('Wrong current state')
    return {'state_chain_valid': True, 'builder_exact': True, 'state_nodes': len(nodes),
            'tool_edges': len(edges), 'business_semantics': graph['domain_coverage']}


def actions(version, count):
    yield from candidates(version, count, include_assistant_statements=True)
    for message in version['history']:
        if message.get('role') != 'tool':
            continue
        try:
            value = json.loads(message['content'])
        except (ValueError, TypeError):
            continue
        if not isinstance(value, dict):
            continue
        for field in value:
            # Preserve explicit success/failure evidence on retained interactions.
            if field == 'error' or 'status' in field.lower() or field.lower() in ('success', 'ok'):
                continue
            yield {'operation': 'project_result_field_and_rebuild_state_graph',
                   'source_graph_sha256': version['graph_sha256'],
                   'call_id': message['tool_call_id'], 'field': field}


def apply(version, action, count):
    before = digest(version)
    if action['source_graph_sha256'] != version['graph_sha256']:
        raise ValueError('Stale graph edit')
    if action['operation'] != 'project_result_field_and_rebuild_state_graph':
        result = pilot_apply(version, action, count)
    else:
        # Require membership: callers cannot turn field projection into a rewrite.
        if action not in list(actions(version, count)):
            raise ValueError('Not a declared state operation')
        history = deepcopy(version['history'])
        matches = [m for m in history if m.get('role') == 'tool'
                   and m['tool_call_id'] == action['call_id']]
        if len(matches) != 1:
            raise ValueError('Expected one receipt')
        value = json.loads(matches[0]['content'])
        removed = value.pop(action['field'])
        matches[0]['content'] = compact(value)
        result = build_version(history, 'state', count, user_layout='single_copy_v1')
        result['edit'] = deepcopy(action)
        result['edit_audit'] = {'removed_field': action['field'], 'removed_value': removed,
                                'retained_values_exact': True, 'derived_graph_rebuilt': True}
    if result['seen_user_requests'] != version['seen_user_requests']:
        raise ValueError('User text changed')
    if digest(version) != before:
        raise AssertionError('Source mutated')
    validate(result, count)
    return result


def preserves(version, required):
    receipts = {}
    for message in version['history']:
        if message.get('role') == 'tool':
            try:
                receipts[message['tool_call_id']] = json.loads(message['content'])
            except (ValueError, TypeError):
                pass
    return all(isinstance(receipts.get(item['call_id']), dict)
               and item['field'] in receipts[item['call_id']]
               and type(receipts[item['call_id']][item['field']]) is type(item['value'])
               and receipts[item['call_id']][item['field']] == item['value'] for item in required)


def reduce(version, required, count):
    """Greedy local oracle candidate, not a proof of a global minimum."""
    current, steps = version, []
    while True:
        choices = []
        for action in actions(current, count):
            edited = apply(current, action, count)
            saving = current['memory_tokens'] - edited['memory_tokens']
            if saving > 0 and preserves(edited, required):
                choices.append((saving, compact(action), edited))
        if not choices:
            break
        _, _, edited = sorted(choices, key=lambda item: (-item[0], item[1]))[0]
        steps.append({'action': edited['edit'], 'audit': edited['edit_audit'],
                      'before_tokens': current['memory_tokens'], 'after_tokens': edited['memory_tokens'],
                      'before_hash': current['graph_sha256'], 'after_hash': edited['graph_sha256']})
        current = edited
    return current, steps
