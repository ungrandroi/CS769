"""Offline regression through actual collector/transport/evaluator boundaries."""
import copy, io as streamio, json, os, tempfile, unittest, urllib.error
from pathlib import Path
from unittest.mock import patch
from bootstrap import *
import policy, collector as c, transport_v2 as net
from history_counter import make_counter

CFG=read(HERE/'config.json')
def call(name='get_account_balance',n=1):
    return {'id':f'call{n}','type':'function','function':{'name':name,'arguments':'{}'}}

class FakeCounter:
    def count(self,messages):return messages[0]['length']

class Tests(unittest.TestCase):
    def test_01_multi_tool_has_zero_effect(self):
        class Env:
            def __init__(self):self.n=0
            def snapshot(self):return {'n':self.n}
            def execute(self,c):self.n+=1;return 'f()', 'ok'
        e=Env();r=policy.apply_calls(e,[call(n=1),call(n=2)])
        self.assertEqual(e.n,0);self.assertEqual(r['actual_call_count'],0)
        self.assertEqual(len(r['outputs']),2);self.assertIn('NOT executed',r['outputs'][0])
        self.assertEqual(r['state_before'],r['state_after'])
        self.assertEqual(policy.apply_calls(e,[call()])['actual_call_count'],1)

    def test_02_failed_named_tool_still_counts(self):
        class Env:
            def snapshot(self):return {}
            def execute(self,c):return 'f()', 'Error during execution: invalid value'
        self.assertEqual(policy.apply_calls(Env(),[call()])['actual_call_count'],1)

    def test_03_strict_cp_boundaries_and_MD_fallback(self):
        ev=[{'actual_call_count':1} for _ in range(5)]
        counts=[10,20,30,1200,1400]
        request=lambda i:{'messages':[{'length':counts[i]}]}
        p=policy.breakpoint(ev,request,FakeCounter())
        self.assertFalse(p['eligible']);self.assertEqual(p['request_index'],3)
        counts[3]=1000;p=policy.breakpoint(ev,request,FakeCounter())
        self.assertTrue(p['eligible']);self.assertEqual(p['request_index'],4)
        self.assertEqual(p['remaining_actual_calls'],1)
        counts[4]=1200;self.assertFalse(policy.breakpoint(ev,request,FakeCounter())['eligible'])
        counts[3]=1201;self.assertTrue(policy.breakpoint(ev,request,FakeCounter())['eligible'])

    def test_04_selection_never_prefers_success(self):
        rows=[{'eligible':True,'terminal_history_tokens':2000,'actual_calls':6,'repeat':1,'official_success':True},
              {'eligible':True,'terminal_history_tokens':3000,'actual_calls':5,'repeat':2,'official_success':False}]
        self.assertEqual(policy.choose(rows)['repeat'],2)

    def test_05_Qwen_template_delta_fixed_parts(self):
        counter=make_counter()
        plain=[{'role':'system','content':'Fixed rule.'},{'role':'user','content':'Visible request.'}]
        self.assertEqual(counter.count(plain),0)
        history=plain+[{'role':'assistant','content':None,'tool_calls':[call()]},
                       {'role':'tool','tool_call_id':'call1','content':'{"balance":100}'}]
        n=counter.count(history);self.assertGreater(n,0)
        self.assertEqual(counter.count(history+[{'role':'assistant','content':'done','reasoning':'private'*1000}]),
                         counter.count(history+[{'role':'assistant','content':'done'}]))

    def test_06_models_reasoning_cache_and_snapshot(self):
        messages=[{'role':'user','content':'visible text'}]
        for m in CFG['models']:
            body=net.build_request(m,messages,[],CFG)
            self.assertEqual(messages,[{'role':'user','content':'visible text'}])
            if m['alias']=='gpt':
                self.assertEqual(body['model'],'gpt-5.1-2025-11-13');self.assertEqual(body['reasoning_effort'],'none')
                self.assertFalse(body['parallel_tool_calls'])
            else:self.assertFalse(body['provider']['allow_fallbacks'])
            if m['alias']=='haiku55':
                self.assertEqual(body['reasoning'],{'enabled':False});self.assertEqual(body['cache_control'],{'type':'ephemeral'})
            if m['alias']=='qwen':
                self.assertEqual(body['reasoning'],{'enabled':False})
                self.assertEqual(body['messages'][0]['content'],'visible text')
                self.assertEqual(m['cache_mode'],'provider_default_observed_cache')
            if m['alias']=='muse':self.assertEqual(body['reasoning'],{'effort':'low'})
            if m['alias']=='gemini':self.assertEqual(body['reasoning'],{'effort':'minimal'})

    def fake_response(self,m,calls=None):
        return {'id':'test-response','model':m['id'],'provider':m['provider_name'],
                'choices':[{'message':{'role':'assistant','content':'done','tool_calls':calls or []}}],
                'usage':{'prompt_tokens':100,'completion_tokens':3,'total_tokens':103,'cost':0.0001,
                         'prompt_tokens_details':{'cached_tokens':0},'completion_tokens_details':{'reasoning_tokens':0}}}

    def test_07_real_transport_429_saved_response_no_resend(self):
        m=next(m for m in CFG['models'] if m['alias']=='gpt');body=net.build_request(m,[{'role':'user','content':'x'}],[],CFG)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);dump(root/'config.json',CFG);responses=[429,200];sent=[]
            def opener(req,**kw):
                sent.append(json.loads(req.data));status=responses.pop(0)
                if status==429:raise urllib.error.HTTPError('https://api.openai.com',429,'rate',{'Retry-After':'0'},streamio.BytesIO(b'{"error":"rate limit"}'))
                return streamio.BytesIO(json.dumps(self.fake_response(m)).encode())
            with patch.object(net,'HERE',root),patch.dict(os.environ,{'OPENAI_API_KEY':'unit-test-not-a-real-credential'}):
                folder=root/'logical';r,_=net.send(m,body,folder,'test',opener,lambda seconds:None)
                self.assertEqual(len(sent),2)
                net.send(m,body,folder,'test',lambda *a,**k:self.fail('completed response resent'),lambda s:None)
                self.assertEqual(len(sent),2)
                ledger=net.read(root/'results/ledger.json')['requests'];self.assertEqual(len(ledger),2)
                self.assertIsNone(ledger[0]['accounted_cost_usd']);self.assertIsNotNone(ledger[1]['accounted_cost_usd'])
                self.assertTrue((folder/'attempts/00/http_error.json').exists())

    def test_08_ambiguous_inflight_blocks_resend(self):
        m=next(m for m in CFG['models'] if m['alias']=='gpt');body=net.build_request(m,[],[],CFG)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);dump(root/'config.json',CFG);dump(root/'logical/attempts/00/request.json',body)
            with patch.object(net,'HERE',root),self.assertRaisesRegex(net.Pause,'Ambiguous'):
                net.send(m,body,root/'logical','test',lambda *a,**k:self.fail('ambiguous resend'))

    def test_09_real_collector_score_and_terminal_idempotence(self):
        m=next(m for m in CFG['models'] if m['alias']=='gpt')
        item={'run_id':'offline_only','task_id':'multi_turn_base_123','model':'gpt','repeat':1,'environment_seed':42}
        sent=[]
        def sender(model,body,folder,owner):
            sent.append(copy.deepcopy(body));return self.fake_response(model),0.01
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);dump(root/'config.json',CFG)
            with patch.object(c,'HERE',root),patch.object(c.net,'HERE',root):
                c.run_case(item,m,send=sender)
                summary=read(root/'results/runs/offline_only/summary.json')
                # Real official evaluator must reject a no-tool 'done' answer.
                self.assertIs(summary['official_success'],False)
                self.assertEqual(len(sent),len(task(item['task_id'])['question']))
                count=len(sent);c.run_case(item,m,send=sender);self.assertEqual(len(sent),count)
                self.assertNotIn('ground_truth',json.dumps(sent))

    def test_10_context_and_thinking_fail_closed(self):
        m=next(m for m in CFG['models'] if m['alias']=='gpt')
        response=self.fake_response(m);response['usage']['completion_tokens_details']['reasoning_tokens']=1
        with self.assertRaisesRegex(net.Pause,'Thinking-off'):net.validate(m,response)
        m=copy.deepcopy(m);m['context_length']=100
        with self.assertRaisesRegex(net.Pause,'capacity'):net.estimate(m,net.build_request(m,[{'role':'user','content':'long'*1000}],[],CFG))

    def test_11_snapshot_restore_includes_RNG_and_tool_state(self):
        t=task('multi_turn_base_123');env=Environment(t,42);clone=Environment(t,42)
        result=policy.apply_calls(env,[call()]);snap=env.snapshot();clone.restore(snap)
        self.assertEqual(env.snapshot(),clone.snapshot())
        self.assertEqual(policy.apply_calls(env,[call()]),policy.apply_calls(clone,[call()]))
        self.assertIn('random',snap)

    def test_12_current_cap_authorization_and_unknown_not_zero(self):
        self.assertIsNone(CFG['budget']['new_local_cap_usd'])
        m=next(m for m in CFG['models'] if m['alias']=='haiku55')
        r=self.fake_response(m);del r['usage']['cost']
        self.assertIsNone(net.cost_of(m,r)[0])

    def test_13_resume_does_not_reexecute_committed_tools(self):
        m=next(m for m in CFG['models'] if m['alias']=='gpt')
        item={'run_id':'resume_only','task_id':'multi_turn_base_123','model':'gpt','repeat':1,'environment_seed':42}
        requests=[]
        def first(model,body,folder,owner):
            requests.append(body)
            if len(requests)>1:raise net.Pause('simulated pause before second request')
            return self.fake_response(model,[call()]),.01
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);dump(root/'config.json',CFG)
            with patch.object(c,'HERE',root),patch.object(c.net,'HERE',root):
                with self.assertRaises(net.Pause):c.run_case(item,m,send=first)
                checkpoint=read(root/'results/runs/resume_only/progress.json')
                self.assertEqual(len(checkpoint['events']),1)
                with patch.object(c,'apply_calls',wraps=policy.apply_calls) as executed:
                    c.run_case(item,m,send=lambda model,*a:(self.fake_response(model),.01))
                    self.assertTrue(all(not entry.args[1] for entry in executed.call_args_list))
                final=read(root/'results/runs/resume_only/trajectory.json')
                self.assertEqual(final['events'][0],checkpoint['events'][0])

    def test_14_protocol_rejections_are_not_actual_call_numbers(self):
        ev=[{'actual_call_count':1},{'actual_call_count':0},{'actual_call_count':1},
            {'actual_call_count':1},{'actual_call_count':1},{'actual_call_count':1}]
        p=policy.breakpoint(ev,lambda i:{'messages':[{'length':2000+i}]},FakeCounter())
        self.assertEqual(p['request_index'],4);self.assertEqual(p['before_actual_call_number'],4)

    def test_15_reservation_without_request_is_not_paid_twice(self):
        m=next(m for m in CFG['models'] if m['alias']=='gpt');body=net.build_request(m,[],[],CFG)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);dump(root/'config.json',CFG)
            dump(root/'results/ledger.json',{'requests':[{'id':1,'request_path':'logical/attempts/00','accounted_cost_usd':None}]})
            with patch.object(net,'HERE',root),patch.dict(os.environ,{'OPENAI_API_KEY':'unit-test-not-a-real-credential'}),self.assertRaisesRegex(net.Pause,'Reservation persisted'):
                net.send(m,body,root/'logical','test',lambda *a,**k:self.fail('resent'))

    def test_16_Haiku_catalog_canonical_response_is_same_fixed_model(self):
        m=next(m for m in CFG['models'] if m['alias']=='haiku55')
        self.assertEqual(m['canonical_slug'],'anthropic/claude-haiku-5.5-20261007')
        response=self.fake_response(m);response['model']=m['canonical_slug']
        self.assertEqual(net.validate(m,response)['mode'],'off')
        response['model']='anthropic/claude-sonnet-4.5'
        with self.assertRaisesRegex(net.Pause,'model mismatch'):net.validate(m,response)

if __name__=='__main__':unittest.main(verbosity=2)
