import unittest

import vehicle_experiment
from simulation_isolation import install
from bfcl_eval.eval_checker.multi_turn_eval.func_source_code.posting_api import TwitterAPI

install()


class SimulatorIsolationTests(unittest.TestCase):
    def instance(self):
        item = TwitterAPI()
        item._load_scenario({'authenticated': True})
        return item

    def test_mentions_do_not_leak_into_another_instance_or_post(self):
        first = self.instance()
        tweet = first.post_tweet('first')
        first.mention(tweet['id'], ['unrelated-user'])
        self.assertEqual(first.post_tweet('second')['mentions'], [])
        self.assertEqual(self.instance().post_tweet('another task')['mentions'], [])

    def test_explicit_none_and_explicit_lists_preserve_original_behavior(self):
        item = self.instance()
        self.assertIsNone(item.post_tweet('null', tags=None, mentions=None)['mentions'])
        self.assertEqual(item.post_tweet('explicit', tags=['x'], mentions=['y'])['mentions'], ['y'])


if __name__ == '__main__':
    unittest.main()
