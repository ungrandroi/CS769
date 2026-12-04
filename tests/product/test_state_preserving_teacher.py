import json
import unittest
from cs769.tasks.risk_model_training import CONFIG
from cs769.tasks.risk_model_training.state_preserving_teacher import constraints, choose, preserves
from cs769.models.pilot_edits import build_version
from cs769.models.graph_memory.operation_space import enumerate_legal, STOP, check_graph

class StateOracleV2Tests(unittest.TestCase):
    def test_completed_transitions_survive_unrelated_future_and_bulk_is_removed(self):
        history=[{'role':'user','content':'Book then cancel.'}]
        for cid,name,value in [('b','book_flight',{'booking_id':'B42','booking_status':True,'booking_history':['old']*1000}),('c','cancel_booking',{'cancel_status':True}),('f','book_flight',{'booking_status':False,'error':'insufficient funds'})]:
            history += [{'role':'assistant','tool_calls':[{'id':cid,'type':'function','function':{'name':name,'arguments':'{}'}}]}, {'role':'tool','tool_call_id':cid,'content':json.dumps(value)}]
        before=build_version(history,'state',len,user_layout='single_copy_v1')
        config=json.loads(CONFIG.read_text())
        required=constraints(before,[],[],['Send a message.'],config['oracle'])
        after=before
        for _ in range(30):
            action,after=choose(after,enumerate_legal(after,len,config['operations']),required)
            if action['operation']==STOP: break
        else: self.fail('No STOP')
        self.assertTrue(preserves(after,required))
        self.assertLess(after['memory_tokens'],before['memory_tokens'])
        receipts={m['tool_call_id']:json.loads(m['content']) for m in after['history'] if m.get('role')=='tool'}
        self.assertEqual(set(receipts),{'b','c','f'})
        self.assertNotIn('booking_history',receipts['b'])
        self.assertEqual(receipts['b']['booking_id'],'B42')
        self.assertTrue(receipts['c']['cancel_status'])
        self.assertEqual(receipts['f']['error'],'insufficient funds')
        check_graph(after,len)

if __name__=='__main__': unittest.main()
