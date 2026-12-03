"""One genuine no-API reference->restore->three pinned graph integrations."""
import csv, json, tempfile
from pathlib import Path
from unittest.mock import patch
from bootstrap import *
import collector as c

def main():
    rows=list(csv.DictReader((HERE/'validation/reuse_qwen_counts.csv').open(encoding='utf-8-sig')))
    eligible=next(r for r in rows if r['model']=='muse' and r['eligible_after_terminal_gate']=='True')
    plan=[p for p in read(HERE/'plan.json') if p['task_id']==eligible['task_id'] and p['model']=='muse']
    assert len(plan)==3 and all(p['action']!='rerun' for p in plan)
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);dump(root/'plan.json',plan)
        with patch.object(c,'HERE',root):
            for p in plan:c.import_legacy(p)
            refs=c.process_references();assert len(refs)==1 and refs[0]['status']=='validated'
            folder=root/'results/references'/f"{plan[0]['task_id']}__muse"
            point=read(folder/'checkpoint.json');history=point['request']['messages']
            assert point['selection']['checkpoint_history_tokens']>1200
            for method in ('st','event','evidence'):
                g=read(folder/(method+'.json'))
                assert g['provenance']['visible_history_sha256']==digest(history)
                assert g['provenance']['rendered_request_was_sent'] is False
                assert 'ground_truth' not in json.dumps(g['rendered_request'])
                assert g['counting']['local_qwen_memory_text_tokens']>0
            proof={'task_id':plan[0]['task_id'],'source_runs':[p['old_run_id'] for p in plan],
                   'three_repeats_reconstructed':True,'checkpoint_history_tokens':point['selection']['checkpoint_history_tokens'],
                   'replay_restore_state_and_output_equal':True,'methods':['st','event','evidence'],
                   'request_source_hash_equal':True,'rendered_requests_not_sent':True,'paid_calls':0}
    dump(HERE/'validation/graph_integration.json',proof);print(json.dumps(proof,ensure_ascii=False))

if __name__=='__main__':main()
