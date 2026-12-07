# 长工具历史轨迹的筛选、压缩点与命名

2026-12-02 更新：最后一次实际调用的模型请求之前，工具历史仍 ≤1,000 tokens 的轨迹淘汰。对已保存的文件系统、AppWorld、旅行及车辆代表轨迹统一过滤，259 条中保留 250 条，淘汰 9 条；这部分不重新选择其它重复或补齐配额。另从 Jiatong 的 600 次证券交易运行中，先按新规则过滤每次重复，再按长度、调用数、重复编号排序，新增 **86 条**代表轨迹。该历史快照合计 **336 条**，机械拆分副本不重复计数。[当前索引与统计](../data/current-selection/README.md)、[原批次淘汰明细](../data/current-selection/excluded.csv)、[证券交易筛选说明](../data/trading/SELECTED.md)。原始轨迹、来源索引与旧筛选记录作为历史档案保留。

2026-12-07 修正版整合：重新检查 Jiatong 12 月 3 日修正版的全部 600 次运行，按我们的规则筛出 **84 条**（全为 Long Context）。其中 67 个模型／题目／条件与旧 Trading 索引重叠，在当前索引中优先采用合格修正版；另外新增 **17 条 Haiku 5.5**。合并后为 **353 条**，Trading 共 103 条。旧文件和此前 336 条索引均保留为历史快照，重叠轨迹不重复计数。修正版与旧批次分别做三选一，不把两批混成六选一。仅旧版合格的 19 条仍保留：17 条 Sonnet、Gemini Base 138、GPT-5.1 Long Context 104，并保持旧来源标识。见 [修正版说明](../data/trading_corrected_v2/README.md)、[替换明细](../data/current-selection/superseded.csv)。被协议拒绝的多调用响应及反馈保留在历史中，但实际调用数记 0。

最初一批为五个执行模型各准备 15 条 BFCL 轨迹和 10 条 AppWorld 轨迹，共 125 条。每个模型可以选择不同题目。同一模型的一个题目及条件只入选一次，BFCL 的 Base 和 Long Context 分别计为一个用例。下面的 125 条表格与发布核对结果描述该历史批次，最新入选集合以上述当前索引为准。

当前结果保存在 [data/index.csv](../data/index.csv)，全部候选重复及成绩保存在 [data/all-runs.csv](../data/all-runs.csv)。本地采集与筛选入口为 `scripts/workflows/trajectory_selection.py`。

2026-11-30 已完成补齐。在原有 750 次候选运行基础上新增 117 次，包含 37 个 BFCL 模型与题目组合、2 个 AppWorld 模型与题目组合，每组均完成三次重复。新增 BFCL 覆盖 18 个文件系统场景的 Long Context，新增 AppWorld 为开发题 `50e1ac9_1`。

| 模型 | BFCL Base | BFCL Long Context | BFCL 合计 | AppWorld |
|---|---:|---:|---:|---:|
| Qwen 27B | 1 | 14 | 15 | 10 |
| Muse 30B | 1 | 14 | 15 | 10 |
| GPT-5.1 | 0 | 15 | 15 | 10 |
| Gemini 3 Flash Preview | 0 | 15 | 15 | 10 |
| Haiku 5.5 | 0 | 15 | 15 | 10 |
| 合计 | 2 | 73 | 75 | 50 |

历史批次中 117 条选择倒数第二次调用前，8 条移动到最后一次调用前。其中 4 条移动后仍 ≤1,000 tokens，当时保留，现已按新规则从当前集合排除。AppWorld 入选记录中 6 条达到步数上限，其余 44 条由模型提交结束。所有 125 个原始文件已核对来源哈希、三次重复、筛选顺序、工具调用与返回配对、压缩点长度、剩余调用数及唯一文件名。[历史核对记录](../data/verification.json)

## 执行与筛选

下述单工具采集协议描述我们原始 125 条批次；导入的历史 Travel、Vehicle、Trading 可能包含多调用响应，保留原始请求批次边界。机械拆分只作展示，不视为新的单工具决策，也不用于挽救过短的压缩点。

每个模型在每个用例上独立运行 3 次 Identity，全程保留历史。每次响应至多执行一个具名工具，收到 observation 后再请求模型。模型提出多个调用时，执行器逐项返回协议拒绝反馈，实际执行数为零。单个工具执行后返回错误仍计一次实际调用。AppWorld 的 `supervisor__complete_task` 计一次工具调用。

工具历史长度必须严格大于 1,200 tokens，实际调用次数至少为 5。筛选保留正常终止与达到预算的轨迹，并分别记录终止原因和官方评分。基础设施中断须恢复完成，三次重复齐全后才选择代表轨迹。

同一模型、题目及条件的合格重复，依次按以下顺序选择。

1. 整条工具历史 tokens 更多。
2. 实际工具调用次数更多。
3. 重复编号更小。

官方评分通过与失败均可入选，成绩保存在记录中。每个模型和数据集内若有超过配额的合格题目，按入选重复的整条工具历史长度降序、实际调用次数降序、题目 ID 字典序取前 15 或 10 条。合格题目不足时继续采集新题目。

## 长度与压缩点

五个模型的历史长度统一用本地 Qwen3.8-27B tokenizer 和 chat template 离线计量。具体实现计算完整可见消息的模板 tokens，减去移除所有 tool call 和 tool observation 后的模板 tokens。该差值包含工具交互的格式开销。系统提示、工具定义、用户输入和可见 assistant 文字作为两次计算的共同部分。私有 reasoning 项不参与计量，拒绝调用及其协议反馈保留在历史中。

