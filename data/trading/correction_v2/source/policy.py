"""Single-tool execution and deterministic selection, independent of scores."""
import copy, json

REJECTION = ('Protocol rejection: exactly one named tool is allowed per model response. '
             'This entire batch was NOT executed; no assignments or tool state changes took effect. '
             'Send one tool call, read its observation, then decide the next call.')

def apply_calls(env, calls):
    before = env.snapshot()
    if len(calls) > 1:
        return {'expressions': [], 'outputs': [REJECTION for _ in calls],
                'actual_call_count': 0, 'protocol_rejected': True,
                'state_before': before, 'state_after': env.snapshot()}
    expressions, outputs = [], []
    for call in calls:
        expression, output = env.execute(call)
        # Unknown/invalid calls never entered a named simulator method.
        if expression:
            expressions.append(expression)
        outputs.append(output)
    return {'expressions': expressions, 'outputs': outputs,
            'actual_call_count': len(expressions), 'protocol_rejected': False,
            'state_before': before, 'state_after': env.snapshot()}

def visible_assistant(response):
    msg = response['choices'][0]['message']
    result = {k: copy.deepcopy(v) for k, v in msg.items()
              if k in ('content', 'tool_calls', 'reasoning', 'reasoning_details', 'refusal', 'annotations')}
    if result.get('reasoning_details'):
        result.pop('reasoning', None)
    result['role'] = 'assistant'
    return result

def breakpoint(events, get_request, counter):
    """MD N-1/<=1000->N, followed by user's stronger strict >1200 gate.

    Never move to another boundary just to manufacture eligibility. No score
    is accepted by this function. Protocol rejections are not actual calls.
    """
    actual = [i for i, e in enumerate(events)
              if e.get('actual_call_count', len(e.get('calls', []))) == 1]
    if len(actual) < 5:
        return {'eligible': False, 'reason': 'fewer_than_five_actual_calls', 'actual_calls': len(actual)}
    index = actual[-2]
    n = counter.count(get_request(index)['messages'])
    fallback = n <= 1000
    if fallback:
        index = actual[-1]
        n = counter.count(get_request(index)['messages'])
    return {'eligible': n > 1200, 'reason': 'accepted' if n > 1200 else 'checkpoint_history_not_strictly_gt1200',
            'request_index': index, 'before_actual_call_number': len(actual) if fallback else len(actual)-1,
            'remaining_actual_calls': 1 if fallback else 2, 'checkpoint_history_tokens': n,
            'md_fallback_used': fallback, 'actual_calls': len(actual)}

def choose(candidates):
    eligible = [r for r in candidates if r.get('eligible')]
    return sorted(eligible, key=lambda r: (-r['terminal_history_tokens'], -r['actual_calls'], r['repeat']))[0] if eligible else None

