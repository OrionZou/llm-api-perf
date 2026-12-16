"""Per-source TTFT / throughput summary for the three target models.

Each source is kept in its own section; values are never compared or merged across sources.
Outputs:
  docs/summary.md          (python3 scripts/build_summary.py)
  docs/summary.xlsx        (needs openpyxl: .venv/bin/python scripts/build_summary.py)
"""
import csv
import gzip
import json
import re
from datetime import datetime, timedelta
from collections import Counter, OrderedDict
from pathlib import Path

try:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
except ImportError:
    Workbook = None

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
OUT_MD = ROOT / "docs" / "summary.md"
OUT_XLSX = ROOT / "docs" / "summary.xlsx"

MODELS = ["GLM 5.3", "GLM 5.4", "DeepSeek V4.1 Flash", "Kimi K3.1 Pro"]

OVERVIEW_HEADERS = ["信源", "TTFT 统计量", "吞吐口径", "输入长度", "测试地点", "测试频率", "统计区间", "部署格式（量化）", "原始文件"]
def overview_rows():
        w = windows()
        return [
        ["AI Ping", "站点公布 P90（序列口径）；另由逐请求日志算出 P50/P75/P90/P95/P99/均值", "Decode TPS（不含TTFT），算术平均；另由逐请求日志算出 P50~P99", "官网未公开；日志显示输入几十~几百 token，输出约 1024 token", "国内 北京/上海/深圳/成都", "7×24 持续；日志显示每服务商每 6 小时约 5 次请求", w["aiping"], "未公开", "data/raw/aiping.csv"],
        ["中国信通院报告", "月均值", "Decode TPS（不含TTFT），月均值", "约 50~200 token", "国内+海外节点混合", "每日 5 个不同整点，连续发送多次请求", "2026-08 月均（报告覆盖 2026-01 ~ 08）", "未披露", "data/raw/caict.csv"],
        ["OpenRouter", "P50", "含 TTFT，P50", "真实用户流量，不固定", "不固定", "持续（真实用户流量，非定时测试）", w["openrouter"], "逐端点标注（厂商自报，约 1/3 为 unknown）", "data/raw/openrouter.csv"],
        ["Artificial Analysis", "5 日均值（每轮取中位数）", "含 TTFT", "1k / 10k / 100k 三档", "美国 GCP us-central1", "每 6 小时一轮；已弃用模型每 18 小时一轮", w["aa"], "仅少数端点在名称中标注（如 FP4）", "data/raw/artificial_analysis.csv"],
    ]


AIPING_FREQ = "7×24 持续测试；日志显示每服务商每 6 小时约 5 次请求"
CAICT_FREQ = "每日 5 个不同整点，连续多次请求"
OR_FREQ = "持续（真实用户流量）"
def aa_period(retrieved):
    end = datetime.strptime(retrieved, "%Y-%m-%dT%H:%M:%SZ")
    return f"{end - timedelta(days=5):%Y-%m-%d %H:%M} ~ {end:%Y-%m-%d %H:%M} UTC（近 5 日）"


def or_period(r):
    end = datetime.strptime(r["retrieved_at_utc"], "%Y-%m-%dT%H:%M:%SZ")
    mins = [int(x) for x in re.findall(r"window=(\d+) min", r["measurement_window"])]
    ttft_w, tp_w = (mins + [30, 30])[:2]
    f = lambda w: f"{(end - timedelta(minutes=w)):%Y-%m-%d %H:%M} ~ {end:%m-%d %H:%M} UTC"
    if ttft_w == tp_w:
        return f"{f(ttft_w)}（最近 {ttft_w} 分钟）"
    return f"TTFT：{f(ttft_w)}（最近 {ttft_w} 分钟）；吞吐：{f(tp_w)}（样本不足，回退最近 24 小时）"


OR_FORMAT = {
    "unknown": "未标注（unknown）",
    "fp4": "FP4（未细分 NVFP4/MXFP4）",
    "nvfp4": "NVFP4",
    "mxfp4": "MXFP4",
    "fp8": "FP8",
    "bf16": "BF16",
}


def aa_fmt(d):
    q = next((r["quantization"] for r in d.values() if r["quantization"]), "")
    return f"{q}（端点名称标注）" if q else "未标注"


