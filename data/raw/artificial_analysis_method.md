# Artificial Analysis (AA) — 数据获取方式与口径

## 获取方式

- 抓取时间（UTC）：2026-12-08T08:06:55Z ~ 08:09:24Z（CSV 中 `retrieved_at_utc` 统一记为 2026-12-08T08:07:15Z，即四个 providers 页抓取完成的时间）。
- 方法：用 `curl` 经本机代理 `http://127.0.0.1:7891` 抓取服务端渲染的 HTML，解析其中 Next.js RSC payload（`self.__next_f.push([1,"..."])` 片段拼接），取出 `hostModels` 数组（每个元素是一个 provider 端点）。未使用无头浏览器，也未使用 AA API（本机没有 key）。
- 抓取的页面：
  - https://artificialanalysis.ai/models/glm-5-3/providers （GLM-5.3，对应 OpenRouter z-ai/glm-5.3）
  - https://artificialanalysis.ai/models/deepseek-v4-1-flash/providers （DeepSeek V4.1 Flash，2026-09-10 发布版本）
  - https://artificialanalysis.ai/models/deepseek-v4-1-flash-1017/providers （DeepSeek V4.1 Flash 1017 快照）
  - https://artificialanalysis.ai/models/kimi-k3-1-pro/providers （Kimi K3.1 Pro）
  - 模型 slug 从 https://artificialanalysis.ai/models 的 RSC 数据中确认。
- 每个端点使用的字段（单位：TTFT 为秒，速度为 tok/s）：
  - `workloads.1k / 10k / 100k`：`timeToFirstToken`、`outputSpeed` → CSV 中每档一行，`input_tokens` 分别为 1000 / 10000 / 100000（取 AA 的标称标签 "1k input tokens" 等）
  - `multiTurn`：`timeToFirstToken`、`outputSpeed` → 一行，`input_tokens` 留空
  - `headline`：`timeToFirstToken`、`outputSpeed`、`timeToFirstAnswerToken`、`endpointErrorRate` → 一行（TTFAT 和错误率写在 notes）
  - 每个端点共 5 行。数值保留页面原始精度，未做四舍五入或换算。
- `provider` / `endpoint_tag` / `quantization`：由 AA host label 拆分得到，例如 "Supernova (FP4, FAST)" 拆成 provider=Supernova、quantization=FP4，FAST 写入 endpoint_tag。`endpoint_tag` 同时包含 AA 记录的 provider API model id（`hostApiId`）。同名 provider 的多个端点（例如 Together AI 标准版和 `-fast` 版）靠 `hostApiId` 和 notes 中的 AA endpoint slug 区分。
- 原始 HTML 和解析脚本放在 scratchpad（会话临时目录）：`/tmp/claude-1000/-home-orion-repos/dfd902ce-4e1f-472b-ad2e-306059de7e04/scratchpad/aa/` 和 `.../scratchpad/scripts/extract.py`。

## 变体（reasoning / effort）处理

- 每个 providers 页只发布**一个 effort 变体**的分 provider 性能数据，页面图表标题标明了是哪个：
  - GLM-5.3 → "GLM-5.3 (Max)"；AA 另列有 "GLM-5.3 (Low)"，但没有对应的 provider 性能数据。
  - DeepSeek V4.1 Flash → "DeepSeek V4.1 Flash (Max)"；"(Non-reasoning)" 没有 provider 性能数据。
  - DeepSeek V4.1 Flash 1017 → 页面有 Effort 切换，选项为 "Highest" 和 "API Default"。
    - Highest = "(Max)"，共 30 个端点。
    - API Default = "(High)"，AA slug 为 `deepseek-v4-1-flash-1017-high`，**只有 DeepSeek 官方一个端点**。
    - "(Non-reasoning)" 没有 provider 性能数据。
  - Kimi K3.1 Pro → 只有一个变体（release defaultEffort=max）。
