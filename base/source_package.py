"""目的和主要功能：将签出中的实现加载为公开的 cs769 包。

适用范围：无需安装即可从签出调用的脚本。独立安装由打包映射提供同一包名。
"""

import sys
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path


def load_checkout():
    if "cs769" in sys.modules:
        return
    entry = Path(__file__).resolve().parent / "research_runtime" / "__init__.py"
    spec = spec_from_file_location("cs769", entry)
    module = module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(spec.name, None)
        raise
