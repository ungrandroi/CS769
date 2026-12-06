[English](evidence_risk.md) | [中文](evidence_risk.zh-CN.md)

# 四领域 Evidence Oracle 与 Risk Model 实验

这次实验在 RTX 5080 上用 **40 道题合训一个 Risk Model**，训练一轮后冻结权重，再用 GPT‑4.1 完成 **19 道题的测试**。目标是衡量本地模型学会选图编辑后，能否减少解题模型的累计 token，同时保留任务通过率。Evidence Oracle 在每个领域内使用同一套选定规则生成编辑，作为同题对比中的参考。

### 题集与模型训练

沿用各领域原有的 30/10/10 划分。从每类原训练集固定抽取 10 题，从原测试集固定抽取 5 题，抽样种子分别为 `20261202` 和 `20261204`。车辆第 82 题中途停止，下面的测试列只列完成评估的题。

| 领域 | 训练题号 | 完成测试的题号 |
| --- | --- | --- |
| 文件系统 | 1、7、11、13、16、25、26、28、33、36 | 0、8、32、39、43 |
| 车辆 | 51、57、61、63、66、75、76、78、83、86 | 50、58、89、93 |
| 交易 | 101、107、111、113、116、125、126、128、133、136 | 100、108、132、139、143 |
| 旅行 | 151、157、161、163、166、175、176、178、183、186 | 150、158、182、189、193 |

四类训练题展开为 **3,389 个编辑决策、104,143 个合法候选**，全部纳入训练。每个候选的模型输入是当前图信息和候选操作。与该领域 Evidence Oracle 选择一致的候选标为 1，其余标为 0。每个决策使用平衡二元交叉熵，正例和全部负例各占一半权重，只有正例时由它承担全部权重。共享前缀让同组候选只计算一次共同上下文，并把梯度传回共享部分。

模型从 Qwen2.5‑1.5B 基座（修订 `8faed761d45a263340a0528343f099c05c9a4323`）初始化，使用 rank 8 LoRA、0.05 dropout 和 AdamW（学习率 0.0001）。每 8 个决策累积一次梯度，共进行了 424 次优化器更新。训练用时约 3 小时 57 分钟，最终累计加权 BCE 为 0.4010。实验跳过验证，直接冻结第一轮末的权重。

### 测试与计量

测试时由各领域原有策略枚举合法候选，由冻结的本地 Risk Model 为所有候选打分并选择编辑。GPT‑4.1 只根据编辑后的上下文执行 BFCL 题目。调用使用 OpenAI 官方 API，温度为 0，随机种子为 42，关闭并行工具调用。通过与否由官方 BFCL 评分器判定。

车辆第 82 题的本地候选枚举和评分耗时过长，因此中途停止且未补跑。它在停止前消耗了 59,175 token 和 0.083652 美元，这笔用量只计入实际运行开销。19 道完成题花费 1.159274 美元，加上第 82 题后共结算 1.242926 美元。

### 同一批 19 题的实测对比

各单元格依次为通过题数与通过率、GPT‑4.1 累计输入加输出 token、相对同题 Identity 的 token 节省比例。负值表示用量增加。总行按全部 19 题的累计 token 计算。

| 领域 | Identity | Evidence Oracle | Risk Model |
| --- | ---: | ---: | ---: |
| 文件系统 | 1/5（20.0%）／253,238／0.00% | 2/5（40.0%）／213,256／15.79% | 2/5（40.0%）／261,204／-3.15% |
| 车辆 | 2/4（50.0%）／191,003／0.00% | 2/4（50.0%）／143,215／25.02% | 2/4（50.0%）／154,859／18.92% |
| 交易 | 4/5（80.0%）／483,031／0.00% | 4/5（80.0%）／228,234／52.75% | 4/5（80.0%）／201,437／58.30% |
| 旅行 | 5/5（100.0%）／141,781／0.00% | 5/5（100.0%）／132,040／6.87% | 3/5（60.0%）／113,259／20.12% |
| **合计** | **12/19（63.2%）／1,069,053／0.00%** | **13/19（68.4%）／716,745／32.96%** | **11/19（57.9%）／730,759／31.64%** |

