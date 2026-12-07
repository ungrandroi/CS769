[English](state_joint_results.md) | [中文](state_joint_results.zh-CN.md)

# State Graph 四领域联合训练与测试结果

2026-12-06，本轮固定第一轮权重在原40道测试题上通过 **27/40（67.5%）**，
累计消耗 **1,911,515 solver token**。同题 identity 为25/40、2,814,439 token：
通过率提高 **5个百分点**，token 减少 **32.08%**。8张 RTX 2080 Ti 上完整训练用时
**2小时52分35秒**，8个单卡进程测试用时 **13分21秒**。

[逐题数据与配置](results/state_joint_20261206.json)包含40题结果、同题基线、模型参数和证据哈希；
[执行方法](state_eight_gpu_training.md)记录加速、数值核对与本机产物位置。
此前旅行单领域模型的结果单独保留。

## 同题比较

| 方法 | 通过率 | 实际累计 solver token |
|---|---:|---:|
| 历史 identity | 25/40（62.5%） | 2,814,439 |
| State Graph＋risk model | 27/40（67.5%） | 1,911,515 |
| 受限 State Oracle | 30/40（75%） | 1,903,138 |

学习模型比teacher少通过3题，token多0.44%。整体相对identity有收益，各领域仍有差异：

| 类别 | Identity通过 | State＋risk通过 | State Oracle通过 | Identity token | State＋risk token | token变化 |
|---|---:|---:|---:|---:|---:|---:|
| 文件系统 | 4/10 | 4/10 | 5/10 | 464,880 | 545,902 | +17.43% |
| 车辆 | 3/10 | 7/10 | 8/10 | 485,879 | 439,291 | -9.59% |
| 交易 | 9/10 | 8/10 | 8/10 | 1,475,847 | 617,451 | -58.16% |
| 旅行 | 9/10 | 8/10 | 9/10 | 387,833 | 308,871 | -20.36% |

Evidence＋risk缺少文件系统第10题的完整结果。在双方完成的39道同题上：

| 方法 | 通过率 | 实际累计 solver token |
|---|---:|---:|
| Evidence Graph＋risk | 22/39 | 1,666,778 |
| State Graph＋risk | 27/39 | 1,810,643 |
| 受限 State Oracle | 30/39 | 1,800,463 |

State＋risk多通过5题，token多8.63%。两者包含不同的graph与teacher流程，不能把全部差异只归因于图格式。

## 流程与配置

原200题每类保持30训练、10验证、10测试，总计120/40/40。固定teacher为文件系统v2、车辆v4、
交易domain receipt v1、旅行checkpoint v3。现有标签展开为 **5,301个决策、52,324个候选操作**；
本轮加速沿用相同teacher、标签和划分。

risk model输入只有当前信息表示与候选operation；与teacher完全一致标1，其余标0，按决策平衡BCE训练。
测试时，确定性代码根据可见历史列举全部合法操作，模型评分取最高者，执行后重新列举，直到STOP。
测试候选不由oracle给定，决策不读取未来观察或参考答案。

| 配置 | 数值 |
|---|---|
| 基座 | Qwen2.5-1.5B，revision `8faed761d45a263340a0528343f099c05c9a4323` |
| 可训练参数 | 1,091,072；Q/V LoRA rank8、alpha16、dropout0.05及标量头 |
| 优化器 | AdamW，学习率1e-4，weight decay 0.01，梯度裁剪1 |
| 训练 | 每8决策全局更新，663次更新，1 epoch |
| 输入上限 | 131,072 token；保留完整输入与全部候选，不截断 |
| 最终平均BCE | 0.41532338 |
| 选模 | 固定最终epoch，本轮不运行验证选模 |
| Solver | GPT-4.1，temperature 0、seed 42、最大输出4096、单工具协议 |
| 单题边界 | 最多60次solver请求、30分钟 |

训练从固定基座重新开始。四个两卡副本通过分块计算和激活重算，避开此前长输入激活搬到CPU的瓶颈。
长度调度、dropout随机流和浮点执行方式与中断的单5080运行不同，因此并非逐位复现。
训练阶段 **0次solver API调用**；测试阶段444次调用全部结算，冻结费率下参考费用 **$2.623768**。

## 核验和结论范围

40题全部完成，无超时或基础设施故障。逐题官方分数、实际响应token、请求数均已核对，账本关闭，GPU已释放。
最终权重SHA256为 `31582a4f65e43abd87b36ecdfed369bbdecd6f3be6f858af53d8257684e19b0e`。

solver token统计整题输入、缓存输入及输出；失败题保留实际消耗。本地risk推理另计：16,860次候选评分、
121,512,885候选输入token、跨题合计1,614.06秒。共享前缀减少物理计算，这些输入token不是额外付费的solver token，
跨题时间总和也不是8卡并行的墙钟时间。

历史identity允许并行工具，新graph为单工具协议；teacher开发参考过历史反馈，因此这是探索性比较。
本轮没有新增未编辑State Graph的40题对照，不能单独证明相同State图加risk后的因果收益。
查看本次测试结果后，没有追加训练或付费重跑。

## 查看与复现

```bash
python -m json.tool doc/experiment/results/state_joint_20261206.json
/nobackup/ruqi/envs/risk-lora-v1/bin/python -B scripts/state_eight_gpu_test.py status
```

以上命令查看已有结果，不调用solver；`status`会从逐题文件刷新本机进度摘要。执行脚本保留本次机器的真实路径；换机时须配置固定模型、Python环境、identity输入、
新的输出目录和私有凭据位置。训练入口为 `scripts/state_eight_gpu.py`；测试入口提供probe、prepare、controller和status。
付费测试需要 `--authorize-api` 及独立开放账本。保留已完成运行与关闭账本，不覆盖或重复付费尝试。
模型权重和原始轨迹留在本机；仓库提供实现、总结、逐题统计和证据哈希。

## 发布检查

40题统计已从保存的官方分数与实际付费响应重新计算，汇总数字、新增链接和执行模块语法检查通过。
执行证据来自已完成的训练与测试，本次发布没有启动新实验。
EverResearch离线结构检查仍报告5项既有问题：中文README不在根文件白名单，
`tasks/risk_model_training`、`tasks/function_calling/oracle_bfcl`、`scripts`、`tests/product`
直属文件数超过15。基础提交b736937中这些位置已超限；本轮新增使risk任务目录95→98、
scripts目录62→64，另外两处保持37和27。结构检查未通过这一事实保留在报告中，
本次结果发布保留历史目录和冻结源码标识。
