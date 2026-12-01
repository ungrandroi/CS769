"""Runtime-only fix for BFCL TwitterAPI's shared mutable optional arguments.

The upstream source and its public function schemas remain unchanged. Explicit
values (including None) are preserved; omitted optional lists get a new list on
each call, as documented by the benchmark's empty-list defaults.
"""

from functools import wraps
from copy import deepcopy
import json


def install():
    from bfcl_eval.eval_checker.multi_turn_eval.func_source_code.posting_api import TwitterAPI
    original = TwitterAPI.post_tweet
    if getattr(original, '_isolated_bfcl_defaults', False):
        return
    missing = object()

    @wraps(original)
    def isolated_post(self, content, tags=missing, mentions=missing):
        return original(self, content,
                        [] if tags is missing else tags,
                        [] if mentions is missing else mentions)

    isolated_post._isolated_bfcl_defaults = True
    TwitterAPI.post_tweet = isolated_post


def install_runtime(experiment):
    """Restore original dataset dictionary order lost in sorted-key checkpoints.

    MessageAPI.list_users returns insertion order. The frozen entry, whose hash
    is checked below, is the authority for initial simulator configuration.
    This preserves recorded tool text rather than normalizing model feedback.
    """
    install()
    manifest = json.loads((experiment.BASELINE / 'manifest.json').read_text())
    entries = {entry['id']: entry for entry in experiment.trajectory.load_selected_entries(
        manifest['training_scenario_ids'])}
    original = experiment.trajectory.execute_multi_turn_func_call
    if getattr(original, '_frozen_config_order', False):
        return

    @wraps(original)
    def execute(func_call_list, initial_config, involved_classes, model_name,
                test_entry_id, long_context=False, is_evaL_run=False):
        entry = entries.get(test_entry_id)
        if entry is not None:
            frozen_config = entry.get('initial_config', {})
            if experiment.common.sha256_json(initial_config) != experiment.common.sha256_json(frozen_config):
                raise RuntimeError('Simulator initial configuration differs from frozen dataset')
            initial_config = deepcopy(frozen_config)
        return original(func_call_list, initial_config, involved_classes, model_name,
                        test_entry_id, long_context=long_context, is_evaL_run=is_evaL_run)

    execute._frozen_config_order = True
    experiment.trajectory.execute_multi_turn_func_call = execute
    experiment.graphs.execute_multi_turn_func_call = execute
