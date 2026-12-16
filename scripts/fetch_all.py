"""Refresh the per-source CSVs in data/raw/ for every target model from AI Ping, OpenRouter and
Artificial Analysis. Run daily by .github/workflows/pages.yml; also runnable locally:

    python3 scripts/fetch_all.py        # honours HTTPS_PROXY

Each (source, model entry) is fetched independently. Rows of an entry are replaced only when its
fetch succeeds and yields data; otherwise the previous rows are kept and the script exits 1 after
writing everything that did succeed. CAICT (a one-off PDF report) is not refreshed.
"""
import csv
import gzip
import json
import re
import sys
import time
import urllib.request
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
LOGS = RAW / "aiping_snapshot" / "request_logs_v1"
COLS = ["source", "model_display", "model_id", "provider", "endpoint_tag", "region", "quantization",
        "ttft_s", "ttft_stat", "throughput_tps", "throughput_stat", "throughput_def", "input_tokens",
        "output_tokens", "concurrency", "measurement_window", "retrieved_at_utc", "url", "notes"]
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130 Safari/537.36"

# (model_display, entry id on the source site). Several entries may map to one target model.
AIPING = [("GLM 5.3", "GLM-5.3"), ("GLM 5.4", "GLM-5.4"),
          ("DeepSeek V4.1 Flash", "DeepSeek-V4.1-Flash"), ("DeepSeek V4.1 Flash", "DeepSeek-V4.1-Flash-1017"),
          ("Kimi K3.1 Pro", "Kimi-K3.1-Pro"), ("Kimi K3.1 Pro", "Kimi-K3.1-Pro-Highspeed")]
OPENROUTER = [("GLM 5.3", "z-ai/glm-5.3"), ("GLM 5.4", "z-ai/glm-5.4"),
              ("DeepSeek V4.1 Flash", "deepseek/deepseek-v4.1-flash"),
              ("DeepSeek V4.1 Flash (snapshot 1017)", "deepseek/deepseek-v4.1-flash-1017"),
              ("Kimi K3.1 Pro", "moonshotai/kimi-k3.1-pro")]
# AA's bare "deepseek-v4-1-flash" slug floats to the newest snapshot (1214 since 2026-12-14); pin the tracked 09-10 release
AA = [("GLM 5.3", "glm-5-3"), ("GLM 5.4", "glm-5-4"), ("DeepSeek V4.1 Flash", "deepseek-v4-1-flash-0910"),
      ("DeepSeek V4.1 Flash 1017", "deepseek-v4-1-flash-1017"), ("Kimi K3.1 Pro", "kimi-k3-1-pro")]
# fields of AI Ping's per-request logs that build_summary.py needs; the rest is dropped to keep the repo small
LOG_FIELDS = ("status_code", "created_at", "time_to_first_token", "output_throughput", "input_tokens", "output_tokens")


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def http(url, body=None, tries=5):
    data = json.dumps(body).encode() if body is not None else None
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read().decode("utf-8")
        except Exception as e:  # network is flaky; retry
            last = e
            time.sleep(3 * (i + 1))
    raise RuntimeError(f"fetch failed: {url}: {last}")


def fmt(x):
    if x is None:
        return ""
    if isinstance(x, float):
        return f"{x:.4f}".rstrip("0").rstrip(".")
    return str(x)


