"""Fetch GLM 5.4 performance data from AI Ping, OpenRouter and Artificial Analysis and append it
to the per-source CSVs in data/raw/ (same row formats as the original GLM 5.3 collection).

Idempotent: existing "GLM 5.4" rows are replaced. Uses the shell's HTTPS_PROXY for foreign sites.
Run: python3 scripts/fetch_glm54.py
"""
import csv
import gzip
import json
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
SNAP = RAW / "glm54_snapshot"
MODEL = "GLM 5.4"
COLS = ["source", "model_display", "model_id", "provider", "endpoint_tag", "region", "quantization",
        "ttft_s", "ttft_stat", "throughput_tps", "throughput_stat", "throughput_def", "input_tokens",
        "output_tokens", "concurrency", "measurement_window", "retrieved_at_utc", "url", "notes"]
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130 Safari/537.36"


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def http(url, body=None, tries=5):
    data = json.dumps(body).encode() if body is not None else None
    last = None
    for _ in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=90) as r:
                return r.read().decode("utf-8")
        except Exception as e:  # network is flaky; retry
            last = e
    raise RuntimeError(f"fetch failed: {url}: {last}")


def fmt(x):
    if x is None:
        return ""
    if isinstance(x, float):
        return f"{x:.4f}".rstrip("0").rstrip(".")
    return str(x)


def replace_rows(csv_name, new_rows):
    path = RAW / csv_name
    with open(path, encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["model_display"] != MODEL]
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows + new_rows)
    print(f"{csv_name}: +{len(new_rows)} rows for {MODEL}")


def rsc_text(html):
    out = []
    for m in re.finditer(r'self\.__next_f\.push\((\[.*?\])\)</script>', html, re.S):
        try:
            arr = json.loads(m.group(1))
        except ValueError:
            continue
        if len(arr) > 1 and isinstance(arr[1], str):
            out.append(arr[1])
    return "".join(out)


def find_all(text, key):
    dec = json.JSONDecoder()
    res = []
    for m in re.finditer(re.escape('"%s":' % key), text):
        try:
            res.append(dec.raw_decode(text, m.end())[0])
        except ValueError:
            pass
    return res


