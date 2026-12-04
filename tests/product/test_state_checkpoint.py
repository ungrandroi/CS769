from copy import deepcopy
import json
import unittest
from cs769.models.pilot_edits import build_version
from cs769.tasks.risk_model_training.state_checkpoint import checkpoint,validate_checkpoint,enumerate_operations,CHECKPOINT
from cs769.tasks.risk_model_training.state_checkpoint_evaluation import retains_required
from cs769.models.graph_memory.operation_space import STOP
from cs769.tasks.risk_model_training import CONFIG

class StateCheckpointTests(unittest.TestCase):
    def test_booking_cancellation_budget_and_failed_attempt_are_observed_state(self):
        history=[{'role':'user','content':'Book then cancel and send a message.'}]
        for cid,name,args,result in [
            ('a','set_budget_limit',{'access_token':'a','budget_limit':1000},{'budget_limit':1000}),
            ('b','book_flight',{'access_token':'a','card_id':'C1','travel_from':'JFK','travel_to':'LAX'}, {'booking_id':'B42','booking_status':True}),
            ('c','cancel_booking',{'booking_id':'B42'},{'cancel_status':True}),
            ('d','book_flight',{'travel_from':'LAX','travel_to':'JFK'},{'booking_status':False,'error':'No route'})]:
            history += [{'role':'assistant','tool_calls':[{'id':cid,'type':'function','function':{'name':name,'arguments':json.dumps(args)}}]}, {'role':'tool','tool_call_id':cid,'content':json.dumps(result)}]
        version=build_version(history,'state',len,user_layout='single_copy_v1')
        frozen=deepcopy(version);after=checkpoint(version,len)
        self.assertEqual(version,frozen)
        self.assertTrue(validate_checkpoint(version,after,len))
        state=after['graph']['state_nodes']['s0']['domain_state']
        self.assertEqual(state['entities']['TravelAPI:booking:B42']['fields']['status'],'cancelled')
        self.assertEqual(state['entities']['TravelAPI:budget:current']['fields']['budget_limit'],1000)
        self.assertEqual(state['observations'][0]['result']['error'],'No route')
        self.assertTrue(retains_required(after,[{'call_id':'b','field':'booking_id','value':'B42'}]))
        self.assertFalse(retains_required(after,[{'call_id':'b','field':'booking_id','value':'UNOBSERVED'}]))
        self.assertEqual(after['seen_user_requests'],version['seen_user_requests'])
        self.assertLess(after['memory_tokens'],version['memory_tokens'])
        options=json.loads(CONFIG.read_text())['operations']
        self.assertIn(CHECKPOINT,[a['operation'] for a,_ in enumerate_operations(version,len,options)])
        self.assertEqual([a['operation'] for a,_ in enumerate_operations(after,len,options)],[STOP])
        tampered=deepcopy(after)
        tampered['graph']['state_nodes']['s0']['domain_state']['entities']['TravelAPI:booking:B42']['fields']['status']='booked'
        with self.assertRaises(ValueError):validate_checkpoint(version,tampered,len)

if __name__=='__main__':unittest.main()
