# 当前修正版：600项完整官方评分

600/600有效评分，411成功、189失败；233项重新采集、367项兼容历史复用，失败未挑选重跑。9项原set序列化异常离线补评为失败，原件不覆盖。当前权威清单为formal600_corrected.csv（包内索引按两个新ZIP合并后的根目录解析，不按Git目录解析）。

五模型成功数：Muse104、Qwen85、GPT70、Gemini91、Haiku61（各120）。旧600为445成功，其中Claude为Sonnet4.5，不能当作同模型控制实验。五张统一Qwen工具history直方图/CDF见figures/；每版本n=60=20场景×3重复，不是60个独立场景。

200候选中84个有效断点、84个恢复验证、252图（243验证复用、9新建）；团队75条标准records选齐，每模型15条、全部Long Context。完整selected/BFCL/...、工具状态/RNG、三图、渲染请求及源码在新Handoff ZIP，600条脱敏轨迹及6465份实际请求/响应在新FullTrajectories ZIP。原始逐字节日志未公开，来源/分享副本分别有SHA。

费用：本轮已知下界$5.166424920；账本601另有未知费用，预留$0.0769735非消费。OpenRouter返回cost与OpenAI usage估价分列；历史费用不混入本轮。新40组尚未运行，旧40组全部保留为历史结果，不能套到新图。准确40项见stage45_compatibility40.csv；原工作区可执行命令见POWERSHELL_COMMANDS.txt。

source/是本轮离线核算/独立新续跑入口源码；其运行依赖原工作区目录和既有BFCL安装，并非独立单文件软件包。固定上游源码和计数器随新交接包提供；不修改上游visualization/或其他人的数据。HTML可直接下载到本地打开，无在线CDN。旧Release和fivecases40/不改。

下载、大小与SHA见../ARTIFACTS.json；实际发布状态见DELIVERY.json，未发布的链接不得当作已可用。数据包中的完整轨迹、最终分数、环境状态和未来记录不得送入压缩器，只有所选checkpoint的可见request才是输入。
