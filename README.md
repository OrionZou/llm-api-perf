# llm-api-perf

主流大模型 API 推理性能（TTFT × TPS）按信源分开整理与交互展示。

目标模型：GLM 5.3、DeepSeek V4.1 Flash（含 1017 快照）、Kimi K3.1 Pro。
信源：AI Ping、OpenRouter、Artificial Analysis、中国信通院《大模型词元服务性能监测报告（2026年）》（信通院仅在 Excel 汇总中）。

**各信源测试设定（输入长度、统计量、地点、时间窗、吞吐是否含 TTFT）不同，绝对值不做跨信源比较。**

- 交互页面：`web/index.html`（GitHub Pages 自动发布）
- Excel / Markdown 汇总：`docs/summary.xlsx`、`docs/summary.md`
- 原始数据与各信源方法说明：`data/raw/`（`*_method.md`）
- 官方权重格式：`data/raw/model_formats.csv`，依据 `data/raw/official_configs/`
- 厂商类别（国内云厂商 / 原厂 / MaaS / 海外）：`data/provider_regions.csv`

## 重新生成

```bash
python3 -m venv .venv && .venv/bin/pip install openpyxl
.venv/bin/python scripts/build_summary.py   # docs/summary.md + docs/summary.xlsx
python3 scripts/build_web.py                # web/index.html
```

## 局域网部署

```bash
docker compose -f deploy/docker-compose.yml up -d   # http://<host-ip>:8090/
```

数据抓取时间：2026-12-08（UTC），详见各 `*_method.md`。
