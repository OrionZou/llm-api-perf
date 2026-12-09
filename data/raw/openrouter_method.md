# OpenRouter 数据获取方法

## 抓取时间（UTC，2026-12-08）

| model_id | 页面 URL | permaslug | 抓取时间 | 端点数 |
|---|---|---|---|---|
| z-ai/glm-5.3 | https://openrouter.ai/z-ai/glm-5.3/providers | z-ai/glm-5.3-20260816 | 2026-12-08T08:08:56Z | 47 |
| deepseek/deepseek-v4.1-flash | https://openrouter.ai/deepseek/deepseek-v4.1-flash/providers | deepseek/deepseek-v4.1-flash-20260910 | 2026-12-08T08:08:59Z | 33 |
| deepseek/deepseek-v4.1-flash-1017 | https://openrouter.ai/deepseek/deepseek-v4.1-flash-1017/providers | deepseek/deepseek-v4.1-flash-20261017 | 2026-12-08T08:09:01Z | 55 |
| moonshotai/kimi-k3.1-pro | https://openrouter.ai/moonshotai/kimi-k3.1-pro/providers | moonshotai/kimi-k3.1-pro-20261023 | 2026-12-08T08:09:04Z | 34 |

CSV 共 169 行，每行对应一个 provider 端点。

## 获取方式

1. 用 `curl -L`（经代理）抓取模型的 `/providers` 页面。`/performance` 会 308 重定向到 `/{id}#performance`，两者是同一个页面。
2. 这个页面虽然由客户端渲染，但服务端返回的 HTML 中内嵌了 Next.js RSC 流（`self.__next_f.push([1,"..."])`），里面包含已脱水（dehydrated）的 React Query 缓存。相关查询键为：
   `["model-page","endpointStats",{"permaslug":...,"variant":"standard","perfWorkload":"text_generation","latencyMetric":"latency","reasoningEffort":undefined}]`
   和 `providerTableEndpointStats`（键相同）。
3. 解码 RSC 字符串后，取出全部端点对象（`{"id":..., "name":"<Provider> | <permaslug>", ... "stats":{...}}`），按端点 id 去重。同一 id 的多次出现，其 stats 完全一致。
4. 每个端点的 `stats` 字段为：`latency_metric`（均为 "latency"）、`p50/p75/p90/p95/p99_latency`（单位 ms）、`mean_latency`、`p50..p99_throughput`（单位 tok/s）、`p50..p99_speed`（文本模型全部为 null）、`latency_request_count`、`throughput_request_count`、`window_minutes`、`throughput_window_minutes`。
5. CSV 字段映射：`ttft_s = p50_latency / 1000`（只做单位换算）；`throughput_tps = p50_throughput`；`endpoint_tag = provider_slug`（例如 `baseten/fp4/us`、`fireworks/fast`）；`region = provider_region`；`quantization = quantization`。p75–p99 分位数、均值、样本量、`provider_model_id`、`derived_service_tier` 写在 notes 里。
6. 交叉核对：页面 SSR 头部显示的 "Throughput … P50, best across providers"（GLM 5.3 为 248、V4.1 Flash 为 247、1017 快照为 541、Kimi K3.1 Pro 为 133）与解析出的最大 p50_throughput（247.5 / 247 / 541 / 133）一致。

未使用、或已证实无效的途径：`/api/v1/models/{id}/endpoints` 在无 key 时 latency/throughput 为 null；`/api/frontend/stats/*` 返回 404。页面 HTML 中引用的 `api/frontend` 路径只有 `v1/public/platform/mirror-host-report`，与性能数据无关。本次没有用到无头浏览器。

## 口径定义（原文引自页面 JS bundle 和页面文案）

- 文本生成的 latency 指标 = TTFT。在前端代码里，文本模型使用 `latencyMetric:"latency"`，只有图像和视频模型才使用 `"latency_e2e"`。对应的 tooltip 原文：
  - `LATENCY`: "Median time to first token, measured from when the request is sent. Data from the last 30 minutes."
  - 文本生成专用：`"Time to first token, measured from when the request is sent. Data from the last 30 minutes."`
- Throughput（包含 TTFT，不是纯 decode 速度）：
  - "Output tokens/sec at the selected percentile, measured from when the request is sent to the end of the response, so time to first token is included. Includes reasoning tokens. Only responses with more than 50 output tokens count. Data from the last 30 minutes, or the last 24 hours for providers with fewer than 50 such responses."
  - "Fewer than 50 responses with more than 50 output tokens in the last 30 minutes, so this uses the last 24 hours."
  - Reasoning effort 筛选器说明："Latency and throughput (output tokens per second, reasoning tokens included) are measured per request. … Slices with few requests are noisier than the blended view."
- 分位数：页面的 "Latency / throughput percentile" 选择器默认值为 P50，本 CSV 也取 P50。throughput 的 pXX 按"慢尾"方向排列（p75 < p50），也就是说 p90 表示 90% 的请求都比这个值快。
- 页面 Performance 区块的介绍文字写的是 "Latency is total round-trip time … TTFT is time-to-first-token"，与 tooltip 和代码不一致。按代码与 tooltip，文本模型表格中的 Latency 列实际是 TTFT（时间从发出请求算起，即从 OpenRouter 侧计时）。
- 页面上的 "1W / 3D" 时间范围选择器只作用于图表，不影响端点表格的 stats（stats 的查询键中没有时间参数，stats 自带的 window_minutes 为 30）。

## 已知局限

- 数据来自真实用户流量，不是受控压测。输入/输出长度、并发、reasoning effort 都不受控，因此 input_tokens、output_tokens、concurrency 三列为空。各 provider 的流量构成不同，互相比较时需谨慎。
- 窗口很短（30 分钟滚动），数值随时间波动。例如同一天 08:06Z 先抓的一次 GLM 页面，最佳 p50 吞吐为 228，08:08Z 再抓时为 248。CSV 只是单个时刻的快照。
- throughput 包含 TTFT 和 reasoning token，所以不是纯 decode TPS。每个端点没有公开 E2E 时延或输出 token 数，因此无法推导纯 decode 速度，notes 中也没有给出 derived 值。
- 有 6 个端点的 throughput 使用 24h 回退窗口（`throughput_window_minutes=1440`），样本量很小，已在 notes 中标注。
- 部分端点 `status` 非 0（-2 或 -5），即 OpenRouter 内部状态，含义没有文档说明，已在 notes 中标注。
- 原文只说 "measured from when the request is sent"，没有说明计时起点在客户端还是 OpenRouter 网关。推测是从 OpenRouter 侧计时，但这一点未经证实。
- 解析依赖 OpenRouter 前端内部的 RSC 结构，这不是公开 API，随时可能变化。
