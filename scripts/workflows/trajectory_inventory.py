"""Combine selected cohorts at their saved real compaction boundaries."""
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main():
    kept, excluded, inputs = [], [], []
    seen = set()
    for folder, domain in [('data', None), ('data/travel', 'travel'), ('data/vehicle', 'vehicle'),
                           ('data/trading', 'trading')]:
        index = ROOT / folder / 'index.csv'
        inputs.append({'file': str(index.relative_to(ROOT)),
                       'sha256': hashlib.sha256(index.read_bytes()).hexdigest()})
        with index.open(encoding='utf-8-sig', newline='') as stream:
            for original in csv.DictReader(stream):
                dataset = original.get('dataset', 'BFCL')
                model = original.get('model_key', original['model'])
                task = original.get('task', original.get('task_id'))
                key = (dataset.lower(), model, task)
                if key in seen:
                    raise ValueError(f'Duplicate selected trajectory: {key}')
                seen.add(key)
                cp = int(original.get('cp_history_tokens', original.get('prefix_tool_history_tokens')))
                fallback = (original.get('compaction_rule') == 'last_call_fallback'
                            or original.get('moved_to_last_call_request') == 'True')
                if cp <= 1000 and not fallback:
                    raise ValueError(f'Short prefix without evaluated last-call fallback: {key}')
                file = original['file'] if folder == 'data' else str(Path(folder) / original['file'])
                row = dict(dataset=dataset, domain=domain or ('appworld' if dataset.lower() == 'appworld' else 'filesystem'),
                           model=model, task=task, repeat=original['repeat'],
                           history_tokens=int(original.get('history_tokens', original.get('tool_history_tokens'))),
                           actual_tool_calls=int(original.get('tool_call_turns', original.get('actual_tool_calls'))),
                           cp_history_tokens=cp,
                           cp_request_index=int(original.get('cp_request_index', original.get('request_index'))),
                           remaining_actual_calls=int(original['remaining_actual_calls']), file=file,
                           reason='eligible' if cp > 1000 else 'last_call_prefix_le_1000')
                assert row['history_tokens'] > 1200 and row['actual_tool_calls'] >= 5
                (kept if cp > 1000 else excluded).append(row)
    out = ROOT / 'data/current-selection'
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in [('index.csv', kept), ('excluded.csv', excluded)]:
        with (out / name).open('w', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(kept[0]), lineterminator='\n')
            writer.writeheader()
            writer.writerows(rows)
    models = defaultdict(Counter)
    for row in kept:
        models[row['model']][row['domain']] += 1
    summary = dict(version='selected-cohort-prefix-filter-v2', date='2026-12-02',
                   rule='Reject a trajectory if tool history at its saved last-call fallback boundary is <= 1000 tokens.',
                   scope='Filter existing filesystem/AppWorld/travel/vehicle representatives without reselection; trading representatives selected from three repeats under the new prefix rule. No quota backfill.',
                   boundary='Use original real request boundaries, including intact multi-call batches; no synthetic interior boundaries.',
                   input_trajectories=len(seen), kept=len(kept), excluded=len(excluded),
                   by_model=dict(models), by_domain=dict(Counter(r['domain'] for r in kept)),
                   derived_copies_counted=False, execution_protocol_filter_applied=False,
                   source_indexes=inputs, new_api_calls=0)
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