整条历史计算至最后一次模型响应及其已得到的工具返回。它表示终点累计保留的工具历史长度。逐请求重复携带同一历史所产生的累计计费输入另行记录。

假设原轨迹有 N 次实际工具调用。

- 默认在第 N−1 次调用的模型请求之前压缩，此时已经得到前 N−2 次实际调用的返回。
- 如果这个位置的工具历史长度 ≤1,000 tokens，移动到第 N 次调用的模型请求之前。
- 移动后的历史如果仍 ≤1,000 tokens，淘汰该轨迹，记录实际长度与淘汰原因。原始文件保留供追溯。

例如共调用 8 次时，先检查第 7 次调用前的历史。如果该位置为 980 tokens，就选第 8 次调用前。若恰好为 1,000 tokens，也移动到第 8 次调用前。

`request_index` 为从零开始的模型请求位置，`before_actual_call_number` 为从一开始的实际调用序号。文字响应和协议拒绝可能造成两者不同。`remaining_actual_calls` 为原始 Identity 轨迹从该请求起剩余的实际调用数，取值为 1 或 2。压缩续跑可以产生不同的调用路径和长度。

每条轨迹在对应的 `records` 项上直接标有 `"compaction_before": true`，表示在发送这一项的模型请求前进行压缩。文件顶部的 `compaction_point.position` 为 `before_model_request`，`request_number` 给出从一开始的请求序号。[索引表](../data/index.csv)同时列出 `cp_request_number`、`cp_before_actual_call_number` 和 `cp_completed_actual_calls`。标记位于请求对象之外，属于实验注释。`metrics` 中保留的历史采集边界字段用于追溯原始测量。

这个选点方法使用完整 Identity 轨迹定位边界，属于离线实验设计。输入压缩器和续跑模型的消息取自该请求中已经可见的 `input` 与 `tools`。后续记录、最终评分及其它重复只用于实验分析。

## 新题目补齐

原始候选来自 20 个 BFCL 文件系统场景的 Base 与 Long Context，以及 10 个 AppWorld 开发集任务，每个模型、每个用例均有 3 次重复。BFCL 使用含已验证预算续跑的运行表，AppWorld 使用补充环境说明后的 `appworld_autonomous_v1` 批次。

新增 BFCL 候选取文件系统场景 0–49 中尚未进入这批单工具题单的场景，排除已有划分的最终验证编号。依次尝试 Long Context 和 Base，各条件内部按初始配置 JSON 字符长度降序、场景编号升序排列。这个顺序在本轮请求前写入计划。新增 AppWorld 从开发集选择新的任务家族，固定每题应用菜单，向模型提供这些应用的完整具名工具定义。

每个缺额模型按固定题序补跑，每题完成三次后检查配额。达到配额即停止为该模型安排新题目。[采集与筛选计划](../data/selection-rules.json)记录新增题目顺序与配置，原始采集路径保存在逐条元数据中。由长度筛选及达到配额停止得到的集合用于压缩研究，整题成绩只描述这个入选集合。

Qwen、GPT-5.1、Haiku 设置 reasoning 为关闭，Muse 使用 low，Gemini 使用 minimal。新增执行均使用现有 API 路由和模型版本。BFCL 的预算沿用已扩展配置，每个用户轮最多 64 次模型决策，AppWorld 每题最多 100 次。输出预算为 4,096 tokens。原始重复保留其实际后端、量化、请求配置及预算续跑来源。

API 暂时中断时保存已经返回的响应，在干净环境重放已保存决策，核对输入和工具返回后继续。完整三次重复、失败结果、原始日志和来源哈希均保留。

## 目录与文件名

```text
data/
  数据集/题目类型/模型/数据集_题目编号_条件_模型.json
```

BFCL 的题目类型为 `multi_turn`，条件为 `base` 或 `long_context`。AppWorld 的题目类型为 `named_tools`，条件为 `dev`。模型键统一使用 `qwen`、`muse`、`gpt51`、`gemini`、`haiku55`，完整服务模型 ID 保存在原始请求中。

```text
BFCL/multi_turn/qwen/BFCL_37_long_context_qwen.json
AppWorld/named_tools/gpt51/AppWorld_50e1ac9_1_dev_gpt51.json
```

题目编号纳入文件名，以保证不同用例拥有唯一名称。每个 JSON 包含选中重复、全部三次成绩与长度、实际终止原因、整条历史长度与调用数、压缩点及其前缀长度和剩余调用数、逐请求输入输出与 observation，以及原始来源路径和 SHA-256。BFCL 的 observation 从官方执行日志配对恢复。`records[compaction_point.request_index].request` 可以直接定位压缩前的真实模型请求。

公开仓库直接保存 BFCL 的 75 份 JSON。AppWorld 随附许可要求其派生数据以加密格式公开分发，因此 50 份 JSON 使用官方格式保存在 `data/AppWorld.bundle`，解包后恢复上面的目录和文件名。安装 AppWorld 后，在仓库根目录执行以下命令。

```bash
python data/unpack_appworld.py
```

解包程序校验加密包与每个恢复文件的哈希。本地 `data/AppWorld/` 可直接查看，Git 忽略该未加密目录。文件哈希及发布格式见 [data/manifest.json](../data/manifest.json)，许可要求见 [AppWorld-LICENSE.txt](../data/AppWorld-LICENSE.txt)。
