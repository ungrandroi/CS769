"""目的和主要功能：BFCL 输入与划分。

适用范围：CS769 正式运行入口调用的组件。
"""

from sys import modules
from . import function_calling as bfcl

modules[f"{__name__}.bfcl"] = bfcl
