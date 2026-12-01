import sys
import unittest
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/workflows'))
from export_vehicle_data import actual_calls, boundary, normalized_items
from vehicle_history_counter import normalize


class LengthCounter:
    def count(self, items):
        return items[0]['length']


class VehicleExportTests(unittest.TestCase):
    def state(self, lengths):
        return {'requests': [{'input_items':[{'length':n}], 'input_sha256':f'sha{i}'}
                             for i,n in enumerate(lengths)]}

    def test_exactly_1000_moves_to_real_last_request(self):
        calls = [{'request_index':i} for i in range(5)]
        result = boundary(self.state([0,400,700,1000,1100]), calls, LengthCounter())
        self.assertEqual(result['request_index'],4)
        self.assertEqual(result['before_actual_call_number'],5)
        self.assertEqual(result['remaining_actual_calls'],1)
        self.assertTrue(result['moved_to_last_call_request'])

    def test_shared_last_batch_is_never_split_and_short_prefix_is_retained(self):
        calls = [{'request_index':i} for i in [0,1,2,3,4,5,5,5]]
        result = boundary(self.state([0,100,200,300,400,900]), calls, LengthCounter())
        self.assertEqual(result['request_index'],5)
        self.assertEqual(result['request_number'],6)
        self.assertEqual(result['nominal_before_actual_call_number'],8)
        self.assertEqual(result['before_actual_call_number'],6)
        self.assertEqual(result['remaining_actual_calls'],3)
        self.assertTrue(result['moved_to_last_call_request'])
        self.assertFalse(result['fallback_request_changed'])

    def test_executed_tool_error_counts_but_unexecuted_proposals_do_not(self):
        state = {'tools':[{'type':'function','name':'known'}],
                 'executed_batches':[{'request_index':0,'turn_index':0,'calls':[
                     {'name':'known','id':'a','python_call':'known()','result':'Error during execution: argument'},
                     {'name':'known','id':'b','python_call':None,'result':'Preparation error'},
                     {'name':'unknown','id':'c','python_call':'unknown()','result':'Unknown function'}]}]}
        calls = actual_calls(state)
        self.assertEqual(len(calls),1)
        self.assertEqual(calls[0]['call']['id'],'a')
        self.assertEqual(calls[0]['actual_call_number'],1)

    def test_normalized_view_preserves_visible_text_calls_outputs_and_native_input(self):
        native = [{'role':'user','content':'Do the task'},
                  {'role':'assistant','content':'Checking now','reasoning_details':[{'text':'private'}],
                   'tool_calls':[{'id':'call1','function':{'name':'known','arguments':'{"x":1}'}},
                                 {'id':'call2','function':{'name':'other','arguments':'{}'}}]},
                  {'role':'tool','tool_call_id':'call1','content':'result1'},
                  {'role':'tool','tool_call_id':'call2','content':'result2'}]
        before = deepcopy(native)
        converted = normalized_items(native)
        self.assertEqual(normalize(native),normalize(converted))
        self.assertNotIn('private',str(normalize(native)))
        self.assertEqual(native,before)
        self.assertEqual([x['call_id'] for x in converted if x.get('type')=='function_call'],['call1','call2'])


if __name__ == '__main__':
    unittest.main()