def load(name):
    with open(RAW / name, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def retrieved(rows):
    """'YYYY-MM-DD HH:MM UTC' of the rows' fetch time, or 'earliest ~ latest' when they differ by day."""
    ts = sorted(r["retrieved_at_utc"] for r in rows if r["retrieved_at_utc"])
    a, b = ts[0][:16].replace("T", " "), ts[-1][:16].replace("T", " ")
    return f"{b} UTC" if a[:10] == b[:10] else f"{a} ~ {b} UTC（个别条目抓取失败，沿用旧数据）"


def windows():
    """Human-readable measurement window per source, derived from the CSVs (they are refreshed daily)."""
    ap = [r for r in load("aiping.csv") if r["measurement_window"].startswith("近7日")]
    pts = sorted(t for r in ap for t in re.findall(r"(\d{4}-\d\d-\d\dT\d\d:\d\d)", r["measurement_window"]))
    orr, aa = load("openrouter.csv"), [r for r in load("artificial_analysis.csv") if r["retrieved_at_utc"]]
    fb = sum("window=1440" in r["measurement_window"].split(";")[-1] for r in orr)
    end = datetime.strptime(max(r["retrieved_at_utc"] for r in aa), "%Y-%m-%dT%H:%M:%SZ")
    return {
        "aiping": f"近 7 日：{pts[0].replace('T', ' ')} ~ {pts[-1].replace('T', ' ')}（北京时间）；抓取 {retrieved(ap)}",
        "openrouter": f"滚动最近 30 分钟快照，抓取 {retrieved(orr)}" + (f"（{fb} 个端点吞吐样本不足，回退最近 24 小时）" if fb else ""),
        "aa": f"近 5 日：{end - timedelta(days=5):%Y-%m-%d %H:%M} ~ {end:%Y-%m-%d %H:%M} UTC；抓取 {retrieved(aa)}",
    }


def aiping_logs():
    """Per-request test logs from AI Ping's public v1 endpoint, keyed by maas_id (week window)."""
    logs = {}
    for f in sorted((RAW / "aiping_snapshot" / "request_logs_v1").glob("v1throughput_week_*.json.gz")):
        with gzip.open(f, "rt", encoding="utf-8") as fh:
            data = json.load(fh)["data"]["format_logs"]
        for maas_id, v in data.items():
            logs[maas_id] = [x for x in v["logs"] if x.get("status_code") == 200]
    return logs


def pct(values, q):
    """Lower percentile sorted[floor((n-1)*q)] — the same rule AI Ping uses for its own P90."""
    v = sorted(x for x in values if x is not None)
    return v[int((len(v) - 1) * q)] if v else None


def section_aiping():
    rows = [r for r in load("aiping.csv") if r["measurement_window"].startswith("近7日")]
    logs = aiping_logs()
    body = []
    for m in MODELS:
        sub = sorted((r for r in rows if r["model_display"] == m), key=lambda r: -(num(r["throughput_tps"]) or 0))
        for r in sub:
            win = r["measurement_window"]
            se = re.findall(r"(\d{4}-\d\d-\d\dT\d\d:\d\d)", win)
            span = (datetime.fromisoformat(se[1]) - datetime.fromisoformat(se[0])).total_seconds() / 86400 if len(se) == 2 else 7
            flag = "" if span >= 6.9 else "数据不满 7 日：自 " + se[0]
            mt = re.search(r"序列 (\S+?)T(\d\d:\d\d)\S* ~ (\S+?)T(\d\d:\d\d)", win)
            period = f"{mt.group(1)} {mt.group(2)} ~ {mt.group(3)} {mt.group(4)}（北京时间）" if mt else win
            maas = re.search(r"maas_id=(\d+)", r["notes"])
            lg = logs.get(maas.group(1), []) if maas else []
            ttft = [x["time_to_first_token"] for x in lg]
            tps = [x["output_throughput"] for x in lg]
            ins = sorted(x["input_tokens"] for x in lg)
            outs = Counter(x["output_tokens"] for x in lg)
            ttft_stats = [pct(ttft, q) for q in (0.5, 0.75, 0.9, 0.95, 0.99)] + [sum(ttft) / len(ttft) if ttft else None]
            # throughput tail is the slow side: slow-tail PXX = ascending P(100-XX)
            tps_stats = [pct(tps, q) for q in (0.5, 0.25, 0.1, 0.05, 0.01)]
            in_desc = f"中位 {ins[len(ins) // 2]}（{ins[0]}~{ins[-1]}）" if ins else ""
            out_desc = f"{outs.most_common(1)[0][0]}（{outs.most_common(1)[0][1]}/{len(lg)} 次）" if lg else ""
            if not lg:
                flag = (flag + "；" if flag else "") + "无逐请求日志"
            body.append([m, r["endpoint_tag"].replace("AI Ping 模型条目 ", ""), r["provider"],
                         num(r["ttft_s"]), *ttft_stats, num(r["throughput_tps"]), *tps_stats,
                         len(lg) or None, in_desc, out_desc, "未公开", AIPING_FREQ, period, flag, r["url"]])
    return {
        "title": "AI Ping",
        "sheet": "AI Ping",
        "bullets": [
            "口径：TTFT = 请求发出→首 token（推理模型计到首个 reason token）；吞吐 = (输出token−1)/(末token时刻−首token时刻)，不含 TTFT，即 Decode TPS。",
            "“站点公布”两列是 AI Ping 页面上的值：TTFT 是对 29 个 6 小时桶的 P90 再取 P90（序列口径，不是请求级）；Decode TPS 是近 7 日全部请求的算术平均。",
            "其余分位数由我们从 AI Ping 公开接口返回的逐请求测试日志计算（POST /api/v1/entry_sys/maas/testing/format/throughput，time_window=week；原始日志存于 data/raw/aiping_snapshot/request_logs_v1/），非站点直接公布。算法与站点一致：sorted[floor((n−1)×p)]。只含成功（200）请求，失败请求不在日志中。",
            "吞吐的 P75/P90/P95/P99 按“慢尾”方向：P99 = 最慢 1% 请求的速度（即升序第 1 百分位），与 OpenRouter 表一致。每个服务商约 140~170 个样本，P99 实际约为第 2 慢的那一次，仅供参考。",
            "测试设定：国内北京/上海/深圳/成都发起；同模型各服务商同批次测试；无缓存。官网未公开输入输出长度，日志显示输入为几十到几百 token 的短 prompt，输出基本固定 1024 token；每服务商每 6 小时约 5 次请求。并发、量化未公开。",
            f"时间窗：{windows()['aiping']}。",
        ],
        "headers": ["模型", "AI Ping 条目", "服务商",
                    "TTFT P90 站点公布 (s)", "TTFT P50 (s)", "TTFT P75 (s)", "TTFT P90 (s)", "TTFT P95 (s)", "TTFT P99 (s)", "TTFT 均值 (s)",
                    "Decode TPS 均值 站点公布", "Decode TPS P50", "Decode TPS P75（慢尾）", "Decode TPS P90（慢尾）", "Decode TPS P95（慢尾）", "Decode TPS P99（慢尾）",
                    "样本数", "输入 token", "输出 token（众数）", "部署格式", "测试频率", "统计区间", "备注", "链接"],
        "formats": {**{i: "0.00" for i in range(3, 10)}, **{i: "0.0" for i in range(10, 16)}, 16: "0"},
        "rows": body,
    }


def section_caict():
    rows = [r for r in load("caict.csv") if r["measurement_window"] == "2026-08"]
    family = {"GLM 5.3": "GLM", "DeepSeek V4.1 Flash": "DeepSeek", "Kimi K3.1 Pro": "Kimi"}
    body = []
    for m in MODELS:
        if m not in family:  # report predates the model (e.g. GLM 5.4)
            continue
        seen = OrderedDict()
        for r in rows:
            md = r["model_display"]
            if not md.startswith(family[m]) or "（" in md:
                continue
            key = (md, r["provider"])
            if key not in seen or (num(seen[key]["ttft_s"]) is None and num(r["ttft_s"]) is not None):
                seen[key] = r
        is_target = lambda r: not r["notes"].startswith("非目标版本")
        for r in sorted(seen.values(), key=lambda r: (0 if is_target(r) else 1, -(num(r["throughput_tps"]) or 0))):
            src = re.search(r"出处：([^；]*)", r["notes"])
            period = "2026-08-14 ~ 2026-08-31（8 月中旬发布，约半月）" if "仅半月" in r["notes"] else "2026-08-01 ~ 2026-08-31（月均）"
            body.append([m, r["model_display"], r["provider"], num(r["ttft_s"]), num(r["throughput_tps"]), "未披露",
                         CAICT_FREQ, period, "是" if is_target(r) else "否（非目标版本）", src.group(1) if src else ""])
    return {
        "title": "中国信通院《大模型词元服务性能监测报告（2026年）》",
        "sheet": "信通院",
        "bullets": [
            "口径：TTFT = 请求开始→首个词元；TPS = 输出词元数/(RT−TTFT)，不含首词时间，即 Decode TPS；均为月均值（无分位数、无样本量）。",
            "测试设定：输入约 50~200 token 短文本（固定题库+随机干扰字符防缓存）；max_tokens 平台默认；流式；思考模式默认深度；正常公有负载；每日 5 个整点；国内（北京、广州等）+海外节点混合，未分节点。并发、量化未披露。",
            "时间窗：2026 年 8 月月均（报告覆盖 2026-01 ~ 2026-08，2026-10-23 发布）。原文：docs/sources/caict_token_service_perf_report_2026.pdf",
            "注意：报告不含 DeepSeek V4.1 Flash、Kimi K3.1 Pro；GLM 5.3 仅智谱官方。标注“非目标版本”的行是同系列替代版本，仅供参考。",
        ],
        "headers": ["目标模型", "报告中的版本", "平台", "TTFT 月均 (s)", "Decode TPS 月均 (tok/s)", "部署格式", "测试频率", "统计区间", "是否目标版本", "出处"],
        "formats": {3: "0.00", 4: "0.00"},
        "rows": body,
    }


def or_stats(notes):
    """Parse percentile stats that the OpenRouter collector stored in notes."""
    def series(pat):
        mt = re.search(pat + r"=([\d./]+)", notes)
        return [num(v) for v in mt.group(1).split("/")] if mt else [None] * 5
    ttft = [v / 1000 if v is not None else None for v in series(r"TTFT ms p50/p75/p90/p95/p99")]
    mean = re.search(r"TTFT mean ms=([\d.]+)", notes)
    tp = series(r"throughput tok/s p50/p75/p90/p95/p99")
    n_lat = re.search(r"n_latency=(\d+)", notes)
    n_tp = re.search(r"n_throughput=(\d+)", notes)
    return (ttft, num(mean.group(1)) / 1000 if mean else None, tp,
            int(n_lat.group(1)) if n_lat else None, int(n_tp.group(1)) if n_tp else None)


def section_openrouter():
    rows = load("openrouter.csv")
    disp = {"z-ai/glm-5.3": "GLM 5.3", "z-ai/glm-5.4": "GLM 5.4", "deepseek/deepseek-v4.1-flash": "DeepSeek V4.1 Flash",
            "deepseek/deepseek-v4.1-flash-1017": "DeepSeek V4.1 Flash", "moonshotai/kimi-k3.1-pro": "Kimi K3.1 Pro"}
    body = []
    for m in MODELS:
        sub = sorted((r for r in rows if disp.get(r["model_id"]) == m), key=lambda r: -(num(r["throughput_tps"]) or 0))
        for r in sub:
            ttft, ttft_mean, tp, n_lat, n_tp = or_stats(r["notes"])
            body.append([m, r["model_id"], r["provider"], r["endpoint_tag"], OR_FORMAT.get(r["quantization"], r["quantization"] or "未标注"),
                         *ttft, ttft_mean, *tp, n_lat, n_tp, OR_FREQ, or_period(r), r["url"]])
    return {
        "title": "OpenRouter",
        "sheet": "OpenRouter",
        "bullets": [
            "口径：TTFT = 请求发出→首 token；吞吐 = 输出token/(请求发出→响应结束)，含 TTFT，不是纯 Decode TPS；含推理 token；仅统计输出 >50 token 的请求。",
            "分位数：均为单个请求级别的分位数。TTFT 的 P99 = 最慢 1% 请求的首 token 时延；吞吐的 PXX 同样按“慢尾”方向排列，P99 = 最慢 1% 请求的吞吐（所以吞吐 P99 < P50）。OpenRouter 未发布吞吐均值。",
            "测试设定：真实用户流量，输入/输出长度、并发、地域均不固定、未公布。",
            f"时间窗：滚动最近 30 分钟（样本不足的端点吞吐回退 24 小时）；抓取 {rows[0]['retrieved_at_utc']}，属单一时刻快照。",
        ],
        "headers": ["模型", "OpenRouter 模型 id", "厂商", "端点", "部署格式（厂商自报）",
                    "TTFT P50 (s)", "TTFT P75 (s)", "TTFT P90 (s)", "TTFT P95 (s)", "TTFT P99 (s)", "TTFT 均值 (s)",
                    "吞吐 P50 (tok/s，含TTFT)", "吞吐 P75（慢尾）", "吞吐 P90（慢尾）", "吞吐 P95（慢尾）", "吞吐 P99（慢尾）",
                    "TTFT 样本数", "吞吐样本数", "测试频率", "统计区间", "链接"],
        "formats": {**{i: "0.000" for i in range(5, 11)}, **{i: "0.0" for i in range(11, 16)}, 16: "0", 17: "0"},
        "rows": body,
    }


def section_aa():
    rows = load("artificial_analysis.csv")
    body = []
    for m in MODELS:
        grp = OrderedDict()
        for r in rows:
            if not r["model_display"].startswith(m) or not r["input_tokens"]:
                continue
            v = re.search(r"AA variant: ([^\[;]*)", r["notes"])
            variant = v.group(1).strip() if v else r["model_display"]
            dep = "deprecated" in (r["measurement_window"] + r["notes"]).lower()
            grp.setdefault((variant, r["provider"], r["endpoint_tag"], r["url"], dep, r["retrieved_at_utc"]), {})[r["input_tokens"]] = r
        sub = []
        for (variant, prov, tag, url, dep, retrieved), d in grp.items():
            g = lambda k, f: num(d[k][f]) if k in d else None
            sub.append([m, variant, prov, tag,
                        g("1000", "ttft_s"), g("10000", "ttft_s"), g("100000", "ttft_s"),
                        g("1000", "throughput_tps"), g("10000", "throughput_tps"), g("100000", "throughput_tps"),
                        aa_fmt(d), "每 18 小时一轮（模型已弃用）" if dep else "每 6 小时一轮", aa_period(retrieved), url])
        body += sorted(sub, key=lambda b: -(b[7] or 0))
    return {
        "title": "Artificial Analysis",
        "sheet": "Artificial Analysis",
        "bullets": [
            "口径：TTFT = 请求发出→首 token（推理模型计首个推理 token）；Output Speed = 输出token(含推理)/整个请求时长，含 TTFT，不是纯 Decode TPS（100k 档受 prefill 拖累明显偏低）。",
            "测试设定：合成负载，输入约 1k / 10k / 100k token 三档；并发负载下测；测量点 GCP us-central1（美国），TTFT 含网络时延。",
            f"统计：每 6 小时一轮（已弃用模型每 18 小时）取中位数，再对过去 5 天各轮求平均；抓取 {rows[0]['retrieved_at_utc']}。",
            "AA 未发布 GLM-5.3 (Low) 与 DeepSeek 非推理模式的分厂商数据。多轮 agentic 与 headline 值见 data/raw/artificial_analysis.csv。",
        ],
        "headers": ["模型", "AA 变体", "厂商", "端点", "TTFT@1k (s)", "TTFT@10k (s)", "TTFT@100k (s)",
                    "速度@1k (tok/s，含TTFT)", "速度@10k", "速度@100k", "部署格式（AA 标注）", "测试频率", "统计区间", "链接"],
        "formats": {4: "0.00", 5: "0.00", 6: "0.00", 7: "0", 8: "0", 9: "0"},
        "rows": body,
    }


FORMAT_NOTES = [
    "模型格式说明：每张信源表都有两列格式信息——“官方权重格式”（模型厂商在 ModelScope 官方仓库发布的权重格式，依据 config.json 的 quantization_config，原文件存于 data/raw/official_configs/，汇总见 data/raw/model_formats.csv）与“部署格式”（该信源对各厂商实际部署格式的标注）。",
    "部署格式来源：OpenRouter 逐端点有 quantization 字段（厂商自报，未经核验，约 1/3 为 unknown）；AA 仅少数端点在名称中标注 FP4；AI Ping 未公开（其接口中的 precision 字段是约 0.8 的模型级评分，不是数值格式）；信通院报告未披露。",
    "BF16：16 位浮点，通常视为全精度基线。FP8（E4M3）：8 位浮点（4 位指数、3 位尾数），按块共享缩放因子。",
    "FP4 / MXFP4 / NVFP4：都是 4 位浮点（E2M1），区别在缩放方式。MXFP4（OCP 标准）每 32 个元素共享一个 2 的幂次缩放（E8M0）；NVFP4（NVIDIA Blackwell）每 16 个元素共享一个 FP8(E4M3) 缩放并另有张量级 FP32 缩放，粒度更细，精度通常更接近 FP8。OpenRouter 标为 fp4 的端点未说明是哪一种。",
    "注意：同名格式的量化范围可能不同（如只量化 MoE 专家 vs 全部 Linear）；部署格式低于官方格式（如官方 FP8 被再压到 FP4）可能影响输出质量与速度。",
]


def official_formats():
    fm = {r["model_display"]: r["summary"] for r in load("model_formats.csv")}
    return fm


def add_format_cols(s, dep_header, after_header, official_fn):
    """Insert 官方权重格式 after the model column and move the deployment-format column after `after_header`."""
    h = s["headers"]
    dep, after = h.index(dep_header), h.index(after_header)
    order = [i for i in range(len(h)) if i != dep]
    order.insert(order.index(after) + 1, dep)
    new_h = [h[order[0]], "官方权重格式"] + [h[i] for i in order[1:]]
    new_rows = [[r[order[0]], official_fn(r)] + [r[i] for i in order[1:]] for r in s["rows"]]
    pos = {old: (new + 1 if new > 0 else 0) for new, old in enumerate(order)}
    s["formats"] = {pos[k]: v for k, v in s["formats"].items()}
    s["headers"], s["rows"] = new_h, new_rows
    return s


def with_formats(sections):
    fm = official_formats()
    std = lambda r: fm[r[0]]
    for s in sections:
        if s["sheet"] == "AI Ping":
            add_format_cols(s, "部署格式", "服务商", std)
        elif s["sheet"] == "信通院":
            add_format_cols(s, "部署格式", "平台",
                            lambda r: fm[r[0]] if r[8] == "是" else f"未核查（报告版本 {r[1]} 非目标版本）")
        elif s["sheet"] == "OpenRouter":
            add_format_cols(s, "部署格式（厂商自报）", "端点", std)
        elif s["sheet"] == "Artificial Analysis":
            add_format_cols(s, "部署格式（AA 标注）", "端点", std)
    return sections


SECTIONS = (section_aiping, section_caict, section_openrouter, section_aa)


def md_table(headers, rows):
    def cell(v, fmt):
        if v is None or v == "":
            return "—" if fmt else ""
        if fmt and isinstance(v, float):
            nd = len(fmt.split(".")[1]) if "." in fmt else 0
            return f"{v:.{nd}f}"
        return str(v).replace("|", "\\|")
    lines = ["| " + " | ".join(h for h, _ in headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(cell(v, f) for v, (_, f) in zip(r, headers)) + " |" for r in rows]
    return "\n".join(lines)


def write_md(sections):
    lines = [
        "# 推理性能数据汇总（按信源分开，不做跨信源比较）",
        "",
        "> 由 `scripts/build_summary.py` 从 `data/raw/*.csv` 生成，请勿手改。各信源测试设定不同，**绝对值不可跨信源比较**。",
        "> “Decode TPS” 仅指不含 TTFT 的口径（AI Ping、信通院）；OpenRouter 与 AA 的吞吐含 TTFT，单独标注。",
        "",
        md_table([(h, None) for h in OVERVIEW_HEADERS], overview_rows()),
        "",
    ] + [f"- {n}" for n in FORMAT_NOTES] + [""]
    fm = official_formats()
    for s in sections:
        lines += [f"## {s['title']}", ""] + [f"- {b}" for b in s["bullets"]] + [""]
        # model column and link column are dropped in markdown; one table per model
        if not s.get("split", True):
            lines += [md_table([(h, None) for h in s["headers"]], s["rows"]), ""]
            continue
        keep = [i for i, h in enumerate(s["headers"]) if i != 0 and h not in ("链接", "官方权重格式")]
        headers = [(s["headers"][i], s["formats"].get(i)) for i in keep]
        for m in MODELS:
            sub = [[r[i] for i in keep] for r in s["rows"] if r[0] == m]
            lines += [f"### {m}（官方权重格式：{fm[m]}）", "", md_table(headers, sub), ""]
    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {OUT_MD}")


def write_xlsx(sections):
    bold = Font(bold=True)
    head_fill = PatternFill("solid", fgColor="DDEBF7")
    wrap = Alignment(wrap_text=True, vertical="top")
    wb = Workbook()

    ws = wb.active
    ws.title = "说明"
    ws.append(["推理性能数据汇总（按信源分表，不做跨信源比较）"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append(["各信源测试设定不同，绝对值不可跨信源比较。“Decode TPS” 仅指不含 TTFT 的口径（AI Ping、信通院）；OpenRouter 与 AA 的吞吐含 TTFT。"])
    ws.append(["由 scripts/build_summary.py 从 data/raw/*.csv 生成。"])
    ws.append([])
    ws.append(OVERVIEW_HEADERS)
    for c in ws[ws.max_row]:
        c.font, c.fill = bold, head_fill
    for r in overview_rows():
        ws.append(r)
        for c in ws[ws.max_row]:
            c.alignment = wrap
    ws.append([])
    for n in FORMAT_NOTES:
        ws.append([n])
    for i, w in enumerate([22, 26, 34, 24, 26, 36, 44, 30, 34], 1):
        ws.column_dimensions[get_column_letter(i)].width = w

    for s in sections:
        ws = wb.create_sheet(s["sheet"])
        ws.append([s["title"]])
        ws["A1"].font = Font(bold=True, size=13)
        for b in s["bullets"]:
            ws.append([b])
        ws.append([])
        ws.append(s["headers"])
        header_row = ws.max_row
        for c in ws[header_row]:
            c.font, c.fill, c.alignment = bold, head_fill, wrap
        for r in s["rows"]:
            ws.append(r)
            if not s.get("split", True):
                for c in ws[ws.max_row]:
                    c.alignment = wrap
        for col, fmt in s["formats"].items():
            for (c,) in ws.iter_rows(min_row=header_row + 1, min_col=col + 1, max_col=col + 1):
                c.number_format = fmt
        for i, h in enumerate(s["headers"], 1):
            width = max([len(str(h))] + [len(str(r[i - 1] or "")) for r in s["rows"]])
            ws.column_dimensions[get_column_letter(i)].width = min(max(width + 2, 10), 50)
        ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
        ws.auto_filter.ref = f"A{header_row}:{get_column_letter(len(s['headers']))}{ws.max_row}"

    for name in ("aiping", "caict", "openrouter", "artificial_analysis"):
        with open(RAW / f"{name}.csv", encoding="utf-8") as f:
            data = list(csv.reader(f))
        ws = wb.create_sheet(f"原始_{name}"[:31])
        for i, row in enumerate(data):
            ws.append([num(v) if i and num(v) is not None and k in (7, 9) else v for k, v in enumerate(row)])
        for c in ws[1]:
            c.font, c.fill = bold, head_fill
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions

    wb.save(OUT_XLSX)
    print(f"wrote {OUT_XLSX}")


def main():
    sections = with_formats([f() for f in SECTIONS])
    write_md(sections)
    if Workbook is None:
        print("openpyxl not installed; skipped xlsx (use .venv/bin/python)")
    else:
        write_xlsx(sections)


if __name__ == "__main__":
    main()