三种方法使用上表同一批完成题号。失败题按实际消耗计入累计 token。Identity 和 Evidence Oracle 使用已有记录，本轮新跑的是 Risk Model。历史 Identity 允许并行工具调用，Evidence Oracle 和 Risk Model 使用单工具协议。

部分历史反馈用于选择各领域的整套规则版本。本页报告固定 19 题上的同题比较。现有 [State Risk 实验](state_risk.md) 及其运行入口对应另一项旅行研究。5080 的训练权重、原始轨迹和机器配置保留在原运行目录。

## 5080 四领域合训 120 题

四个领域各取原训练集全部 30 题，合训一份 Risk Model，训练一轮。保留原 120/40/40 划分，40 道验证题未参与本次运行，第一轮末权重在测试前按预定规则冻结。RTX 5080 完成监督训练，GPT‑4.1 只在测试时解题。本地代码枚举合法操作，Risk Model 按预测分数选择编辑。训练标签来自各领域内跨题共享的 Evidence Oracle 规则。

### 训练与测试记录

- 从 Qwen2.5‑1.5B 修订 `8faed761d45a263340a0528343f099c05c9a4323` 重新初始化，使用 rank 8 LoRA、0.05 dropout、AdamW、学习率 0.0001、梯度累积 8 和种子 `20261202`。平衡二元交叉熵使用每个决策的全部合法候选，共享前缀参与反向传播。最大输入配置为 131,072 token，训练不截断。
- 完成 **11,239 个编辑决策、436,522 个候选和 1,405 次优化器更新**。训练计时器记录 **18 小时 48 分 32 秒**，最终累计加权 BCE 为 **0.285436**。40 题版的 0.4010 来自不同训练题集，两者描述各自的训练损失。
- OpenAI GPT‑4.1 使用温度 0、种子 42、最大输出 4,096 token、单工具调用，沿用官方 BFCL 评分。40 题按每题 1,800 秒上限执行，**39 题完成判分**。文件系统第 10 题超时，保留未评分状态。车辆第 82 题本轮完成，因此纳入 39 题对比。
- 39 道完成题结算 **433 次请求、1,666,778 token、2.395756 美元**。第 10 题结算 **25 次请求、82,366 token、0.112844 美元**，单列开销。15 美元预算中总计结算 **458 次请求、1,749,144 token、2.508600 美元**，未结算金额为零。

### 同一批 39 题的结果

每格为通过数（通过率）、实际累计 solver token、相对同题 Identity 的节省比例。失败题按实际用量计入。Identity 与 Evidence Oracle 使用存档结果，历史 Identity 允许并行工具调用。

| 领域 | Identity | Evidence Oracle | Risk Model（120 题） |
| --- | ---: | ---: | ---: |
| 文件系统 | 4/9（44.4%）／380,337／0.00% | 5/9（55.6%）／331,913／12.73% | 3/9（33.3%）／406,586／−6.90% |
| 车辆 | 3/10（30.0%）／485,879／0.00% | 6/10（60.0%）／407,265／16.18% | 4/10（40.0%）／457,131／5.92% |
| 交易 | 9/10（90.0%）／1,475,847／0.00% | 9/10（90.0%）／501,972／65.99% | 9/10（90.0%）／501,889／65.99% |
| 旅行 | 9/10（90.0%）／387,833／0.00% | 9/10（90.0%）／351,210／9.44% | 6/10（60.0%）／301,172／22.34% |
| **合计** | **25/39（64.1%）／2,729,896／0.00%** | **29/39（74.4%）／1,592,360／41.67%** | **22/39（56.4%）／1,666,778／38.94%** |

完成判分的题号如下。

- 文件系统：0、8、15、19、32、34、39、43、46。
- 车辆：50、58、60、65、69、82、84、89、93、96。
- 交易：100、108、110、115、119、132、134、139、143、146。
- 旅行：150、158、160、165、169、182、184、189、193、196。

### 两版模型都完成的 19 题

沿用上文 40 题实验列出的 19 个完成题号。节省以 40 题版的同题累计 token 为基准。

