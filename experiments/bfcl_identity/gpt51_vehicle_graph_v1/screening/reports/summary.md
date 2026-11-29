# GPT-5.1 车辆控制题 history token 初筛

覆盖：100/100 条轨迹文件；完整或达到预设步数上限：100/100。

## 口径

- `provider_input_tokens` 是 API usage 返回的完整输入 token，作为完整请求的权威计数。
- `system_content_tokens` 只统计客户端实际发送、可见的 system/developer 文本；服务商内部隐藏提示不可观测，不能反推到 system prompt。
- `tool_schema_json_tokens`、`tool_history_json_tokens` 等为本地 tokenizer 对规范化 JSON 的分项计数，用于比较分布；它们不等于服务端模板化后的精确分项。
- `tool_history` 仅指要被转图/压缩的工具调用与工具返回；用户任务文本另计，不混入这个分母。

## 运行状态

| 状态 | 轨迹数 |
| --- | --- |
| complete | 100 |

## 每条轨迹的最大 tool history

| 分组 | n | P25 | P50 | P75 | P90 | P95 | Max |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 全部 | 100 | 1,163.8 | 1,594 | 4,664.5 | 6,931.3 | 8,946.5 | 14,980 |
| Base | 50 | 1,009.8 | 1,313 | 1,533.8 | 1,662.7 | 1,769.5 | 2,082 |
| Long Context | 50 | 2,665.5 | 4,707 | 6,256.2 | 8,951 | 9,772.8 | 14,980 |

## 固定输入与显式 system prompt

| 分组 | System P50 | System Max | Tools P50 | Tools P95 | 完整输入 P50 | 完整输入 P95 |
| --- | --- | --- | --- | --- | --- | --- |
| 全部 | 0 | 0 | 5,445 | 6,394 | 4,295.5 | 10,948.1 |
| Base | 0 | 0 | 5,445 | 6,394 | 3,699 | 4,419.2 |
| Long Context | 0 | 0 | 5,445 | 6,394 | 6,451.5 | 11,843.5 |

## 候选筛选阈值（未替你做最终删选）

| Tool history 阈值 | 按轨迹最大值满足 | 完整轨迹 | 按协议边界满足 | 有边界轨迹 |
| --- | --- | --- | --- | --- |
| >= 1,000 | 82 | 100 | 53 | 95 |
| >= 2,000 | 41 | 100 | 31 | 95 |
| >= 4,000 | 28 | 100 | 21 | 95 |
| >= 8,192 | 7 | 100 | 4 | 95 |

这里同时给出 1k/2k/4k/8k，避免在看分布前暗自决定“太少”的阈值。正式入选应使用 `tool_history`，而不是被固定 tools schema 撑大的完整输入。

## 20 个 scenario family 的长度候选

下面只按 Base/Long Context 两种形式中的最大 `tool_history` 排名，适合用来做第一轮候选；它不是最终质量筛选，后续仍应检查图转换和答案正确性。

| Rank | ID | API classes | Tools | Base max | Long max | Long full input max |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 89 | VehicleControlAPI | 22 | 2,082 | 14,980 | 15,959 |
| 2 | 98 | VehicleControlAPI;MathAPI | 39 | 1,253 | 13,751 | 16,446 |
| 3 | 99 | VehicleControlAPI | 22 | 1,613 | 10,199 | 12,015 |
| 4 | 63 | MessageAPI;VehicleControlAPI | 32 | 1,815 | 9,252 | 11,084 |
| 5 | 62 | MessageAPI;VehicleControlAPI | 32 | 1,594 | 9,032 | 10,930 |
| 6 | 96 | VehicleControlAPI | 22 | 1,293 | 8,942 | 11,634 |
| 7 | 92 | VehicleControlAPI | 22 | 1,451 | 8,811 | 10,941 |
| 8 | 59 | VehicleControlAPI;MathAPI | 39 | 1,657 | 7,209 | 9,976 |
| 9 | 82 | VehicleControlAPI | 22 | 1,714 | 7,118 | 9,183 |
| 10 | 65 | TwitterAPI;VehicleControlAPI | 36 | 1,991 | 7,105 | 9,597 |
| 11 | 86 | TwitterAPI;VehicleControlAPI | 36 | 1,389 | 6,912 | 9,843 |
| 12 | 52 | TwitterAPI;VehicleControlAPI | 36 | 1,317 | 6,568 | 9,465 |
| 13 | 73 | VehicleControlAPI | 22 | 1,475 | 6,302 | 8,314 |
| 14 | 81 | VehicleControlAPI;MathAPI | 39 | 1,457 | 6,119 | 9,413 |
| 15 | 74 | VehicleControlAPI;MathAPI | 39 | 1,530 | 6,058 | 8,998 |
| 16 | 69 | TwitterAPI;VehicleControlAPI | 36 | 1,582 | 5,516 | 7,875 |
| 17 | 90 | TwitterAPI;VehicleControlAPI | 36 | 1,714 | 5,507 | 8,110 |
| 18 | 80 | VehicleControlAPI;MathAPI | 39 | 1,495 | 5,190 | 8,241 |
| 19 | 71 | VehicleControlAPI | 22 | 1,267 | 5,045 | 6,938 |
| 20 | 84 | VehicleControlAPI | 22 | 1,420 | 4,962 | 6,508 |

![tool history 分布](tool_history_distribution.png)

## 文件

- `requests.csv`：逐请求计数。
- `trajectories.csv`：逐轨迹最大值、终值与协议边界。
- `scenario_ranking.csv`：50 个 scenario family 的 Base/Long Context 对照、API class mix 与长度排名。
- `summary.json`：机器可读汇总。
- `tool_history_distribution.png`：Base/Long Context 的直方图与 ECDF。
