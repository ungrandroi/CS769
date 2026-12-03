"""One-time source/config freeze; cannot silently refreeze changed code."""
import importlib.metadata, json
from bootstrap import *

def main():
    if (HERE/'freeze.json').exists():raise RuntimeError('Already frozen; create another revision for changes')
    names=[p.name for p in HERE.glob('*.py')]+['config.json','selection.json','plan.json','counter_source.json',
        'tokenizer/provenance.json','tokenizer/tokenizer.json','tokenizer/tokenizer_config.json','tokenizer/chat_template.jinja']
    deps=['bfcl_trading_remaining540_v10/common.py','bfcl_trading_remaining540_v10/repair.py',
          'bfcl_trading_dual_v11/atomic_io.py','bfcl_trading_v1/upstream_pins.json']
    paths=['outputs/'+p for p in deps]
    # Hash only the actual pinned upstream graph/runtime source, not results.
    for folder in ('bfcl_trading_v1/vendor/main/scripts/core','bfcl_trading_v1/vendor/ruqi/src'):
        for p in (HERE.parent/folder).rglob('*.py'):paths.append(p.relative_to(PROJECT).as_posix())
    versions={n:importlib.metadata.version(n) for n in ('tokenizers','Jinja2')}
    dump(HERE/'freeze.json',{'version':read(HERE/'config.json')['version'],'files':{p:filehash(HERE/p) for p in names},
                            'dependencies':{p:filehash(PROJECT/p) for p in paths},'runtime_versions':versions,
                            'paid_validation':'not_run','budget_cap_usd':None})
    print('Source/config/tokenizer/dependencies frozen')

if __name__=='__main__':main()
