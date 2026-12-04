"""State-preserving teacher, same builder and finite source-edit grammar as v1."""
from copy import deepcopy
import json
import re
from . import oracle as v1
from cs769.models.graph_memory.semantic_candidates import decoded
from cs769.models.graph_memory.operation_space import STOP, canonical


def constraints(original, future_args, future_plan, future_users, config):
    required = v1.constraints(original, future_args, future_plan, future_users, config)
    calls = {c['id']: c['function'] for m in original['history'] for c in m.get('tool_calls', [])}
    for message in original['history']:
        if message.get('role') != 'tool':
            continue
        cid = message['tool_call_id']
        name = calls[cid]['name']
        value = decoded(message['content'])
        query = bool(re.match(r'^(get_|view_|list_|search_|check_|compute_)', name))
        failed = isinstance(value, dict) and any(
            (k.lower() == 'error' and bool(v)) or (('status' in k.lower() or k.lower() in ('ok','success')) and v is False)
            for k,v in value.items())
        if query and not failed:
            continue
        # A completed/failed action is state evidence even when no future call
        # reuses its ID. Keep its edge and scalar receipt; project bulky snapshots.
        required.append({'call_id': cid, 'presence': True, 'reason': 'observed_state_transition'})
        if isinstance(value, dict):
            for key, item in value.items():
                if not isinstance(item, (dict, list)):
                    required.append({'call_id': cid, 'field': key, 'value': deepcopy(item),
                                     'reason': 'transition_scalar_evidence'})
        else:
            required.append({'call_id': cid, 'whole_receipt': deepcopy(message['content']),
                             'reason': 'transition_nonobject_evidence'})
    return required


def preserves(version, required):
    receipts = {m['tool_call_id'] for m in version['history'] if m.get('role') == 'tool'}
    return all(r['call_id'] in receipts for r in required) and v1.preserves(
        version, [r for r in required if not r.get('presence')])


def choose(version, pairs, required):
    eligible = [(action, after) for action, after in pairs
                if action['operation'] != STOP and preserves(after, required)]
    if eligible:
        return min(eligible, key=lambda pair: (pair[1]['memory_tokens'], canonical(pair[0])))
    return next(pair for pair in pairs if pair[0]['operation'] == STOP)
