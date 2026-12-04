"""User-specified validation objective and unpenalized test accounting."""
import math
import statistics


def penalty(identity_tokens, quantile=.9, multiplier=2.):
    if not identity_tokens or not 0 <= quantile <= 1 or multiplier <= 0:
        raise ValueError('Invalid penalty population/parameters')
    values = sorted(identity_tokens)
    if any(not isinstance(x, (int, float)) or x < 0 or not math.isfinite(x) for x in values):
        raise ValueError('Invalid identity token observations')
    position = (len(values) - 1) * quantile
    low, high = math.floor(position), math.ceil(position)
    q = values[low] + (values[high] - values[low]) * (position - low)
    return {'identity_quantile_tokens': q, 'failure_tokens': multiplier * q,
            'quantile': quantile, 'multiplier': multiplier, 'quantile_method': 'linear',
            'population_size': len(values)}


def summarize(rows, split, failure_tokens, expected_numbers):
    if {r['number'] for r in rows} != set(expected_numbers) or len(rows) != len(expected_numbers):
        raise ValueError('Full split required; missing, duplicate or extra outcomes')
    if not rows or any(r.get('status') != 'complete' or r.get('passed') not in (True, False)
                       or not isinstance(r.get('total_tokens'), int) or r['total_tokens'] < 0 for r in rows):
        raise ValueError('Incomplete/unknown outcome cannot be treated as failure or zero tokens')
    result = {'questions': len(rows), 'passed': sum(r['passed'] for r in rows),
              'pass_rate': statistics.mean(r['passed'] for r in rows),
              'actual_total_tokens': sum(r['total_tokens'] for r in rows),
              'actual_mean_tokens': statistics.mean(r['total_tokens'] for r in rows)}
    if split == 'validation':
        result['selection_mean_tokens'] = statistics.mean(
            r['total_tokens'] if r['passed'] else failure_tokens for r in rows)
        result['failure_penalty_tokens'] = failure_tokens
    elif split != 'test':
        raise ValueError('Only validation and test have end-to-end metrics')
    return result
