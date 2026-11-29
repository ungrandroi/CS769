import json
import unittest

from core.compact_graph_view import unpack_graph
from core.compaction_graphs import build_compaction_graphs


class CompactionGraphTests(unittest.TestCase):
    def test_same_prefix_in_all_three_views(self):
        history = [
            {"role": "user", "content": "List the files."},
            {"type": "function_call", "name": "ls", "arguments": "{}",
             "call_id": "call1"},
            {"type": "function_call_output", "call_id": "call1",
             "output": '{ "files": ["report.txt"] }'},
            {"role": "user", "content": "Which file did you find?"},
        ]
        results = build_compaction_graphs(history)
        self.assertEqual(set(results), {"state", "event", "evidence"})
        for method, (graph, payload) in results.items():
            with self.subTest(method=method):
                decoded = unpack_graph(json.loads(json.dumps(payload["graph"])))
                self.assertEqual(decoded, graph)
                if "current_request_id" in payload:
                    goal = decoded["nodes"][payload["current_request_id"]]["data"]["content"]
                else:
                    goal = payload["user_requests"][payload["current_request_index"]]
                self.assertEqual(goal, history[-1]["content"])

    def test_unanswered_call_at_boundary(self):
        with self.assertRaisesRegex(ValueError, "matching returns"):
            build_compaction_graphs([
                {"role": "user", "content": "List the files."},
                {"type": "function_call", "name": "ls", "arguments": "{}", "call_id": "pending"},
            ])
