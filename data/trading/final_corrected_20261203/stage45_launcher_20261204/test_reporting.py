"""Synthetic isolated reporting fixtures. Never counts as experimental results."""
import copy,io,json,socket,tempfile,unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
import summarize as r
socket.socket.connect=lambda *a,**k:(_ for _ in ()).throw(RuntimeError('Offline test: network forbidden'))

class Tests(unittest.TestCase):
    def fixture(self,root):
        r.save(root/'config.json',r.read(r.ROOT/'config.json'))
        plan=r.read(r.ROOT/'plan40.json');r.save(root/'plan40.json',plan)
        return plan

    def test_unknown_usage_is_not_zero_and_no_editor_cost_for_identity(self):
        data=r.phase([{'cost_usd':None,**{k:None for k in ('input_tokens','cached_input_tokens','output_tokens','reasoning_tokens','total_tokens','http_seconds')}}])
        self.assertEqual(data['unknown_cost_requests'],1);self.assertIsNone(data['input_tokens_known_sum'])
        self.assertEqual(data['input_tokens_coverage'],'0/1')
        self.assertEqual(r.phase([],False)['known_cost_lower_bound_usd'],'0')
        self.assertIsNone(r.phase([])['known_cost_lower_bound_usd'])

    def test_empty_new40_never_imports_old_scores(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);self.fixture(root)
            with redirect_stdout(io.StringIO()):proof=r.build(root,root/'report',verify=False)
            self.assertEqual(proof['scored'],0);self.assertEqual(proof['status_counts'],{'not_run':40})
            self.assertEqual(proof['new_physical_requests'],0)

    def test_real_response_cost_recovery_and_completed_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);plan=self.fixture(root);item=plan[0];run=root/'results/runs'/item['run_id'];request='results/runs/'+item['run_id']+'/requests/0002/attempts/00'
            model=next(m for m in r.read(root/'config.json')['models'] if m['alias']=='gpt')
            body={'model':model['id'],'reasoning_effort':'none','max_completion_tokens':4096,'messages':[{'role':'user','content':'Offline synthetic user request'}]}
            response={'id':'offline_fake_response','model':model['id'],'usage':{'prompt_tokens':100,'completion_tokens':20,'total_tokens':120,'prompt_tokens_details':{'cached_tokens':0},'completion_tokens_details':{'reasoning_tokens':0}}}
            row={'id':1,'owner':item['run_id'],'attempt':0,'request_path':request,'status':'reserved_before_send','accounted_cost_usd':None,'usage':None,'reserved_usd':'0.01'}
            r.save(root/'results/ledger.json',{'requests':[row]});r.save(root/request/'request.json',body);r.save(root/request/'response.json',response)
            cp={'environment':{'synthetic_state':True},'request_index_0based':1,'request':body}
            r.save(run/'initial_memory.json',{'prefix_events':1})
            r.save(run/'progress.json',{'continuation_wall_seconds':3.25})
            r.save(run/'trajectory.json',{'events':[{}, {'state_before':cp['environment'],'response':response,'actual_call_count':1,'calls':[{'function':{'name':'synthetic_tool'}}],'protocol_rejected':False}]})
            r.save(run/'summary.json',{'official_success':False,'stop_reason':'complete'})
            r.save(run/'official_score.json',{'valid':False,'error_type':'synthetic_failure'})
            before=(root/'results/ledger.json').read_bytes()
            with patch.object(r.s,'checkpoint',return_value=cp),redirect_stdout(io.StringIO()):proof=r.build(root,root/'report',verify=False)
            data=r.read(root/'report/report_data.json');first=data['rows'][0]
            self.assertEqual((proof['scored'],proof['success'],proof['failure']),(1,0,1))
            self.assertEqual(first['model_rounds'],1);self.assertEqual(first['actual_tool_calls'],1)
            self.assertEqual(first['status'],'official_failure');self.assertEqual(first['continuation_seconds'],3.25)
            self.assertEqual(proof['unknown_cost_requests'],0)
            self.assertEqual(before,(root/'results/ledger.json').read_bytes())
            r.save(run/'summary.json',{'official_success':True})
            with patch.object(r.s,'checkpoint',return_value=cp),self.assertRaisesRegex(AssertionError,'Official score/summary mismatch'):
                r.build(root,root/'report',verify=False)

if __name__=='__main__':unittest.main(verbosity=2)
