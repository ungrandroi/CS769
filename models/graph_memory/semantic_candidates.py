"""Observation-only graph proposals; no task IDs, plans or future records.

The existing evidence builder owns the graph schema. These transformations change
only its source contents. Values and operation receipts are never synthesized.
"""
from copy import deepcopy
import ast
import json
import re

from cs769.models.pilot_edits import compact

def decoded(text):
    """Only normalize exactly JSON-representable values; retain other receipts."""
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        try:
            value = ast.literal_eval(text)
            json.dumps(value, allow_nan=False)
            return value
        except (TypeError, ValueError, SyntaxError):
            return text


def removable(field, user_text):
    key = field.lower().replace('_', '')
    # Explicit requests for raw detail override the default field projection.
    if re.search(r'\b(verbatim|raw response|all fields|all details|complete history)\b', user_text):
        return False
    aliases = {
        'metadata': ('metadata',),
        'bookinghistory': ('history', 'previous booking', 'past booking'),
        'intermediarycities': ('intermediar', 'intermediate', 'cities along', 'cities between', 'towns along'),
    }
    if key in aliases:
        return not any(term in user_text for term in aliases[key])
    if re.fullmatch(r'ma\(\d+\)', key):
        return not any(term in user_text for term in ('moving average', 'ma(', 'technical indicator', 'historical price'))
    return False


def project_value(value, user_text, removed, path=()):
    if isinstance(value, dict):
        out = {}
        for key, val in value.items():
            if removable(key, user_text):
                removed.append({'path': list(path + (key,)), 'value': deepcopy(val)})
            else:
                out[key] = project_value(val, user_text, removed, path + (key,))
        return out
    # Ordinary lists, their order, duplicates and exact strings are protected.
    return deepcopy(value)


def proposals(history, visible_requirements=None):
    requirements = history if visible_requirements is None else visible_requirements
    user_text = '\n'.join(str(m.get('content', '')) for m in requirements if m.get('role') == 'user').lower()
    projected, removed = [], []
    for message in history:
        m = deepcopy(message)
        if m.get('role') == 'assistant':
            m['content'] = ''
            if not m.get('tool_calls'):
                continue
        if m.get('role') == 'tool':
            local = []
            value = project_value(decoded(m['content']), user_text, local)
            if isinstance(value, (dict, list)):
                m['content'] = compact(value)
            removed.extend({'call_id': m['tool_call_id'], **item} for item in local)
        projected.append(m)
    yield 'dependency_records', projected, {'removed_fields': removed, 'operation': 'project_named_auxiliary_fields'}

    # A compact table keeps the full action/argument/receipt associations and
    # chronology. Equal receipts can share an earlier payload, but distinct
    # states (e.g. created versus cancelled) always remain separate.
    result, calls, rows, receipts = [], {}, [], {}
    def flush():
        if rows:
            result.append({'role': 'assistant', 'content':
                'Observed tool records; columns are step, tool, arguments, result. '
                'result_ref refers to an earlier step with the exact same result. '
                'These operations already ran; errors remain errors.\n' + compact(rows)})
            rows.clear()
    step = 0
    for m in projected:
        if m.get('role') == 'user':
            flush()
            result.append(deepcopy(m))
            receipts.clear()  # References stay inside a single emitted table.
        elif m.get('role') == 'assistant':
            for call in m.get('tool_calls', []):
                calls[call['id']] = call['function']
        elif m.get('role') == 'tool':
            step += 1
            call = calls[m['tool_call_id']]
            value = decoded(m['content'])
            key = compact(value)
            observed = {'result_ref': receipts[key]} if key in receipts and len(key) > 80 else value
            receipts.setdefault(key, step)
            rows.append([step, call['name'], decoded(call['arguments']), observed])
    flush()
    yield 'receipt_table', result, {'removed_fields': removed, 'operation': 'project_and_share_exact_receipts'}
