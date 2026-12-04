"""目的和主要功能：科研计算与结果分析。

适用范围：CS769 正式运行入口调用的组件。
"""

from sys import modules
from . import function_calling as bfcl

modules[f"{__name__}.bfcl"] = bfcl
