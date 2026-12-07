"""Corrected source selection must distinguish proposals from actual execution."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts/workflows'))
from export_trading_corrected_data import actual_count, choose_representatives
from export_trading_data import boundary
from trajectory_inventory import merge_representative


class Counter:
    def count(self, messages): return messages


class CorrectedSelectionTests(unittest.TestCase):
    def test_rejected_batch_is_not_two_executed_calls(self):
        self.assertEqual(actual_count({'calls':[{},{}],'actual_call_count':0,'protocol_rejected':True}),0)

    def test_rejected_execution_claim_is_invalid(self):
        with self.assertRaises(AssertionError):
            actual_count({'calls':[{}],'actual_call_count':1,'protocol_rejected':True})

    def test_unrejected_multicall_is_not_corrected_single_tool(self):
        with self.assertRaises(AssertionError): actual_count({'calls':[{},{}],'actual_call_count':2})

    def test_ranking_does_not_prefer_success_and_filters_short_prefix(self):
        base=dict(model_key='haiku55',task_id='x',actual_tool_calls=6)
        rows=[dict(base,repeat=1,tool_history_tokens=4000,official_passed=True,eligible=False),
              dict(base,repeat=2,tool_history_tokens=2000,official_passed=True,eligible=True),
              dict(base,repeat=3,tool_history_tokens=2500,official_passed=False,eligible=True)]
        winners,_=choose_representatives(rows)
        self.assertEqual(winners[0]['repeat'],3)

    def test_tie_breaks_by_calls_then_repeat(self):
        rows=[dict(model_key='qwen',task_id='x',repeat=i,tool_history_tokens=2000,actual_tool_calls=n,eligible=True)
              for i,n in [(1,5),(2,6),(3,6)]]
        self.assertEqual(choose_representatives(rows)[0][0]['repeat'],2)

    def test_boundary_uses_executed_calls_not_last_rejected_request(self):
        calls=[{'request_index':1},{'request_index':3}]
        requests=[{'messages':x} for x in [0,1000,1100,1200,1500]]
        cp=boundary(calls,requests,Counter())
        self.assertEqual(cp['request_index'],3)
        self.assertEqual(cp['remaining_actual_calls'],1)

    def test_corrected_replaces_same_key_without_duplicate_count(self):
        key=('bfcl','qwen','task')
        old={'file':'data/trading/BFCL/task.json'}
        new={'file':'data/trading_corrected_v2/BFCL/task.json'}
        selected={key:old}
        self.assertEqual(merge_representative(selected,key,new),old)
        self.assertEqual(len(selected),1)
        self.assertEqual(selected[key],new)

    def test_haiku_does_not_replace_sonnet(self):
        selected={('bfcl','claude','task'):{'file':'data/trading/BFCL/sonnet.json'}}
        merge_representative(selected,('bfcl','haiku55','task'),{'file':'data/trading_corrected_v2/BFCL/haiku.json'})
        self.assertEqual(len(selected),2)

    def test_other_duplicate_is_rejected(self):
        key=('bfcl','qwen','task');row={'file':'data/travel/BFCL/task.json'}
        with self.assertRaises(ValueError):merge_representative({key:row},key,row)


if __name__=='__main__':unittest.main()
