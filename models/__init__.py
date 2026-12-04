"""目的和主要功能：图记忆方法与模型提供方。

适用范围：CS769 正式运行入口调用的组件。
"""
from pathlib import Path
from sys import modules

# Existing cs769.models imports resolve to their single implementation.
for family in ("graph_memory", "providers", "providers/anthropic", "providers/qwen_provider"):
    __path__.append(str(Path(__file__).parent / family))

from . import http_transport as http

modules[f"{__name__}.http"] = http
