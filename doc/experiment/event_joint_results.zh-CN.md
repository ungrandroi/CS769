[English](event_joint_results.md) | [中文](event_joint_results.zh-CN.md)

# Event oracle 与 risk model：最终权重测试结果

Event risk model 已完成 40 道测试题：**25/40 官方通过、1,807,962 solver token**。相对历史 Identity，通过总数持平，token 减少 **35.76%**；Event oracle 是 28/40、1,846,363 token，因此学到的策略比 oracle 少用 2.08% token，但少通过三题。通过总数相同不代表逐题通过情况不变。

## 完整 40 题

| Method | Passed | Pass rate | Solver tokens |
| --- | ---: | ---: | ---: |
| Identity | 25/40 | 62.5% | 2,814,439 |
| State oracle | 30/40 | 75.0% | 1,903,138 |
| State + risk model | 27/40 | 67.5% | 1,911,515 |
| Event oracle | 28/40 | 70.0% | 1,846,363 |
| Event + risk model | 25/40 | 62.5% | 1,807,962 |

Evidence 只在下方已有的 38 道共有题口径展示；没有把未完整完成的 40 题 Evidence 结果补成完整结果。

| Domain | Identity passed / tokens | Event oracle passed / tokens | Event + risk passed / tokens |
| --- | ---: | ---: | ---: |
| Filesystem | 4/10 / 464,880 | 4/10 / 433,568 | 3/10 / 415,895 |
| Vehicle | 3/10 / 485,879 | 6/10 / 442,962 | 5/10 / 437,106 |
| Trading | 9/10 / 1,475,847 | 9/10 / 636,599 | 9/10 / 625,483 |
| Travel | 9/10 / 387,833 | 9/10 / 333,234 | 8/10 / 329,478 |

## 沿用本分支的 38 道同题口径

所有方法统一排除第 10 和 82 题，与既有 Evidence/State 分析一致；不是按通过与否筛题。

| Method | Passed | Pass rate | Solver tokens | Saved vs. Identity |
| --- | ---: | ---: | ---: | ---: |
| Identity | 25/38 | 65.79% | 2,632,888 | 0.00% |
| Evidence oracle | 29/38 | 76.32% | 1,529,931 | 41.89% |
| Evidence + risk model | 22/38 | 57.89% | 1,611,599 | 38.79% |
| State oracle | 30/38 | 78.95% | 1,743,242 | 33.79% |
| State + risk model | 27/38 | 71.05% | 1,753,420 | 33.40% |
| Event oracle | 28/38 | 73.68% | 1,736,376 | 34.05% |
| Event + risk model | 25/38 | 65.79% | 1,707,940 | 35.13% |

见[对比图、逐题 CSV 和重画命令](../../experiment/graph_risk/risk_model_training/evidence/analysis/matched_38/event_state_evidence/README.zh-CN.md)。40 题和 38 题的总 token 不混用。

## 模型、训练与测试

- 四领域共 200 道题，固定 120/40/40 训练、验证、测试划分，每领域 30/10/10。
- 从全新基础模型训练 **Qwen2.5-1.5B + rank-8 LoRA**；q/v 投影加 LoRA，并训练标量 risk head，共 1,091,072 个可训练参数。一轮、学习率 1e-4，对所有合法候选做按决策平衡的 BCE。
- 4,744 个训练决策、118,696 个候选；每次全局更新 8 个决策，共 593 次。8 张 RTX 2080 Ti 组成四个双卡副本，正式训练 **13,062.40 秒（3 小时 37 分 42 秒）**，不含准备和预检。
- 固定使用最终 epoch 权重，SHA-256 为 `dc232bcfd974ce9f09eb6fd19835f8c365826d85ad5608900fb06f708369860f`；没有按验证或测试结果选权重。保留最近 5 个、约 25%/50% 两个永久点及最终权重，权重与生成标签留在本地。
- 测试采用 8 个单卡独立副本。Solver 为 GPT-4.1，temperature 0、seed 42、单工具调用。候选只从可见历史、当前输入和公开工具信息枚举；risk model 给所有候选评分，以 argmax 和固定 canonical 规则选操作，并沿用训练 executor。不使用 teacher 提供的选项、未来参考或 oracle 标签。
- 风险输入不截断，上限 131,072 token；101,750-token 训练压力输入单卡推理通过，峰值分配显存 5.56 GiB；1,444 候选压力样本也通过。短输入推理与训练双卡计算的 logit 差为 0。

## 核对与成本

403 次 solver 请求均已结算，没有未知请求，按记录费率核算参考 API 费用 **2.253492 美元**。40 题的汇总与官方评分一致，实际送达请求与付费记录一致，24,553 个有限候选分数与完整 argmax 一致；solver token 从真实返回 usage 累加，包含完成但失败的题。

本地 risk 推理单列：**220,487,671 输入 token**、24,553 次候选评分、**各 worker 耗时合计 1,767.56 秒**；这些不是 solver token，也不是整批运行的墙钟时间。见[机器可读摘要](results/event_joint_20261207.json)和[审计、费用记录](../../experiment/graph_risk/risk_model_training/evidence/analysis/matched_38/event_state_evidence/audit/)。

本次发布冻结已完成测试；验证结果不纳入该测试快照，也不改变最终 epoch 的选择。重画与核对命令不触发 solver 调用。

## 解释边界

历史 Identity 允许并行工具，本轮图实验采用单工具协议；teacher 开发曾参考这些测试题，因此属于探索性对比。本次 Event 只实测原始 argmax 策略，没有声称完成 Event 门槛扫描或其他门槛下的新解题实测；已有 Evidence/State 门槛图保留原测量含义。完整付费轨迹、本地缓存、凭据与模型权重不上传。
