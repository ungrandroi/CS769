[English](README.md) | [中文](README.zh-CN.md)

# Evidence 和 State 的 38 道同题对比

**新版结果**　[优化版 Evidence](../../../../../../doc/experiment/evidence_joint_results.zh-CN.md) 在同一批 38 题上通过 26 题，使用 1,540,570 个 solver token。下方图表保留原版 Evidence 的 22/38 结果。

两种模型在四个领域比较同一批 38 道完成的题。State 跑完了 40 题，同题分析去掉了第 10 题和第 82 题。

| 图 | 怎么读 |
| --- | --- |
| [Solver token 用量和通过率](state_evidence/cost_success_state_evidence_identity.png) | 每个点表示一种方法在全部同题或一个领域的表现。横轴以 Identity 的用量为 100%。 |
| [压缩率和实际省下的 solver token](state_evidence/state_evidence_question_compaction.png) | 每个点是一道可以计算压缩率的题，纵轴表示这道题比 Identity 少用了多少 solver token。 |
| [不同门槛下的压缩率](state_evidence/state_evidence_thresholds_full_zoom.png) | 用已记录的编辑步骤离线回放两种模型。右图放大高分区间；通过率来自原始解题实验。 |
| [交易域的编辑行为](figs/iclr/qwen/png/03_trading_edit_behavior.png) | 展示 Evidence 在交易题上如何编辑图。 |

[逐题结果](state_evidence/matched_outcomes.csv)每行对应一道题和一种方法。[门槛表](state_evidence/state_evidence_thresholds_38.csv)给出每个模型在 201 个门槛下的结果。[State 报告](../../../../../../doc/experiment/state_joint_results.zh-CN.md)包含完整 40 题，[Evidence 实验说明](../../../../../../doc/experiment/evidence_risk.zh-CN.md)记录对应的实验版本。

使用装有 Matplotlib、pandas 和 NumPy 的 Python，在仓库根目录运行以下命令，即可用已发布的表格和 State 编辑记录重画主要图表。

```sh
python scripts/evidence_paired_figures.py plot
python scripts/state_evidence_figures.py
```

[Evidence](../../../../../../vendor/toolcallmemory) 和 [State](../../../../../../vendor/state-toolcallmemory) 分别固定到对应的实验代码版本。State 代码里的训练和测试入口是 `scripts/state_eight_gpu.py` 和 `scripts/state_eight_gpu_test.py`。

## 加入 Event 的对比

[三种图同题对比](event_state_evidence/README.zh-CN.md)在同样 38 道题上加入固定的 Event oracle 与 Event + risk model，并列出三种图的 oracle/risk 结果。上方原有两模型图和门槛扫描仍保留原始测量含义。
