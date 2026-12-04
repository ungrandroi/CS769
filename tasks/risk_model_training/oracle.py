"""Standard graph-constrained teacher: observed witnesses, fixed graph builder.

Future references select what to retain; future values are never inserted into
the model's information. This is an oracle operation teacher, not a performance
measurement or proof of an optimal compressed representation.
"""
from copy import deepcopy
import json
import re

from cs769.models.graph_memory.operation_space import STOP, canonical
from cs769.models.graph_memory.semantic_candidates import decoded


def leaves(value):
    if isinstance(value, dict):
        for child in value.values():
            yield from leaves(child)
    elif isinstance(value, list):
        for child in value:
            yield from leaves(child)
    else:
        yield value


def observed_bindings(value):
    if isinstance(value, dict):
        if '$observed' in value:
            yield value['$observed']
        for child in value.values():
            yield from observed_bindings(child)
    elif isinstance(value, list):
        for child in value:
            yield from observed_bindings(child)


def typed_equal(a, b):
    return type(a) is type(b) and a == b


def constraints(original, future_args, future_plan, future_users, config):
    calls = {c['id']: c['function'] for m in original['history'] for c in m.get('tool_calls', [])}
    bindings = list(observed_bindings(future_plan))
    args = [value for item in future_args for value in leaves(item)]
    # Conservative: an explicit future request for complete/raw history protects
    # receipts in full, instead of pretending scalar liveness covers that request.
    protect_all = config['protect_future_requested_detail'] and bool(re.search(
        r'\b(verbatim|raw response|all fields|all details|complete history|booking history)\b',
        ' '.join(future_users).lower()))
    required = []
    for message in original['history']:
        if message.get('role') != 'tool':
            continue
        cid = message['tool_call_id']
        function = calls[cid]
        value = decoded(message['content'])
        matched = [binding for binding in bindings if binding['tool'] == function['name']]
        if protect_all or not isinstance(value, dict) and matched:
            required.append({'call_id': cid, 'whole_receipt': deepcopy(message['content']),
                             'reason': 'explicit_detail_or_nonobject_dependency'})
            continue
        if not isinstance(value, dict):
            # Lists may be used by future scalar arguments; keep the full source.
            if any(typed_equal(v, a) for v in leaves(value) for a in args if not isinstance(a, bool)):
                required.append({'call_id': cid, 'whole_receipt': deepcopy(message['content']),
                                 'reason': 'nonobject_value_used_by_future_argument'})
            continue
        for key, item in value.items():
            referenced = any(not b.get('path') or b['path'][0] == key for b in matched)
            used = any(typed_equal(v, a) for v in leaves(item) for a in args if not isinstance(a, bool))
            if referenced or used:
                required.append({'call_id': cid, 'field': key, 'value': deepcopy(item),
                                 'reason': 'reference_binding' if referenced else 'future_argument_witness'})
    return required


def preserves(version, required):
    receipts = {m['tool_call_id']: m['content'] for m in version['history'] if m.get('role') == 'tool'}
    for item in required:
        if item['call_id'] not in receipts:
            return False
        raw = receipts[item['call_id']]
        if 'whole_receipt' in item:
            if raw != item['whole_receipt']:
                return False
        else:
            value = decoded(raw)
            if not isinstance(value, dict) or item['field'] not in value or not typed_equal(value[item['field']], item['value']):
                return False
    return True


def choose(version, pairs, required):
    eligible = [(action, after) for action, after in pairs
                if action['operation'] != STOP and preserves(after, required)]
    if eligible:
        return min(eligible, key=lambda pair: (pair[1]['memory_tokens'], canonical(pair[0])))
    return next(pair for pair in pairs if pair[0]['operation'] == STOP)


def rewards(pairs, chosen, settings):
    target = canonical(chosen)
    result = [settings['match'] if canonical(action) == target else settings['other'] for action, _ in pairs]
    if sum(value == settings['match'] for value in result) != 1:
        raise ValueError('Teacher must select exactly one operation at each state')
    return result
