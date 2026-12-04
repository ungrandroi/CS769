"""Exploratory teacher repair with frozen versions and shared uneditable prefix."""
import argparse
import json
from pathlib import Path
from unittest.mock import patch
from cs769.datasets.graph_risk import write, sha
from cs769.models.pilot_edits import as_chat
from cs769.tasks.offline_simulation.common import PROJECT, encoder, usage, content_count
from . import oracle_evaluation as harness
from . import state_preserving_teacher as teacher
from . import freeze_code, mark

ROOT = harness.ROOT.with_name('travel_fifty_teacher_v2')
SCRIPT = PROJECT / 'scripts/state_oracle_improvement.py'


def prepare(root):
    harness.prepare(root)
    config = json.loads((root / 'metadata/config.json').read_text())
    numbers = json.loads((root / 'metadata/splits.json').read_text())['test']
    epoch = json.loads((root / 'reports/frozen_selection.json').read_text())['epoch']
    prefixes = {}
    for number in numbers:
        source = harness.SOURCE / f'evaluations/test/epoch_{epoch}/unedited_graph/question_{number}'
        records = [json.loads(s) for s in (source / 'paid_records.jsonl').read_text().splitlines()]
        audits = [json.loads(s) for s in (source / 'graph_operations.jsonl').read_text().splitlines()]
        size = next(i for i,a in enumerate(audits) if a['graph'] is not None)
        folder = root / f'metadata/shared_first_turn/question_{number}'
        folder.mkdir(parents=True)
        for name, rows in [('paid_records.jsonl', records), ('graph_operations.jsonl', audits)]:
            (folder / name).write_text(''.join(json.dumps(row, ensure_ascii=False)+'\n' for row in rows[:size]))
        prefixes[f'test/epoch_{epoch}/constrained_oracle/question_{number}'] = {
            'folder': str(folder), 'sha256': {name: sha(folder/name) for name in ['paid_records.jsonl','graph_operations.jsonl']}}
    config['execution']['recovery_prefixes'] = prefixes
    write(root / 'metadata/config.json', config)
    write(root / 'metadata/teacher_protocol.json', {
        'version': 2, 'exploratory_after_test_diagnosis': True,
        'same_builder_schema_operations_solver_protocol': True,
        'repair': 'Protect observed transition edges and scalar receipts regardless of future argument reuse.',
        'all_ten_shared_first_user_turns': 'Replay unedited baseline paid prefix before first graph. Tokens fully counted. No outcome-based prefix selection.',
        'teacher_changed': True, 'solver_action_plan_injected': False,
        'historical_identity_protocol_differs': True,
        'target_passed_at_least': 9, 'target_identity_saving_fraction': .20})
    freeze_code(root)
    write(root / 'metadata/support_sources.json', {str(SCRIPT.relative_to(PROJECT)): sha(SCRIPT)})


def precheck(root):
    config = harness.check(root)
    cases = json.loads((root / 'metadata/cases.json').read_text())
    numbers = json.loads((root / 'metadata/splits.json').read_text())['test']
    enc = encoder()
    count = lambda t: len(enc.encode(t, disallowed_special=()))
    rows = []
    for number in numbers:
        case = next(c for c in cases if c['number']==number)
        projector = harness.TeacherProjector(case)
        before = after = decisions = 0
        for row in projector.tape:
            outgoing, audit = projector(row['request'], config, None, count)
            native = as_chat(row['request']['input'])
            delivered = as_chat(outgoing['input'])
            cost = usage([row])[0]['total_tokens']
            before += cost
            after += cost + content_count(delivered,enc)-content_count(native,enc)
            decisions += len(audit['edits'])
            if audit['graph']:
                assert teacher.preserves(audit['graph'], audit['teacher_required'])
                assert audit['current_turn_exact']
        rows.append(dict(number=number,identity_same_path_tokens=before,teacher_same_path_tokens=after,decisions=decisions))
        print(json.dumps(rows[-1]),flush=True)
    report = {'passed': all(r['teacher_same_path_tokens']<r['identity_same_path_tokens'] for r in rows),
              'rows': rows, 'offline_estimates_not_actual_performance': True}
    write(root/'reports/oracle_precheck.json',report)
    if not report['passed']:
        raise ValueError('Not every offline path saves tokens')
    mark(root,'prechecked')
    return report


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['prepare','precheck','run','_worker','status'])
    parser.add_argument('--root',type=Path,default=ROOT)
    parser.add_argument('--number',type=int)
    parser.add_argument('--authorize-api',action='store_true')
    args=parser.parse_args()
    root=args.root.resolve()
    # Overrides affect this isolated process only; all original source stays frozen.
    with patch.object(harness,'constraints',teacher.constraints), patch.object(harness,'choose',teacher.choose), patch.object(harness,'SCRIPT',SCRIPT), patch.object(harness,'precheck',precheck):
        if args.mode=='prepare': result=prepare(root)
        elif args.mode=='precheck': result=precheck(root)
        elif args.mode=='_worker': result=harness.one(root,args.number,args.authorize_api)
        elif args.mode=='run':
            result=harness.run(root,args.authorize_api)
            result['teacher_rules_changed']=True
            result['protocol']=json.loads((root/'metadata/teacher_protocol.json').read_text())
            write(root/'reports/teacher_test_complete.json',result)
            report=root/'reports/report.md'
            report.write_text(report.read_text().replace('冻结现有teacher，无语义修复。','v2保留状态变更证据；首轮复用原始图基线，全部token计入。探索性修复实验。'))
        else:
            result={name:json.loads((root/path).read_text()) if (root/path).exists() else None for name,path in [('manifest','metadata/manifest.json'),('progress','reports/progress.json'),('result','reports/teacher_test_complete.json')]}
    print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)