| 领域 | 40 题版通过数（通过率）／token | 120 题版通过数（通过率）／token | token 节省 |
| --- | ---: | ---: | ---: |
| 文件系统 | 2/5（40.0%）／261,204 | 1/5（20.0%）／232,681 | 10.92% |
| 车辆 | 2/4（50.0%）／154,859 | 2/4（50.0%）／140,651 | 9.17% |
| 交易 | 4/5（80.0%）／201,437 | 4/5（80.0%）／217,692 | −8.07% |
| 旅行 | 3/5（60.0%）／113,259 | 3/5（60.0%）／100,567 | 11.21% |
| **合计** | **11/19（57.9%）／730,759** | **10/19（52.6%）／691,591** | **5.36%** |

120 题版相对 40 题版少用 39,168 token，少通过 1 题。唯一通过状态变化是文件系统第 39 题。第 3 轮两条轨迹都收到 `ls` 返回的 `styles.css → index.html → script.js`，并答对第二个文件。120 题版的 GPT‑4.1 额外用“字母顺序”解释结果。第 4 轮开始前两版都删掉了上轮目录列表，并保留各自的回答。40 题版重新调用 `ls` 后读取 `styles.css`，得到官方期望的 `Hello World!`；120 题版直接读取 `index.html`，得到 `Hi World!`，官方报 `multi_turn:execution_response_mismatch`。这两条轨迹定位了产生失分的工具调用，图编辑对这一选择的独立影响无法从单次对照中估计。

### 原始记录

5080 运行目录为 `experiment/graph_risk/risk_model_training/evidence/executions/joint_shared_prefix_120_40_5080`，入口为 `scripts/risk_model_training.py joint-run`。其中 `metadata/config.json` 与 `metadata/cohorts.json` 记录实际配置和题号，`reports/training_progress.json`、`reports/frozen_selection.json`、`reports/test_complete.json` 和 `metadata/live_budget.json` 分别记录训练、冻结权重、评测和结算。第 39 题的图编辑、工具调用和官方判分在两轮各自的 `domains/filesystem/evaluations/test/epoch_1/learned_operations/question_39/` 下可核对。本报告使用已有结果。

## 复现实验

本分支固定引用 [ToolCallMemory 的实现](../../vendor/toolcallmemory)。初始化需要拥有 ToolCallMemory 仓库的访问权限。以下命令在 CS769 根目录执行。[复现说明](https://github.com/AtheavenMa/ToolCallMemory/blob/edd551c05f87a4d1433a497a1c2b623535fd744e/doc/experiment/joint_evidence_reproduction.md)列出了两个 Python 环境和固定的 Qwen 快照。

```bash
git submodule update --init --recursive vendor/toolcallmemory
"$EVAL_PYTHON" -m pip install ./vendor/toolcallmemory/third_party/gorilla/berkeley-function-call-leaderboard 'transformers==4.57.3' 'tiktoken==0.14.0'
export TIKTOKEN_CACHE_DIR="$PWD/.conda/tiktoken_cache"
"$EVAL_PYTHON" -c 'import tiktoken; tiktoken.get_encoding("o200k_base")'
"$TRAIN_PYTHON" -B scripts/evidence_risk.py restore
RUN="$PWD/experiment/graph_risk/risk_model_training/evidence/executions/joint_reproduction"
"$TRAIN_PYTHON" -B scripts/evidence_risk.py joint-prepare --root "$RUN" \
  --model-path "$MODEL_SNAPSHOT" --evaluation-python "$EVAL_PYTHON" \
  --credentials "$HOME/.openai_cs769_env" --new-budget-usd 15
"$TRAIN_PYTHON" -B scripts/evidence_risk.py joint-precheck --root "$RUN"
"$TRAIN_PYTHON" -u -B scripts/evidence_risk.py joint-train --root "$RUN"
```

以下命令授权用 GPT‑4.1 对冻结权重进行付费测试。

```bash
"$TRAIN_PYTHON" -u -B scripts/evidence_risk.py joint-test --root "$RUN" --authorize-api
"$TRAIN_PYTHON" -B scripts/evidence_risk.py status --root "$RUN"
```
