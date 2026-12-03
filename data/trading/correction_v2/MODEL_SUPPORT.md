# 模型、thinking和缓存核验

| 模型 | 路由 / 固定provider | thinking请求 | 缓存 |
|---|---|---|---|
| Muse-Glimmer-30B | OpenRouter / deepinfra/bf16 | effort=low，最低支持，非关闭 | provider默认缓存；旧1349/1364请求实际读取>0 |
| Qwen3.8-27B | OpenRouter / alibaba | enabled=false | 保留已有默认缓存，不擅自切模式；旧1049/1249请求实际读取>0 |
| GPT-5.1-2025-11-13 | OpenAI官方 | reasoning_effort=none | 原生自动缓存；兼容的56条全程native轨迹已依据响应ID/账本核验 |
| Gemini3FlashPreview | OpenRouter / google-ai-studio | effort=minimal，最低而非关闭 | 保留已有缓存；旧1101/1385请求实际读取>0 |
| ClaudeHaiku5.5 | OpenRouter / anthropic | reasoning.enabled=false | 顶层cache_control={type:ephemeral}；新模型实际效果待首次运行验证 |

公开目录核验不等于账户能调用。Haiku公开API请求ID为anthropic/claude-haiku-5.5，目录canonical_slug为anthropic/claude-haiku-5.5-20261007；仅接受这两个对应身份，不允许Sonnet或其他模型回退。新响应在执行工具前核验model/provider、reasoning usage及返回字段；off请求若出现正数reasoning token或推理文本会保存并暂停。未返回reasoning usage只能标记未报告，不能虚构server_effort_confirmed。缓存是请求配置及服务端缓存命中，并非删改实验内容；开启不保证每次命中，最短长度/TTL/固定前缀仍影响命中。

Qwen/Gemini端点目录的supports_implicit_caching标志与历史实际cache read存在差异；按真实usage记录，不因目录单一标志把已观测命中改成零，也不为此无依据重跑。Haiku首次返回仍需核查，失败不自动换Sonnet或其他provider。

来源：
- https://platform.claude.com/docs/en/models/haiku-5-5/whats-new-haiku-5-5 （可显式disabled；采样参数不发送）
- https://openrouter.ai/api/v1/models/anthropic/claude-haiku-5.5/endpoints （本机保存完整公开目录与Anthropic价格阶梯）
- https://openrouter.ai/docs/guides/best-practices/reasoning-tokens （OpenRouter归一化关闭/effort参数）
- https://openrouter.ai/docs/guides/best-practices/prompt-caching （Anthropic自动缓存、各provider缓存规则）
- https://www.alibabacloud.com/help/en/model-studio/context-cache （Qwen原生缓存模式）

服务端usage按请求原样保存。缓存输入是输入子集，不再相加；OpenRouter采用返回cost，OpenAI按冻结价格计价并明确非账单确认。HTTP错误和模糊中断用量/费用保持未知，不当作零或实际预留消费。
