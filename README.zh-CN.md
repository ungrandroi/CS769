# CS769：工具调用 Agent 的图记忆

[English](README.md) | [中文](README.zh-CN.md)

## 优化版 Evidence 的四领域联合评测

[优化版 Evidence](doc/experiment/evidence_joint_results.zh-CN.md) 在固定 38 题上从 **22 题提升至 26 题**，解题模型的 token 用量下降 4.41%。完整测试通过 **26/40**，验证通过 **13/40**。

## Event risk model：38 道同题与完整 40 题

新增 Event 模型测试为 **25/40、1,807,962 solver token**，相对历史 Identity 少 **35.76%**，通过数持平；沿用本分支的 38 道同题口径为 **25/38、1,707,940 token**。见 [Event 结果](doc/experiment/event_joint_results.zh-CN.md)与[三种图同题对比](experiment/graph_risk/risk_model_training/evidence/analysis/matched_38/event_state_evidence/README.zh-CN.md)。

## Evidence 和 State 的 38 道同题对比

比较两种模型相对 Identity 的 solver token 用量和通过率，并查看 201 个编辑分数门槛下的图压缩率。 [Evidence 和 State 的 38 道同题对比](experiment/graph_risk/risk_model_training/evidence/analysis/matched_38/README.zh-CN.md)

本分支加入 v3 state oracle、当前状态 checkpoint，以及 Qwen2.5-1.5B＋rank-8 LoRA risk model；从[研究导航](doc/README.zh-CN.md)进入环境、代码和结果。

## 四领域 Evidence Oracle 与 Risk Model 实验

[实验说明与结果](doc/experiment/evidence_risk.zh-CN.md)列出四类合计 40 道训练题与 19 道完成测试的题号、训练和测试设置，以及三种方法的同题对比。

## 当前 state-risk 研究

使用 50 道 BFCL 旅行类多轮工具调用题，按 30/10/10 划分训练、验证、测试；将历史交互构成 state graph，由受限 teacher 生成操作标签，训练 risk model 在解题时独立选择合法操作。

第一轮模型测试为 9/10、329,169 solver 累计 token，相对历史 identity 少 15.13%，相对未编辑 state graph 少 28.81%；验证集保持相同 3/10 通过，token 少 12.87%。Teacher 迭代参考过这组测试题，结果属于探索性比较。

```bash
git submodule update --init vendor/gorilla
python scripts/state_risk.py config
python scripts/state_risk.py status
python scripts/run_state_risk_tests.py
```

安装命令、GPU 和模型要求、历史输入依赖见[环境说明](doc/environment/README.md)；机制和实验限制见[实验说明](doc/experiment/state_risk.md)，文件对应见[源码导航](doc/code/README.md)。权重、密钥、完整付费轨迹和训练标签留在本地，精简结果位于 `experiment/graph_risk/risk_model/risk_model_training/travel_summary/executions/travel_fifty/`。

## 历史研究

原项目使用本地 Qwen3.8-27B-Q8_0 和 BFCL 模拟工具，研究 State-Transition、Event、Evidence 与 Event-Dedup 表示；13 类文件系统任务和另外 37 类混合工具任务共形成 200 个任务条件，重复种子单独统计。

图转换基线在 2026-11-20 冻结；损失编码、混合工具扩展和 880 次续跑的完整协议、结果和限制保留在原目录，详见[历史实验索引](experiments/bfcl_identity/README.md)、[冻结基线](experiments/bfcl_identity/readout_optimization_v1/final/README.md)、[损失编码结果](experiments/bfcl_identity/lossless_encoding_v1/RESULTS.md)、[混合工具审计](experiments/bfcl_identity/mixed_tool_expansion/independent_audit/final.md)以及 [G9 研究](docs/g9-memory.md)。旧实验的不同工具、条件和重复次数按各自报告解释，不能和当前旅行测试混为一组。

历史 CLI 仍为 `scripts/manage.py`，共享代码在 `scripts/core/`，流程在 `scripts/workflows/`，用户维护的界面在 `visualization/`；其安装和运行步骤见[英文说明](README.md#setup)。当前新增实现按 `base/`、`datasets/`、`models/`、`tasks/`、`conf/` 分工，并有独立入口。

EverResearch 维护通过 `rh projects setup-maintenance . --online` 接入，读取 `.everresearch/maintain.py status` 返回的维护指南，本机资源单独绑定。
