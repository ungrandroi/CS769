# GPT-5.1 车辆控制图实验：步骤 1–3

状态：**Ready within reviewed scope**。

## 固定划分

- 实验池：按初筛 Long Context 最大 tool-history tokens 排名前 25 的场景，并成对保留 Base。
- Training（20）：52, 59, 62, 63, 67, 68, 69, 72, 73, 74, 80, 81, 84, 86, 88, 89, 90, 96, 98, 99。
- Held-out final（5）：65, 70, 71, 82, 92。
- 20/5 划分使用固定种子 `20261128`；同一场景的 Base 与 Long Context 始终同组。

## 已完成内容

- 步骤 1：40 个 training 用例各 3 次完整 Identity，共 120 条轨迹。初筛中配置完全相同的轨迹作为重复 0，新增运行重复 1、2。每次都使用 BFCL 官方 multi-turn checker 评分；优先选择第一个通过的重复，三次均失败时选择重复 0。
- 步骤 2：对 40 条参考轨迹逐请求使用 provider input tokens 选断点。13 条在首次超过 8,192 tokens 的请求前选点；其余 27 条在包含倒数第三次工具调用的请求前选点，并保持并行批次完整。
- 步骤 3：每个用例从同一份冻结工具历史生成未编辑 State-Transition Graph、Event Graph、Evidence Graph，并保存原 System、原 Tools、图说明、任务文本和图载荷组成的完整渲染请求。

## 完整性结果

- 40/40 training 用例完成步骤 1–3。
- 120/120 Identity 文件完整。
- 120/120 未编辑图和 120/120 渲染请求完整。
- 40/40 断点独立重放与原工具返回一致。
- 1,418/1,418 API 请求包含 provider usage。
- 所有三图均通过同源 history hash、调用/返回覆盖、节点唯一性和边引用检查。
- API key 仅存在于私有 secrets 文件，未出现在运行结果或报告中。

## 结果位置

- `progress_summary.csv`：40 个 Base/Long Context 用例的汇总。
- `scenario_<id>/result.json`：每个 training 场景一个成对结果，分别指向 Base 和 Long Context 的详细结果。
- 仓库中的详细用例结果位于 `records/steps_1_3/<entry_id>/result.json`；文件内部保留的绝对路径是原运行机的 provenance 字符串。
- `validation.json`：最终独立审计记录。

Held-out final 的 5 对场景目前只存在于冻结清单中，没有运行 Identity 或生成图，避免提前使用留出集。
