# 新版固定五题×八组：一键续跑、制图与发布

本目录只包装已冻结的`outputs/bfcl_corrected_final_20261203/stage45.py`。不修改agent、模型、提示、图、删除规则、预算、评分或断点。使用本机原始检查点，不使用Release中的凭证别名副本；不采集600项、不导入旧40组成绩。

固定Long场景123、124、129、135、119，每题Identity、ST/Event/Evidence原图、三图各删除1次、直接摘要各一次。GPT固定gpt-5.1-2025-11-13，OpenAI官方接口，reasoning_effort=none，仅读取当前PowerShell的OPENAI_API_KEY。沿用冻结的无新增本地付费上限政策、平台错误暂停、持久化有限429重试和不盲补模糊请求。正常失败不重跑，已有新版本终态均跳过。

2026-12-04准备时：0/40已评分、0请求；当前Codex进程缺OPENAI_API_KEY，未启动付费。readiness.json为此时快照，不是后续实时状态。

在已经设置密钥的PowerShell中，一次启动全部剩余40组，结束或暂停后自动生成CSV、中文PNG/HTML并推送指定分支：

```powershell
Set-Location 'C:\Users\jiato\Documents\Codex\2026-10-16\appworld-python-windows-wsl-python-train'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\outputs\bfcl_corrected_stage45_delivery_20261204\Run-Corrected40.ps1' -Mode Run -Publish
```

再次运行同一命令即安全续跑剩余项；它调用原冻结`resume --paid`，不会重跑已完成成功/失败组。HTTP认证、配额、持续429、模糊在途请求或编辑失败会按原规则保存暂停，不承诺自动越过阻断。`-ExecutionPolicy Bypass`仅针对启动的这个PowerShell进程，不改系统策略。未设置密钥时不会启动模型请求；不要把密钥写进脚本或Git。

离线预检（含配置哈希、40项一致性、合作式采集锁；密钥只报告是否设置）：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\outputs\bfcl_corrected_stage45_delivery_20261204\Run-Corrected40.ps1' -Mode Preflight
```

只重新生成报告/补推GitHub，不运行模型、不重评分：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File '.\outputs\bfcl_corrected_stage45_delivery_20261204\Run-Corrected40.ps1' -Mode Report -Publish
```

输出目录：`outputs/bfcl_corrected_final_20261203/stage45_rerun/analysis/new40/`。完整40评分后生成`comparison.png`；未完成时生成`comparison_pending.png`并明确标记未运行/暂停/评分异常。`REPORT.html`无在线CDN；`results40.csv`、`methods.csv`、`request_usage.csv`、`verification.json`、`source_hashes.json`保留全部40项。原始日志仍在新批次results目录，报告不含账户凭证、工具参数值或隐藏评分目标。

图沿用旧comparison.png的五场景列、八方法行、通过数、费用堆叠条及平均续跑秒布局。计数改为当前冻结Qwen3.8-27B：Identity为实际非固定可见消息模板，图/摘要为实际记忆正文（包括图说明和可见用户请求）；保留率分母为源工具history模板差分，Identity不强记100%。CSV另外保存全方法统一的非固定消息模板长度。服务端usage单列，缓存是输入子集；未知费用保留，风险预留不算消费。费用为新40组真实usage按冻结价格估算，不是平台账单确认。平均时间含失败，仅统计已有测量并列覆盖率，不能把提前失败当效率。

GitHub发布目标：`jiato/trajectory-data`的`data/trading/final_corrected_20261203/stage45_new40/`。不改main、不强推、不自动合并、不处理其他未提交改动；仓库不干净、认证失败或分支落后会保留本地报告并停止发布。解决Git访问后用Report模式补推，不能因此重新调用API。没有新请求时拒绝发布虚构结果。此Git目录内launcher是源码镜像；执行使用上方原工作区路径。

实验Python与文档Python均复用已有环境。新增离线测试只覆盖报告、费用缺失、已保存响应恢复计价、官方评分一致性及前缀事件剔除，不重复原已通过的冻结执行器审计。
