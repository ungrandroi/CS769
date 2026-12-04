"""State oracle repair v3: source edits followed by a current-state checkpoint."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
from unittest.mock import patch
from cs769.datasets.graph_risk import write, sha
from cs769.models.pilot_edits import as_chat, build_version
from cs769.models.graph_memory.operation_space import STOP, canonical, information, render_input
from cs769.tasks.risk_graph_comparison.graph import response_items
from cs769.tasks.offline_simulation.common import PROJECT
from . import oracle_evaluation as harness
from . import state_oracle_improvement as v2run
from . import state_preserving_teacher as teacher
from .oracle import typed_equal
from .state_checkpoint import CHECKPOINT, enumerate_operations, validate_checkpoint
from . import freeze_code

ROOT=harness.ROOT.with_name('travel_fifty_teacher_v3')
SCRIPT=PROJECT/'scripts/state_checkpoint_evaluation.py'


def all_values(value):
    yield value
    if isinstance(value,dict):
        for v in value.values(): yield from all_values(v)
    elif isinstance(value,list):
        for v in value: yield from all_values(v)


def retains_required(after,required):
    values=list(all_values(after['graph']['state_nodes']))
    for item in required:
        if item.get('presence'): continue  # represented as state, not an archived edge
        if 'field' in item:
            if not any(typed_equal(item['value'],v) for v in values):return False
        else:
            from cs769.models.graph_memory.semantic_candidates import decoded
            whole=decoded(item['whole_receipt'])
            if isinstance(whole,dict):
                if not any(isinstance(v,dict) and all(k in v and typed_equal(w,v[k]) for k,w in whole.items()) for v in values):return False
            elif not any(typed_equal(whole,v) for v in values):return False
    return True


class Projector(harness.TeacherProjector):
    def __call__(self,request,config,unused_score,count):
        import time
        started=time.monotonic()
        native=as_chat(request['input']);b=max(i for i,m in enumerate(native) if m.get('role')=='user')
        if b==0:return harness.base_project_request(request,config,None,count)
        prefix,current=native[:b],native[b:]
        version=build_version(prefix,config['graph_mode'],count,user_layout='single_copy_v1')
        original=version['graph_sha256']
        turn,args,alignment=harness.reference_suffix(self.case,self.tape,native)
        users=[m['content'] for messages in self.case['entry']['question'][turn:] for m in messages if m.get('role')=='user']
        required=teacher.constraints(version,args,self.case['plan']['turns'][turn:],users,config['oracle'])
        audits=[]
        for step in range(config['operations']['max_edits_per_request']+2):
            pairs=enumerate_operations(version,count,config['operations'])
            if version.get('state_checkpoint'):
                chosen,after=pairs[0]
            else:
                chosen,after=teacher.choose(version,[(a,v) for a,v in pairs if a['operation']!=CHECKPOINT],required)
                if chosen['operation']==STOP:
                    eligible=[p for p in pairs if p[0]['operation']==CHECKPOINT and retains_required(p[1],required)]
                    if eligible:
                        chosen,after=eligible[0]
                        validate_checkpoint(version,after,count)
            target=canonical(chosen)
            # A future learner uses this exact finite candidate list and input
            # renderer. The teacher's source-first policy labels one action 1.
            texts=[render_input(information(version,current),a) for a,_ in pairs]
            assert len(texts)==len(set(canonical(a) for a,_ in pairs))
            audits.append({'candidate_count':len(pairs),'all_candidates_scored':True,
                'scores':[{'operation':a,'predicted_reward':float(canonical(a)==target)} for a,_ in pairs],
                'chosen':chosen,'predicted_reward':1.})
            if chosen['operation']==STOP: break
            version=after
        else:raise RuntimeError('No STOP within declared operation bound')
        outgoing=deepcopy(request)
        outgoing['input']=response_items([{'role':'user','content':version['memory_text']}]+deepcopy(current))
        return outgoing,{'edits':audits,'original_graph_sha256':original,'graph':version,
                        'current_turn_exact':True,'graph_mode':'state',
                        'selector':'state_preserving_checkpoint_teacher_v3','teacher_required':required,
                        'reference_alignment':alignment,'teacher_seconds':time.monotonic()-started}


def prepare(root):
    v2run.prepare(root)
    write(root/'metadata/teacher_protocol.json',{
        'version':3,'exploratory_after_test_diagnosis':True,'teacher_changed':True,
        'same_state_graph_kind':True,'same_solver_and_current_native_turn':True,
        'additional_operation':CHECKPOINT,
        'operation_contract':'Materialize observed current state as initial checkpoint; archive prior edges and proof metadata. Keep protected observed dependencies. No future facts or action plan.',
        'travel_semantics':'Successful observed book/cancel/budget/auth receipts; all other unmodeled results retained as observations. Current modeled entities preserved.',
        'all_ten_shared_first_user_turns':True,'all_prefix_tokens_counted':True,
        'target_passed_at_least':9,'target_identity_saving_fraction':.20,
        'historical_identity_protocol_differs':True,'old_risk_weights_not_retrained':True})
    freeze_code(root)
    write(root/'metadata/support_sources.json',{str(SCRIPT.relative_to(PROJECT)):sha(SCRIPT),
        'tests/product/test_state_checkpoint.py':sha(PROJECT/'tests/product/test_state_checkpoint.py')})


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['prepare','precheck','run','_worker'])
    parser.add_argument('--root',type=Path,default=ROOT)
    parser.add_argument('--number',type=int)
    parser.add_argument('--authorize-api',action='store_true')
    args=parser.parse_args();root=args.root.resolve()
    with patch.object(harness,'TeacherProjector',Projector),patch.object(harness,'SCRIPT',SCRIPT),patch.object(harness,'precheck',v2run.precheck):
        if args.mode=='prepare':result=prepare(root)
        elif args.mode=='precheck':result=v2run.precheck(root)
        elif args.mode=='_worker':result=harness.one(root,args.number,args.authorize_api)
        else:
            result=harness.run(root,args.authorize_api)
            result.update(teacher_rules_changed=True,protocol=json.loads((root/'metadata/teacher_protocol.json').read_text()))
            write(root/'reports/teacher_test_complete.json',result)
            p=root/'reports/report.md'
            p.write_text(p.read_text().replace('冻结现有teacher，无语义修复。','v3保留业务状态、增加当前状态checkpoint操作；首轮复用原始图基线，全部token计入。探索性修复。').replace('只通过既有operation','通过原有删减及新增checkpoint operation'))
    print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)