- 为没有数据的变体各写了一行占位（数值留空，notes 以 `NO DATA` 开头）：GLM-5.3 (Low)、DeepSeek V4.1 Flash (Non-reasoning)、DeepSeek V4.1 Flash 1017 (Non-reasoning)。
- 已排查的途径（都没有拿到其他变体的数据）：
  - 访问 `/models/glm-5-3-low/providers`、`/models/deepseek-v4-1-flash-non-reasoning/providers` 等变体 URL：均 308 跳转回基础页面。`-1017-high` 跳转到 `?effort=api-default`。
  - 给基础页面加 `?effort=max|high|low|non-reasoning|api-default` 参数：服务端渲染出的数据不变。
  - 在模型主页 `/models/<slug>` 中查找：变体对象里只有 intelligence-index 的 time/tokens per task，没有 TTFT 或速度数据。

## 口径（原文引用）

页面原文：
- Output Speed：*"Output tokens divided by total request time"*。按工作负载拆分时：*"End-to-end output speed for each workload"*。
- Time to First Token：*"Seconds until the first token arrives"*。
- Time to First Answer Token：*"Seconds until the first answer token after any reasoning"*。
- 默认（headline）值，即 Speed / Latency 版块：*"Average of the single-request and multi-turn agentic workloads measured"*。
- 工作负载标签：*"1k input tokens"*、*"10k input tokens"*、*"100k input tokens"*、*"Multi-turn"*。
- Endpoint Error Rate：*"Share of requests the endpoint failed with an error, a rate limit or a timeout"*。
- 已弃用模型页（GLM-5.3、DeepSeek V4.1 Flash）上的提示：*"This model is deprecated. We still benchmark its performance, but less often: every 18 hours instead of every 6."*

方法论页（https://artificialanalysis.ai/methodology/performance-benchmarking，由任务方事先确认）：
- 合成测试，输入约 1k / 10k / 100k token 三档，另有多轮 agentic 负载。
- 在并发负载下测量。
- 每 6 小时一轮，每轮取中位数，再对过去 5 天各轮中位数求平均。
- 测量地点 GCP us-central1，TTFT 包含网络时间。
- Output speed = 输出 token（含推理 token）/ 整个请求时长（含 TTFT）。

## 局限

1. **吞吐不是纯 decode 速度**：分母包含 TTFT，100k 档尤其偏低。页面没有给出 E2E 时长和每档输出 token 数，所以**无法推导纯 decode 速度**，CSV 中没有 derived 值。`output_tokens` 一列全部留空。
2. **headline 不是四个工作负载的简单算术平均**。例如 GLM-5.3 @ Modal：四档 TTFT 的平均是 1.75s，headline 是 1.34s；速度的平均是 165.2，headline 是 159.5。AA 没有公布加权方式。建议按档位使用 1k / 10k / 100k 行。
3. **TTFAT 只有 headline 一个值**，没有按工作负载拆分，写在每个端点 headline 行的 notes 中（其他行的 notes 也引用了这个值）。
4. **concurrency 留空**：方法论只说"并发负载下测"，页面没有给出具体并发数。
5. **region 留空**：AA 只说明了测量地点（GCP us-central1），没有提供 provider 端点所在区域。
6. **quantization 不完整**：只有 host label 里明确写了精度（例如 FP4）的端点才填写。留空表示 AA 没有标注，不代表是 BF16 / FP8。
7. **measurement_window 是按方法论描述填写的**：页面数据本身没有时间戳。GLM-5.3 和 DeepSeek V4.1 Flash 已被标记为 deprecated，改为每 18 小时测一轮，因此 5 天窗口内的轮次更少。
8. 只覆盖每个模型的最高 effort 变体（1017 另有 DeepSeek 官方的 High 端点）。三方 provider 在 High / Low / Non-reasoning 下的数据缺失。
9. 本机代理访问 AA 时经常返回 503 或超时，靠重试取得完整页面。所有数值都来自一次抓取的快照。
