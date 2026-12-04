"""Incremental no-network checks; mock replay results never count as trials."""
import contextlib,copy,io,os,shutil,socket,tempfile,unittest
from unittest.mock import patch
from shared import *
import stage45 as s
socket.socket.connect=lambda *a,**k:(_ for _ in ()).throw(RuntimeError('Offline tests: network disabled'))

class Tests(unittest.TestCase):
    def test_unique_600_and_9_real_supplemented_failures(self):
        rr=rows(OUT/'formal600_corrected.csv');self.assertEqual(len(rr),600);self.assertEqual(len({r['run_id'] for r in rr}),600)
        self.assertEqual(sum(r['official_success']=='True' for r in rr),411)
        supplements=rows(OUT/'supplemental9.csv');self.assertEqual(len(supplements),9)
        self.assertTrue(all(r['official_success']=='False' and r['model_rerun']=='False' for r in supplements))

    def test_all_reference_paths_and_limits(self):
        rr=rows(OUT/'references200.csv');graphs=rows(OUT/'graph_manifest.csv')
        self.assertEqual(len(rr),200);self.assertEqual(len(graphs),252)
        self.assertEqual(sum(r['status']=='validated' for r in rr),84)
        for r in rr:
            if r['status']!='validated':continue
            cp=read(OUT/r['checkpoint_path']);self.assertGreater(int(r['checkpoint_tool_history_tokens']),1200)
            self.assertEqual(cp['environment'],read(OUT/r['checkpoint_path'])['environment'])
        self.assertEqual(sum(int(r['selected']) for r in rows(OUT/'reference_quota.csv')),75)

    def test_old40_not_imported_and_new_plan_fixed(self):
        rr=rows(OUT/'stage45_compatibility40.csv');self.assertEqual(len(rr),40)
        self.assertTrue(all(r['compatible']=='False' for r in rr))
        plan=read(s.ROOT/'plan40.json');self.assertEqual(len({r['run_id'] for r in plan}),40)
        self.assertEqual({r['scene'] for r in plan},{123,124,129,135,119})
        self.assertTrue(all(r['model']=='gpt' for r in plan));self.assertFalse(config_value('old40_results_imported'))

    def test_actual_editor_and_executor_input_contract(self):
        for scene in s.SCENES:
            if s.case(scene)['readiness']!='ready':continue
            cp=s.checkpoint(scene);tools=cp['request']['tools']
            original_users=[m for m in cp['request']['messages'] if m['role']=='user']
            for method in ('st','event','evidence'):
                q=s.editor_body(scene,method);self.assertEqual(q['model'],'gpt-5.1-2025-11-13')
                self.assertEqual(q['reasoning_effort'],'none');self.assertNotIn('tools',q)
                payload=json.loads(q['messages'][1]['content'])
                self.assertEqual(payload['visible_history'],cp['request']['messages'])
                if method=='evidence':self.assertNotIn('payload_layer',payload['current_graph'])
                options=read(s.ROOT/'cases'/str(scene)/'legal_operations.json')[method]
                self.assertTrue(options)
                retained=s.delete_batch(cp['request']['messages'],options[0])
                self.assertEqual([m for m in retained if m['role']=='user'],original_users)

    def test_full_8arm_reference_replay_offline_only(self):
        ready=next(scene for scene in s.SCENES if s.case(scene)['readiness']=='ready')
        realroot=s.ROOT;meta=s.case(ready);cp=s.checkpoint(ready)
        original_item=next(i for i in read(CAPTURE/'plan.json') if i['run_id']==meta['new_reference_run_id'])
        source=capture.load_legacy(original_item)[0] if original_item['action']!='rerun' else read(CAPTURE/'results/runs'/original_item['run_id']/'trajectory.json')
        suffix=source['events'][cp['request_index_0based']:]
        short=PROJECT.parents[1]/'_bfcl_delivery_tests';short.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=short) as temp:
            root=Path(temp);assert root.resolve().is_relative_to(short.resolve())
            shutil.copyfile(realroot/'config.json',root/'config.json')
            plan=[i for i in read(realroot/'plan40.json') if i['scene']==ready]
            save(root/'plan40.json',plan);shutil.copytree(realroot/'cases'/str(ready),root/'cases'/str(ready))
            counters=collections.defaultdict(int);first={};sent=[]
            def fake_send(m,q,path,owner,*args,**kwargs):
                sent.append((owner,copy.deepcopy(q)))
                if ':editor:' in owner:
                    method=owner.rsplit(':',1)[1];option=read(root/'cases'/str(ready)/'legal_operations.json')[method][0]
                    content=json.dumps({'operation':'delete_exchange_batch','target_id':option['target_id'],'reason':'offline fixture, not a model decision'})
                    return {'id':'offline-editor','choices':[{'message':{'role':'assistant','content':content}}]},.001
                if owner.endswith(':summary_editor'):
                    return {'id':'offline-summary','choices':[{'message':{'role':'assistant','content':'Offline summary fixture; not used in production.'}}]},.001
                index=counters[owner];counters[owner]+=1
                first.setdefault(owner,copy.deepcopy(q['messages']))
                return copy.deepcopy(suffix[index]['response']),.001
            with patch.object(s,'ROOT',root),patch.object(s,'integrity',lambda:None),patch.dict(os.environ,{'OPENAI_API_KEY':'offline-fixture-not-a-real-key'}),patch.object(s.net,'send',side_effect=fake_send):
                with s.runtime_scope():s.run()
                for item in plan:
                    grade=read(root/'results/runs'/item['run_id']/'summary.json')
                    self.assertIs(grade['official_success'],True)
                    if item['group']!='identity':self.assertNotEqual(first[item['run_id']],cp['request']['messages'])
                count=len(sent)
                with s.runtime_scope():s.run()
                self.assertEqual(len(sent),count)
            self.assertTrue(all('ground_truth' not in json.dumps(q) for _,q in sent))

def config_value(k):return read(s.ROOT/'config.json')[k]
import collections
if __name__=='__main__':unittest.main(verbosity=2)
