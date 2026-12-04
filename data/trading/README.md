# Jiato：BFCL证券交易历史实验材料

<!-- correction-status-start -->
> **2026-12-03最终修正版已完成离线验收**：600/600官方评分，411成功、189失败；233项重采、367项兼容复用。缺的9项均已离线补评为失败，原始异常保留。团队75条（每模型15，全部Long）已按固定Qwen/单工具/严格断点>1200规则选齐，84个合格断点恢复通过、252份三图。**当前报告与新交接包见[final_corrected_20261203](final_corrected_20261203/README.md)及[ARTIFACTS.json](ARTIFACTS.json)**。下方2026-12-01两包、旧Sonnet及旧40组仅为历史材料，不是新版结果。
<!-- correction-status-end -->


本目录发布证券交易领域已有结果，与data/中原125条、travel/和vehicle/分开保存；未修改任何现有题单、成绩或方法。

## 当前实际包含

- fivecases40/：固定GPT Long场景123、124、129、135、119的8组单次续跑，40/40官方评分，34成功、6失败；HTML、图、完整结果CSV、费用/用量和失败分析。原123不重跑，新4题费用3.428387750USD，五题总4.268406750USD，按实际usage及冻结价计价，非平台账单。
- handoff/：此前600项Identity、200参考/断点和600图的交付清单及脱敏核验记录。完整轨迹、请求及恢复状态不在本Git目录内，见下方两个大包。
- [ARTIFACTS.json](ARTIFACTS.json)：两个已发布数据包的直接下载链接、精确字节大小与SHA-256；[核验记录](handoff/RELEASE_VERIFICATION.json)。

## 完整历史数据包（已发布）

[GitHub Release：jiato-trading-data-20261201](https://github.com/ungrandroi/CS769/releases/tag/jiato-trading-data-20261201)

| 数据包 | 下载 | 大小 | 内容 |
|---|---|---:|---|
| BFCL_Trading_Stages123_Handoff.zip | [下载前三步交接包](https://github.com/ungrandroi/CS769/releases/download/jiato-trading-data-20261201/BFCL_Trading_Stages123_Handoff.zip) | 177,056,147字节（约168.85 MiB） | 200参考/断点及恢复、600图与渲染请求、600项合并官方评分、实际请求/响应脱敏副本、固定源码与复现说明 |
| BFCL_Trading_FullTrajectories_SANITIZED.zip | [下载600条完整脱敏轨迹](https://github.com/ungrandroi/CS769/releases/download/jiato-trading-data-20261201/BFCL_Trading_FullTrajectories_SANITIZED.zip) | 225,494,956字节（约215.05 MiB） | 600条完整结构的脱敏轨迹副本 |

SHA-256（2026-12-01已核对GitHub发布摘要、本地ZIP实际哈希和原清单一致）：

```text
9d054aedc556f311d375548610727a4c9f809a44390fcfb61bd61efb223c531e  BFCL_Trading_Stages123_Handoff.zip
c15096dfb580a7f363f0d1d742d83aa52fc1a3509db11ba89be971c336c98c87  BFCL_Trading_FullTrajectories_SANITIZED.zip
```

下载Release的Assets列表中这两个具名ZIP；GitHub自动生成的Source code (zip/tar.gz)是标签对应的仓库源码快照，不是上述数据包。ZIP作为Release附件分发，未加入Git历史，原始数据不变。可用PowerShell的`Get-FileHash -Algorithm SHA256 <文件路径>`校验下载文件。

两包可解压到同一短目录，先阅读交接包内README.md；索引按包根目录的相对路径解析。主包可校验、恢复和构图，完整轨迹包用于查阅完整轨迹。两包不含API key、环境变量、真实认证日志、虚拟环境或隐藏GT。使用真实request.json，不能依赖旧轨迹内曾有共享引用问题的request快照。环境状态只供恢复，不能送给agent/压缩器；不得把断点后记录送入断点请求。它们是可复用的脱敏传输副本，不是逐字节原始日志。

## 与trajectory-selection规范的关系

旧交付当时允许Claude Sonnet4.5替代Haiku5.5，旧claude身份保留。2026-12-03用户要求修正采集统一使用Haiku5.5，原Sonnet120项重新采集，不通过映射旧成绩冒充Haiku；实际状态见上方修正登记。

当前是历史证券交易材料，不声称已完成新版MD的选中轨迹交付：旧参考选择优先成功，旧断点按完整输入8192及倒数第三工具调用回退，本地代理主要为o200k_base，执行器允许完整多工具批次。这些与统一Qwen tokenizer、按长度排序选择、倒数第二/最后调用前断点及单工具收集要求不同。需要进一步离线导出/核验，不能通过改文件名或拆分已执行批次伪造一致性。不补跑、不自动调用API。

旧包不含新版标准JSON；当前新交接包另有75条BFCL标准records（每模型15条），不含新的AppWorld轨迹，不改写其他领域data/index.csv。详见上方最终修正版入口。

## 查看

打开fivecases40/REPORT.html，可离线查看全部40组、6个失败的逐步证据、token/保留率、编辑与续跑费用及耗时。每题每组仅一次；保留率不匹配，不能据此认定方法稳定优越。完整构图/评分/端到端时间未完整记录。


## 当前修正版下载（2026-12-03）

[新版Release](https://github.com/ungrandroi/CS769/releases/tag/jiato-trading-corrected-v2-20261203)：600项完整评分/75条选中记录/84个恢复点/252份图见Handoff包；600条脱敏轨迹与6465份真实请求/响应见FullTrajectories包。两包名称、精确大小与SHA均已核对公开发布摘要及HTTP下载长度，见ARTIFACTS.json。旧20261201两包保持原样，不作为本次修正版结果。
