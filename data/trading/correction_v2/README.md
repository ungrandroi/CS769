# BFCL证券交易修正状态

旧ZIP、600项官方评分、旧200断点/600图及40组小试全部保留。旧结果是历史实验，不是新规范产物。

- 当前版本：bfcl-trading-corrected-v2-r2-20261203；离线16项回归通过，真实长前缀恢复与三图集成通过。
- 预定600项：复用367项（含失败），待付费重跑233项；新付费请求0。
- 重跑分布：qwen 20、gpt 64、gemini 29、haiku55 120。
- 旧200断点重新Qwen计数：>1200为99，≤1200为101；不能再把旧断点一概称为合格。
- 已离线重建有效新断点：41；其余可能等待新三次重复或不合格，见完整状态。
- 代码修正/冻结及离线验证已完成；付费纠正采集尚未完成。当前Codex进程两个key均未设置，已实际验证run --paid在发送前以退出码2停止。
- 原Sonnet120项全改用Haiku5.5重新采集，绝不重命名旧分数；旧符合新规则的单工具结果有明确来源后复用。
- 预算：用户2026-12-03授权本轮不设新增本地上限；平台配额/余额限制仍有效；未知费用独立保留。
- 本次只纠正本项目BFCL证券交易数据；不宣称队友125条跨BFCL/AppWorld选中轨迹已经全部完成。

参见[PROTOCOL.md](PROTOCOL.md)、[MODEL_SUPPORT.md](MODEL_SUPPORT.md)、[rerun_manifest.csv](rerun_manifest.csv)、[PowerShell命令](POWERSHELL_COMMANDS.txt)。

## 尚未完成与不能复用的部分

预定重跑数量不是实际调用数量，实际以逐项清单和账本为准。原始长短历史不足不强行造长。新采集完成后references命令重新确定代表、验证断点并生成三图；仍不合格者单列，不为凑数择优重复运行。
旧40组续段保留原实验结论和费用，但无法直接算作新断点成绩；本轮未自动启动第四/五步。

## 复现条件

本目录源码是现有项目的独立overlay，不是可脱离BFCL模拟器的单文件安装包。将source中的代码放回outputs/bfcl_trading_corrected_v2，保留原BFCL vendor/common/repair和旧真实请求；依赖路径与hash见freeze.json。Qwen tokenizer不提交Git，请按tokenizer_provenance.json固定revision下载3个文件并校验SHA，tokenizers==0.23.3、Jinja2==3.1.6安装到独立runtime_packages，不改旧环境。
本地plan.json保留旧来源与评分行；公开清单只含必要相对路径、task/model/repeat/action/reasons，不含凭证或隐藏评分内容。
