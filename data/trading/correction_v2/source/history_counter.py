"""Same HF Qwen/template delta definition as the team's vehicle exporter.

    tools=[] in BOTH renders, exactly as vehicle_history_counter.Counter.
    Fixed definitions are not counted. Private reasoning is never measured.
    HF/official-template equality to an external GGUF is NOT asserted.
"""
import sys, importlib.util
from pathlib import Path
from bootstrap import HERE, PROJECT, read, filehash

SOURCE = PROJECT.parents[1] / 'CS769-upload/scripts/workflows/vehicle_history_counter.py'
def make_counter():
    manifest = read(HERE/'tokenizer/provenance.json')
    for name in ('tokenizer.json', 'tokenizer_config.json', 'chat_template.jinja'):
        if filehash(HERE/'tokenizer'/name) != manifest['files'][name]['sha256']:
            raise RuntimeError('Pinned Qwen tokenizer SHA mismatch: '+name)
    source = HERE/'vendor_vehicle_history_counter.py'
    spec = importlib.util.spec_from_file_location('pinned_team_qwen_counter', source)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module.Counter(HERE/'tokenizer')