def refresh(csv_name, entries, fetch_entry, url_of):
    """Fetch every entry; rows (keyed by `url`) of a failed entry are carried over from the old CSV. Returns failures."""
    path = RAW / csv_name
    with open(path, encoding="utf-8") as f:
        old = list(csv.DictReader(f))
    out, failed = [], []
    for display, entry in entries:
        url = url_of(entry)
        try:
            rows = fetch_entry(display, entry, url)
            if not any(r["ttft_s"] or r["throughput_tps"] for r in rows):
                raise RuntimeError("no rows with data")
            print(f"{csv_name}: {entry}: {len(rows)} rows")
        except Exception as e:
            rows = [r for r in old if r["url"] == url]
            failed.append(f"{csv_name}: {entry}: {e}")
            print(f"{csv_name}: {entry}: FAILED ({e}); kept {len(rows)} previous rows", file=sys.stderr)
        out += rows
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows(out)
    return failed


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
def aiping_entry(display, entry, url):
    base = "https://aiping.cn/api/v1"
    t_sf = now()
    sf = json.loads(http(f"{base}/maashub/supplier/filter", {"model_series": entry, "offset": 0, "size": 200}))
    sups = sf["data"]["array_data"]
    latest = sf["data"].get("latest_time") or ""
    ids = [s["id"] for s in sups]
    t_v2 = now()
    v2t = json.loads(http(f"{base}/entry_sys/maas/testing/format/ttft/v2", {"model_id": ids, "time_window": "week"}))
    v2p = json.loads(http(f"{base}/entry_sys/maas/testing/format/throughput/v2", {"model_id": ids, "time_window": "week"}))
    t_v1 = now()
    v1 = json.loads(http(f"{base}/entry_sys/maas/testing/format/throughput", {"model_id": ids, "time_window": "week"}))
    times = v1["data"]["times"]
    for v in v1["data"]["format_logs"].values():
        v["logs"] = [{k: x.get(k) for k in LOG_FIELDS} for x in v["logs"]]

    common = dict(source="AI Ping (aiping.cn)", model_display=display,
                  endpoint_tag=f"AI Ping 模型条目 {entry}",
                  region="测试发起地：北京/上海/深圳/成都（汇总值，未按地域拆分）", quantization="",
                  throughput_def="(输出token数-1)/(收到最终token时间-收到首token时间)；不含TTFT（仅解码阶段）",
                  input_tokens="", output_tokens="", concurrency="", url=url)
    tail = "输入/输出token长度、并发数官网未公开，留空；量化/精度未公开，留空；思考/非思考模式未标注（官网：推理模型TTFT计到首个reason token）"
    rows = []
    v2t_by = {x["supplier_id"]: x for x in v2t["data"]}
    v2p_by = {x["supplier_id"]: x for x in v2p["data"]}
    for s in sups:
        mid = s.get("model_name") or entry
        rows.append(dict(common, model_id=mid, provider=s["supplier_name"], ttft_s=fmt(s.get("time_to_first_token")),
                         ttft_stat="P90（最近6小时测试数据）", throughput_tps=fmt(s.get("throughput")),
                         throughput_stat="算术平均（最近6小时测试数据）",
                         measurement_window=f"最近6小时；数据最后更新 {latest}（北京时间，接口 latest_time）", retrieved_at_utc=t_sf,
                         notes=f"来源：模型详情页“服务商数据”表（接口 /api/v1/maashub/supplier/filter）；maas_id={s['id']}；supplier_id={s['supplier_id']}；可靠性(近6小时)={s.get('availability')}；{tail}"))
        t, p = v2t_by.get(s["supplier_id"]), v2p_by.get(s["supplier_id"])
        if not (t and p and t.get("p90_val_data")):
            continue
        series = t["p90_val_data"]
        rows.append(dict(common, model_id=mid, provider=s["supplier_name"], ttft_s=fmt(t["p90_ttft"]), ttft_stat="P90（近7日测试数据）",
                         throughput_tps=fmt(p["avg_output"]), throughput_stat="算术平均（近7日测试数据）",
                         measurement_window=f"近7日；序列 {series[0]['time']} ~ {series[-1]['time']}（6小时粒度）",
                         retrieved_at_utc=t_v2,
                         notes=f"来源：模型详情页延迟/吞吐折线图汇总（接口 /api/v1/entry_sys/maas/testing/format/{{ttft,throughput}}/v2, time_window=week）；maas_id={s['id']}；supplier_id={s['supplier_id']}；TTFT 6小时粒度序列点数={len(series)}；逐请求日志抓取 {t_v1}，日志区间 {times[0]} ~ {times[-1]}；{tail}"))
    if not any(r["ttft_stat"].startswith("P90（近7日") for r in rows):
        raise RuntimeError("no 7-day series")
    # mtime=0 keeps the gzip byte-identical when the data is unchanged
    with open(LOGS / f"v1throughput_week_{entry}.json.gz", "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz:
        gz.write(json.dumps(v1, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    return rows


# ---------------------------------------------------------------- OpenRouter
def openrouter_entry(display, mid, url):
    t = now()
    html = http(url)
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
            source="OpenRouter", model_display=display, model_id=mid,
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
            retrieved_at_utc=t, url=url, notes="; ".join(notes)))
    return rows


# ---------------------------------------------------------------- Artificial Analysis
def aa_variant(slug, page_slug, titles, slugs):
    """Chart title ("<Model> (Max)") of a hostModels group. Non-default variants have the slug
    "<page slug>-<effort>"; the page's own slug gets the one title no other group claims."""
    by_slug = {}
    for t in titles:
        m = re.search(r"\(([^)]*)\)\s*$", t)
        if m:
            by_slug[page_slug + "-" + re.sub(r"[^a-z0-9]+", "-", m.group(1).lower()).strip("-")] = t
    if slug in by_slug:
        return by_slug[slug]
    rest = [t for t in titles if t not in [by_slug.get(x) for x in slugs]]
    return rest[0] if slug == page_slug and len(rest) == 1 else slug


def aa_entry(display, page_slug, url):
    t = now()
    html = http(url)
    text = rsc_text(html)
    titles = sorted(set(re.findall(r'"titleNode":"Output Speed: ([^"]+)"', text)))
    deprecated = "This model is deprecated" in html
    window = "AA methodology: runs every 6h, per-run median, averaged over runs in past 5 days (page shows no explicit date)"
    if deprecated:
        window += "; deprecated model: runs every 18h instead of 6h per page notice"
    groups = OrderedDict()
    for arr in find_all(text, "hostModels"):
        for h in arr:
            groups.setdefault(h["model"]["slug"], OrderedDict()).setdefault(h["slug"], h)
    rows = []
    quant_re = re.compile(r"^(FP\d+|BF16|FP16|INT\d+|NVFP4|MXFP4|W\d+A\d+)$", re.I)
    stat = "AA mean of per-run medians (5d), "
    for slug, hosts in groups.items():
        variant = aa_variant(slug, page_slug, titles, list(groups))
        for h in hosts.values():
            label = h["host"].get("label") or h["host"]["name"]
            m = re.match(r"^(.*?)\s*\((.*)\)\s*$", label)
            prov, tags = (m.group(1), [x.strip() for x in m.group(2).split(",")]) if m else (label, [])
            quant = ";".join(x for x in tags if quant_re.match(x))
            etag = "|".join(filter(None, [h.get("hostApiId"), ",".join(x for x in tags if not quant_re.match(x))]))
            head = h.get("headline") or {}
            note = (f"AA variant: {variant}; AA endpoint slug={h['slug']}; host label=\"{label}\"; "
                    f"endpointErrorRate={fmt(head.get('endpointErrorRate'))}; headline TTFAT={fmt(head.get('timeToFirstAnswerToken'))}s")
            wl = h.get("workloads") or {}
            kinds = [(k, wl.get(k) or {}, str(n), stat + "this workload") for k, n in (("1k", 1000), ("10k", 10000), ("100k", 100000))]
            kinds += [("multi-turn", h.get("multiTurn") or {}, "", stat + "multi-turn"),
                      ("headline", head, "", "AA headline average across workloads")]
            for k, w, inp, st in kinds:
                rows.append(dict(
                    source="artificial_analysis", model_display=display, model_id=f"aa:{slug}",
                    provider=prov, endpoint_tag=etag, region="", quantization=quant,
                    ttft_s=fmt(w.get("timeToFirstToken")), ttft_stat=st,
                    throughput_tps=fmt(w.get("outputSpeed")), throughput_stat=st,
                    throughput_def="AA Output Speed = output tokens (incl. reasoning tokens) / total request time incl. TTFT (end-to-end), tok/s",
                    input_tokens=inp, output_tokens="", concurrency="", measurement_window=window,
                    retrieved_at_utc=t, url=url, notes=f"{note}; workload={k}" + ("" if w else "; workload missing on page")))
    return rows


def main():
    LOGS.mkdir(parents=True, exist_ok=True)
    failed = refresh("aiping.csv", AIPING, aiping_entry, lambda e: f"https://aiping.cn/model?model_series={e}")
    failed += refresh("openrouter.csv", OPENROUTER, openrouter_entry, lambda e: f"https://openrouter.ai/{e}/providers")
    failed += refresh("artificial_analysis.csv", AA, aa_entry, lambda e: f"https://artificialanalysis.ai/models/{e}/providers")
    if failed:
        print("\nNOT refreshed (previous rows kept):\n  " + "\n  ".join(failed), file=sys.stderr)
        sys.exit(1)
    print("all sources refreshed")


if __name__ == "__main__":
    main()