"""Affected full chain only. Real saved checkpoint; mock HTTP/evaluator; no network."""
import copy
import json
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import resume_fixed as r

s = r.s
REAL_ROOT = s.ROOT
ITEM = next(i for i in s.read(REAL_ROOT/'plan40.json') if i['run_id']=='c124__identity')
REAL_FOLDER = REAL_ROOT/'results/runs'/ITEM['run_id']
REAL_CP = s.checkpoint(124)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.network = patch.object(socket.socket, 'connect', side_effect=AssertionError('Network forbidden'))
        self.network.start()
        self.temp = tempfile.TemporaryDirectory(prefix='bstat_')
        self.root = Path(self.temp.name)
        self.folder = self.root/'results/runs'/ITEM['run_id']
        self.folder.mkdir(parents=True)
        for name in ('config.json',):
            (self.root/name).write_bytes((REAL_ROOT/name).read_bytes())
        for name in ('progress.json','trajectory.json','official_score.json','initial_memory.json'):
            (self.folder/name).write_bytes((REAL_FOLDER/name).read_bytes())
        s.save(self.root/'plan40.json', [ITEM])
        self.scope = patch.object(s, 'ROOT', self.root)
        self.scope.start()
        self.cp = patch.object(s, 'checkpoint', return_value=REAL_CP)
        self.cp.start()

    def tearDown(self):
        self.cp.stop(); self.scope.stop(); self.temp.cleanup(); self.network.stop()

    def test_legacy_meaning_and_no_mutation(self):
        rows = [{'calls': []}, {'calls':[{'function':{'name':'x'}}], 'outputs':['tool error']}]
        before = copy.deepcopy(rows)
        self.assertEqual([r.protocol_rejected(e) for e in rows], [False,False])
        self.assertTrue(r.protocol_rejected({'protocol_rejected':True, 'calls':[]}))
        self.assertEqual(rows,before)
        for e in ({'calls':[{},{}]}, {}, {'protocol_rejected':'false','calls':[]}):
            with self.assertRaises(s.net.Pause):r.protocol_rejected(e)

    def test_only_one_statistics_expression_changes(self):
        old,new = r.patched_source()
        self.assertEqual(new.replace(r.NEW,r.OLD),old)
        self.assertEqual(old.count(r.OLD),1)

    def test_original_crash_reproduced_without_http_or_tools(self):
        no_send = lambda *a,**k: self.fail('Should not send a request')
        with s.runtime_scope(), patch.object(s.capture,'official_score',return_value={'valid':True}), patch.object(s.capture.Environment,'execute',side_effect=AssertionError('Tool forbidden')):
            with self.assertRaisesRegex(KeyError,'protocol_rejected'):
                s.capture.run_case(ITEM,s.model(),send=no_send)
        self.assertTrue((self.folder/'official_score.json').exists())
        self.assertFalse((self.folder/'summary.json').exists())

    def test_actual_run_case_terminal_and_idempotent(self):
        score = {'valid':True}
        no_send = lambda *a,**k: self.fail('Should not send a request')
        with s.runtime_scope(), patch.object(s.capture,'official_score',return_value=score) as evaluator, patch.object(s.capture.Environment,'execute',side_effect=AssertionError('Tool forbidden')), r.statistics_overlay():
            s.capture.run_case(ITEM,s.model(),send=no_send)
            self.assertEqual(evaluator.call_count,1)
            summary = s.read(self.folder/'summary.json')
            self.assertTrue(summary['official_success'])
            self.assertEqual(summary['protocol_rejection_rounds'],0)
            s.capture.run_case(ITEM,s.model(),send=no_send)
            self.assertEqual(evaluator.call_count,1)

    def test_offline_summary_recovery_success_and_failure_no_reevaluation(self):
        for valid in (True,False):
            s.save(self.folder/'official_score.json',{'valid':valid})
            if (self.folder/'summary.json').exists():(self.folder/'summary.json').unlink()
            names=('progress.json','trajectory.json','official_score.json','initial_memory.json')
            before={name:s.sha(self.folder/name) for name in names}
            with patch.object(s.capture,'official_score',side_effect=AssertionError('No reevaluation')), patch.object(s.net,'send',side_effect=AssertionError('No HTTP')), patch.object(s.capture.Environment,'execute',side_effect=AssertionError('No tools')):
                self.assertEqual(r.repair_saved_scores(),[ITEM['run_id']])
                self.assertEqual(r.repair_saved_scores(),[])
            self.assertEqual(s.read(self.folder/'summary.json')['official_success'],valid)
            self.assertEqual(before,{name:s.sha(self.folder/name) for name in names})

    def test_mismatched_terminal_state_blocks(self):
        state=s.read(self.folder/'progress.json');state['turn']-=1;s.save(self.folder/'progress.json',state)
        with self.assertRaises(s.net.Pause):r.completed_summary(ITEM)
        self.assertFalse((self.folder/'summary.json').exists())

    def test_continuation_to_summary_real_frozen_loop(self):
        # Last user turn with all prefix tools already committed. One mock final
        # response, then a false official grade must remain false.
        state=s.read(self.folder/'progress.json');state['turn']=len(s.task(ITEM['task_id'])['question'])-1
        state['turn_decisions']=0;s.save(self.folder/'progress.json',state)
        before=copy.deepcopy(state['events'])
        response={'id':'OFFLINE_ONLY','choices':[{'message':{'role':'assistant','content':'Finished.'}}]}
        with s.runtime_scope(), patch.object(s.capture,'official_score',return_value={'valid':False}), patch.object(s.capture.Environment,'execute',side_effect=AssertionError('Committed tools must not repeat')), r.statistics_overlay():
            with patch.object(s.net,'send',return_value=(response,0.01)) as send:
                s.capture.run_case(ITEM,s.model(),send=send)
                self.assertEqual(send.call_count,1)
                s.capture.run_case(ITEM,s.model(),send=send)
                self.assertEqual(send.call_count,1)
        summary=s.read(self.folder/'summary.json');after=s.read(self.folder/'trajectory.json')
        self.assertFalse(summary['official_success'])
        self.assertEqual(after['events'][:-1],before)
        self.assertEqual(after['events'][-1]['protocol_rejected'],False)
        self.assertEqual(after['environment'],state['environment'])


if __name__=='__main__':unittest.main(verbosity=2)