# ---------------------------------------------------------------- AI Ping
def aiping():
    base = "https://aiping.cn/api/v1"
    t_sf = now()
    sf = json.loads(http(f"{base}/maashub/supplier/filter", {"model_series": "GLM-5.4"}))
    sups = sf["data"]["array_data"]
    ids = [s["id"] for s in sups]
    t_v2 = now()
    v2t = json.loads(http(f"{base}/entry_sys/maas/testing/format/ttft/v2", {"model_id": ids, "time_window": "week"}))
    v2p = json.loads(http(f"{base}/entry_sys/maas/testing/format/throughput/v2", {"model_id": ids, "time_window": "week"}))
    t_v1 = now()
    v1p = http(f"{base}/entry_sys/maas/testing/format/throughput", {"model_id": ids, "time_window": "week"})
    v1t = http(f"{base}/entry_sys/maas/testing/format/ttft", {"model_id": ids, "time_window": "week"})
    snap = RAW / "aiping_snapshot"
    json.dump(sf, open(snap / "sf_GLM-5.4.json", "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(v2t, open(snap / "v2ttft_GLM-5.4.json", "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(v2p, open(snap / "v2throughput_GLM-5.4.json", "w", encoding="utf-8"), ensure_ascii=False)
    logs_dir = snap / "request_logs_v1"
    with gzip.open(logs_dir / "v1throughput_week_GLM-5.4.json.gz", "wt", encoding="utf-8") as f:
        f.write(v1p)
    with gzip.open(logs_dir / "v1ttft_week_GLM-5.4.json.gz", "wt", encoding="utf-8") as f:
        f.write(v1t)
    times = json.loads(v1p)["data"]["times"]

    common = dict(source="AI Ping (aiping.cn)", model_display=MODEL, model_id="glm-5.4",
                  endpoint_tag="AI Ping 模型条目 GLM-5.4",
                  region="测试发起地：北京/上海/深圳/成都（汇总值，未按地域拆分）", quantization="",
                  throughput_def="(输出token数-1)/(收到最终token时间-收到首token时间)；不含TTFT（仅解码阶段）",
                  input_tokens="", output_tokens="", concurrency="",
                  url="https://aiping.cn/model?model_series=GLM-5.4")
    tail = "输入/输出token长度、并发数官网未公开，留空；量化/精度未公开，留空；思考/非思考模式未标注（官网：推理模型TTFT计到首个reason token）"
    rows = []
    v2t_by = {x["supplier_id"]: x for x in v2t["data"]}
    v2p_by = {x["supplier_id"]: x for x in v2p["data"]}
    for s in sups:
        rows.append(dict(common, provider=s["supplier_name"], ttft_s=fmt(s.get("time_to_first_token")),
                         ttft_stat="P90（最近6小时测试数据）", throughput_tps=fmt(s.get("throughput")),
                         throughput_stat="算术平均（最近6小时测试数据）",
                         measurement_window="最近6小时（抓取时最新一次数据）", retrieved_at_utc=t_sf,
                         notes=f"来源：模型详情页“服务商数据”表（接口 /api/v1/maashub/supplier/filter）；maas_id={s['id']}；supplier_id={s['supplier_id']}；可靠性(近6小时)={s.get('availability')}；{tail}"))
        t, p = v2t_by.get(s["supplier_id"]), v2p_by.get(s["supplier_id"])
        if not (t and p):
            continue
        series = t["p90_val_data"]
        rows.append(dict(common, provider=s["supplier_name"], ttft_s=fmt(t["p90_ttft"]), ttft_stat="P90（近7日测试数据）",
                         throughput_tps=fmt(p["avg_output"]), throughput_stat="算术平均（近7日测试数据）",
                         measurement_window=f"近7日；序列 {series[0]['time']} ~ {series[-1]['time']}（6小时粒度）",
                         retrieved_at_utc=t_v2,
                         notes=f"来源：模型详情页延迟/吞吐折线图汇总（接口 /api/v1/entry_sys/maas/testing/format/{{ttft,throughput}}/v2, time_window=week）；maas_id={s['id']}；supplier_id={s['supplier_id']}；TTFT 6小时粒度序列点数={len(series)}；逐请求日志抓取 {t_v1}，日志区间 {times[0]} ~ {times[-1]}；{tail}"))
    replace_rows("aiping.csv", rows)


# ---------------------------------------------------------------- OpenRouter
def openrouter():
    mid = "z-ai/glm-5.4"
    t = now()
    html = http(f"https://openrouter.ai/{mid}/providers")
    with gzip.open(SNAP / "openrouter_providers.html.gz", "wt", encoding="utf-8") as f:
        f.write(html)
    parts = [json.loads(m.group(1)) for m in re.finditer(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', html)]
    rsc = "".join(parts)
    dec = json.JSONDecoder()
    found = {}
    for m in re.finditer(r'\{"id":"[0-9a-f-]{36}","name":"', rsc):
        try:
            obj = dec.raw_decode(rsc, m.start())[0]
        except ValueError:
            continue
        if isinstance(obj, dict) and "stats" in obj and "provider_name" in obj:
            found.setdefault(obj["id"], obj)
    rows = []
    for e in found.values():
        s = e["stats"] or {}
        tw, lw = s.get("throughput_window_minutes"), s.get("window_minutes")
        tw_txt = "last 30 min" if tw == 30 else ("last 24 h (fallback: <50 qualifying responses in 30 min)" if tw == 1440 else f"{tw} min")
        notes = [
            f"permaslug={e.get('model_variant_permaslug') or ''}",
            f"provider_model_id={e.get('provider_model_id')}",
            f"service_tier={e.get('derived_service_tier') or 'standard/none'}",
            "TTFT ms p50/p75/p90/p95/p99=" + "/".join(fmt(s.get(k)) for k in ["p50_latency", "p75_latency", "p90_latency", "p95_latency", "p99_latency"]),
            f"TTFT mean ms={fmt(s.get('mean_latency'))}",
            "throughput tok/s p50/p75/p90/p95/p99=" + "/".join(fmt(s.get(k)) for k in ["p50_throughput", "p75_throughput", "p90_throughput", "p95_throughput", "p99_throughput"]) + " (pXX = percentile of per-request values; higher pXX = slower tail)",
            f"n_latency={s.get('latency_request_count')}",
            f"n_throughput={s.get('throughput_request_count')}",
            "no E2E/output-token fields published per endpoint -> pure decode TPS not derivable",
        ]
        if tw == 1440:
            notes.append("throughput uses 24h fallback window")
        lat = s.get("p50_latency")
        rows.append(dict(
            source="OpenRouter", model_display=MODEL, model_id=mid,
            provider=e.get("provider_display_name") or e.get("provider_name"),
            endpoint_tag=e.get("provider_slug") or "", region=e.get("provider_region") or "",
            quantization=e.get("quantization") or "",
            ttft_s=fmt(lat / 1000) if isinstance(lat, (int, float)) else "",
            ttft_stat="p50 (median) per-request TTFT, real user traffic",
            throughput_tps=fmt(s.get("p50_throughput")),
            throughput_stat=f"p50 per-request throughput, real user traffic, {tw_txt}",
            throughput_def="OpenRouter 'Throughput': output tokens/sec measured from request sent to end of response (INCLUDES TTFT); includes reasoning tokens; only responses with >50 output tokens",
            input_tokens="", output_tokens="", concurrency="",
            measurement_window=f"rolling; TTFT window={lw} min; throughput window={tw} min",
            retrieved_at_utc=t, url=f"https://openrouter.ai/{mid}/providers", notes="; ".join(notes)))
    replace_rows("openrouter.csv", rows)


# ---------------------------------------------------------------- Artificial Analysis
def artificial_analysis():
    slug = "glm-5-4"
    url = f"https://artificialanalysis.ai/models/{slug}/providers"
    t = now()
    html = http(url)
    with gzip.open(SNAP / "aa_providers.html.gz", "wt", encoding="utf-8") as f:
        f.write(html)
    text = rsc_text(html)
    variant = (sorted(set(re.findall(r'"titleNode":"Output Speed: ([^"]+)"', text))) or ["GLM-5.4"])[0]
    deprecated = "This model is deprecated" in html
    window = "AA methodology: runs every 6h, per-run median, averaged over runs in past 5 days (page shows no explicit date)"
    if deprecated:
        window += "; deprecated model: runs every 18h instead of 6h per page notice"
    rows = []
    quant_re = re.compile(r"^(FP\d+|BF16|FP16|INT\d+|NVFP4|MXFP4|W\d+A\d+)$", re.I)
    for h in find_all(text, "hostModels")[0]:
        label = h["host"].get("label") or h["host"]["name"]
        m = re.match(r"^(.*?)\s*\((.*)\)\s*$", label)
        prov, tags = (m.group(1), [x.strip() for x in m.group(2).split(",")]) if m else (label, [])
        quant = ";".join(x for x in tags if quant_re.match(x))
        etag = "|".join(filter(None, [h.get("hostApiId"), ",".join(x for x in tags if not quant_re.match(x))]))
        wl = h.get("workloads") or {}
        for k, inp in (("1k", 1000), ("10k", 10000), ("100k", 100000)):
            w = wl.get(k) or {}
            rows.append(dict(
                source="artificial_analysis", model_display=MODEL, model_id=f"aa:{h['model']['slug']} (OpenRouter: z-ai/glm-5.4)",
                provider=prov, endpoint_tag=etag, region="", quantization=quant,
                ttft_s=fmt(w.get("timeToFirstToken")), ttft_stat="AA mean of per-run medians (5d), this workload",
                throughput_tps=fmt(w.get("outputSpeed")), throughput_stat="AA mean of per-run medians (5d), this workload",
                throughput_def="AA Output Speed = output tokens (incl. reasoning tokens) / total request time incl. TTFT (end-to-end), tok/s",
                input_tokens=str(inp), output_tokens="", concurrency="", measurement_window=window,
                retrieved_at_utc=t, url=url,
                notes=f"AA variant: {variant} [only variant with provider perf on page]; AA endpoint slug={h['slug']}; host label=\"{label}\"; workload={k}"
                      + ("" if w else "; workload missing on page")))
    replace_rows("artificial_analysis.csv", rows)


# ---------------------------------------------------------------- official weight format
def official_format():
    repo = "ZhipuAI/GLM-5.4"
    try:
        cfg_txt = http(f"https://www.modelscope.cn/models/{repo}/resolve/master/config.json", tries=2)
    except RuntimeError as e:
        # as of 2026-12-09 no public weights: ModelScope 404; HF zai-org/GLM-5.4 returns 401, same as a nonexistent repo; AA lists it as Proprietary
        print("GLM-5.4 official weights not public:", e)
        return None
    cfg = json.loads(cfg_txt)
    (RAW / "official_configs" / "ZhipuAI_GLM-5.4.config.json").write_text(cfg_txt, encoding="utf-8")
    q = cfg.get("quantization_config") or (cfg.get("text_config") or {}).get("quantization_config")
    print("GLM-5.4 torch_dtype:", cfg.get("torch_dtype") or cfg.get("dtype"))
    print("GLM-5.4 quantization_config:", json.dumps(q, ensure_ascii=False)[:600])
    return q


def main():
    SNAP.mkdir(exist_ok=True)
    aiping()
    openrouter()
    artificial_analysis()
    official_format()


if __name__ == "__main__":
    main()
