# 历史事件统计兼容修复 r1（2026-12-04）

只修改运行时 `collector.run_case` 汇总表达式：历史缺少 `protocol_rejected` 时，只有 `calls` 为列表且长度不超过1才判为没有整批协议拒绝。多工具且无标记、字段类型不合法均停止，不猜测。工具调用报错与整批协议拒绝不同。

原 `collector.py`、stage45控制器、config、freeze、模型、thinking、提示、权限、单工具协议、预算、删除/摘要规则及官方评分均不改。独立兼容层固定原源码SHA，并验证只替换一个统计表达式；不修改原事件。所有8组共享该层。

场景124 Identity的4个旧前缀事件缺字段，调用数为1、1、0、1，来自只允许单工具的历史导入。4个续段事件已有false。原官方评分已落盘且valid=true，3个用户轮已结束；原错误发生在评分之后、summary之前。通过进度/轨迹核心状态与首个续段的共同断点校验后，直接复用已保存评分补summary，不重新评分或执行工具/API。保留全部费用。

`inspect`/`repair` 为离线；`resume --paid`先补汇总，再调用原冻结循环跳过所有已有summary（包括失败）。调用同一父batch.lock，外层同一launcher.lock。没有密钥时明确暂停；不去其他位置寻找密钥。模糊请求的原停止规则不变。

在已设置OPENAI_API_KEY的PowerShell执行：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File 'C:\Users\jiato\Documents\Codex\2026-10-16\appworld-python-windows-wsl-python-train\outputs\bfcl_corrected_stage45_delivery_20261204\recovery_protocol_stats_r1\Resume-Corrected40.ps1' -Mode Run -Publish
```

同命令安全续跑；`-Mode Preflight`仅检查，`-Mode Report -Publish`仅重生/发布报告，不调用模型。不要再使用旧Run-Corrected40.ps1付费续跑。

完成或暂停自动生成原报告目录 `outputs/bfcl_corrected_final_20261203/stage45_rerun/analysis/new40/` 的CSV、中文HTML及PNG；40项齐全生成comparison.png，未齐全为comparison_pending.png。由原发布器push到jiato/trajectory-data，不改main/不强推；若Git推送失败，本地数据保留，解决Git后仅Report补推，不重跑模型。

测试仅在临时副本中模拟HTTP/评分，无网络；真实9项得分、请求响应、工具检查点、账本均用SHA验证不变。测试通过不能代替剩余31组真实运行。
