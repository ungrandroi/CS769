[English](README.md) | [中文](README.zh-CN.md)

# Event、State 与 Evidence 的同一批 38 题

**新版结果**　[优化版 Evidence](../../../../../../../doc/experiment/evidence_joint_results.zh-CN.md) 在同一批 38 题上通过 26 题，使用 1,540,570 个 solver token。下方图表保留原版 Evidence 的 22/38 结果。

Event 沿用已有 Evidence/State 分析的同一批 38 个题号，所有方法统一排除 10、82；Identity 是共同 token 基线。题目集合同时包含完成且通过、完成但失败的题。

| Method | Passed | Pass rate | Solver tokens | Saved vs. Identity |
| --- | ---: | ---: | ---: | ---: |
| Identity | 25/38 | 65.79% | 2,632,888 | 0.00% |
| Evidence oracle | 29/38 | 76.32% | 1,529,931 | 41.89% |
| Evidence + risk model | 22/38 | 57.89% | 1,611,599 | 38.79% |
| State oracle | 30/38 | 78.95% | 1,743,242 | 33.79% |
| State + risk model | 27/38 | 71.05% | 1,753,420 | 33.40% |
| Event oracle | 28/38 | 73.68% | 1,736,376 | 34.05% |
| Event + risk model | 25/38 | 65.79% | 1,707,940 | 35.13% |

![三种图的成本与通过率](cost_success_event_state_evidence.png)

上方两个汇总面板分别展示学到的策略、受限 oracle；四个领域面板比较三种 risk model 与 Identity。每个面板内部使用完全相同的题目。这张图不表示门槛扫描。

[逐题表](matched_outcomes.csv)有 266 行（38 题 × 7 种方法）；[汇总 CSV](summary.csv)、[汇总 JSON](summary.json)和[PDF 图](cost_success_event_state_evidence.pdf)均由逐题表生成。另见 [Event 完整 40 题报告](../../../../../../../doc/experiment/event_joint_results.zh-CN.md)、[源摘要](../../../../../../../doc/experiment/results/event_joint_20261207.json)和[审计记录](audit/)。

在仓库根目录运行；核对只需标准库 Python，重画需要 Matplotlib：

```sh
python scripts/event_state_evidence_figures.py --check
python scripts/event_state_evidence_figures.py
```

核对命令交叉检查原有 Evidence/State CSV、固定的 State 结果和 Event 摘要，不运行训练或付费 solver。Event 全 40 题为 25/40、1,807,962 token；共有 38 题为 25/38、1,707,940 token。历史 Identity 工具调用协议有差异，teacher 开发也曾参考这些测试题；risk 本地计算成本在 Event 报告单列。
