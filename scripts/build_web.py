"""Build web/index.html: interactive TPS (x) vs TTFT (y) scatter, split by source / model / format / context length.

Reuses the per-source tables from build_summary.py so the web view and the Excel always agree.
Run: python3 scripts/build_web.py   (no third-party deps)
"""
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_summary as bs  # noqa: E402

ROOT = bs.ROOT
TEMPLATE = ROOT / "web" / "template.html"
OUT = ROOT / "web" / "index.html"


CATEGORIES = ["国内云厂商", "国内模型原厂", "国内 MaaS / 算力平台", "海外"]


def provider_regions():
    with open(ROOT / "data" / "provider_regions.csv", encoding="utf-8") as f:
        return {r["provider"]: r for r in csv.DictReader(f)}


def as_dicts(section):
    h = section["headers"]
    return [dict(zip(h, r)) for r in section["rows"]]


def fmt_family(label):
    """Map a deployment-format label to (family, subtype) for colour + shape encoding."""
    s = (label or "").upper()
    if "未细分" in s:
        return "4bit", "FP4（未细分）"
    if "NVFP4" in s:
        return "4bit", "NVFP4"
    if "MXFP4" in s:
        return "4bit", "MXFP4"
    if "FP4" in s:
        return "4bit", "FP4（未细分）"
    if "FP8" in s:
        return "8bit", "FP8"
    if "BF16" in s:
        return "16bit", "BF16"
    return "unknown", "未标注 / 未公开"


def rec(source, model, entry, provider, endpoint, official, deploy, scenario, ttft, tps, n, window, freq, url,
        note="", target=True):
    fam, sub = fmt_family(deploy)
    clean = lambda d: {k: v for k, v in d.items() if v is not None}
    return {
        "source": source, "model": model, "entry": entry, "provider": provider, "endpoint": endpoint,
        "official": official, "deploy": deploy or "", "family": fam, "subtype": sub, "scenario": scenario,
        "ttft": clean(ttft), "tps": clean(tps), "n": n, "window": window, "freq": freq, "url": url,
        "note": note or "", "target": target,
    }


def build():
    sections = {s["sheet"]: s for s in bs.with_formats([f() for f in bs.SECTIONS])}
    out = []

    for r in as_dicts(sections["AI Ping"]):
        out.append(rec(
            "AI Ping", r["模型"], r["AI Ping 条目"], r["服务商"], "", r["官方权重格式"], r["部署格式"],
            "短输入 / 输出 1024",
            {"p50": r["TTFT P50 (s)"], "p75": r["TTFT P75 (s)"], "p90": r["TTFT P90 (s)"], "p95": r["TTFT P95 (s)"],
             "p99": r["TTFT P99 (s)"], "mean": r["TTFT 均值 (s)"], "site": r["TTFT P90 站点公布 (s)"]},
            {"mean": r["Decode TPS 均值 站点公布"], "p50": r["Decode TPS P50"], "p75": r["Decode TPS P75（慢尾）"],
             "p90": r["Decode TPS P90（慢尾）"], "p95": r["Decode TPS P95（慢尾）"], "p99": r["Decode TPS P99（慢尾）"]},
            r["样本数"], r["统计区间"], r["测试频率"], r["链接"],
            "；".join(x for x in [f"输入 token {r['输入 token']}", f"输出 token {r['输出 token（众数）']}", r["备注"] or ""] if x)))

    # 信通院 is kept in the Excel summary but not shown on the web page (user decision 2026-12-09)

    for r in as_dicts(sections["OpenRouter"]):
        out.append(rec(
            "OpenRouter", r["模型"], r["OpenRouter 模型 id"].split("/")[-1], r["厂商"], r["端点"], r["官方权重格式"],
            r["部署格式（厂商自报）"], "真实流量（长度不固定）",
            {"p50": r["TTFT P50 (s)"], "p75": r["TTFT P75 (s)"], "p90": r["TTFT P90 (s)"], "p95": r["TTFT P95 (s)"],
             "p99": r["TTFT P99 (s)"], "mean": r["TTFT 均值 (s)"]},
            {"p50": r["吞吐 P50 (tok/s，含TTFT)"], "p75": r["吞吐 P75（慢尾）"], "p90": r["吞吐 P90（慢尾）"],
             "p95": r["吞吐 P95（慢尾）"], "p99": r["吞吐 P99（慢尾）"]},
            r["TTFT 样本数"], r["统计区间"], r["测试频率"], r["链接"]))

    for r in as_dicts(sections["Artificial Analysis"]):
        for k, label in (("1k", "输入 1k token"), ("10k", "输入 10k token"), ("100k", "输入 100k token")):
            ttft, tps = r[f"TTFT@{k} (s)"], r["速度@1k (tok/s，含TTFT)" if k == "1k" else f"速度@{k}"]
            if ttft is None or not tps:  # workload not measured for this endpoint (AA publishes speed 0 / no TTFT)
                continue
            out.append(rec(
                "Artificial Analysis", r["模型"], r["AA 变体"].split(" = ")[-1], r["厂商"], r["端点"], r["官方权重格式"],
                r["部署格式（AA 标注）"], label, {"mean": ttft}, {"mean": tps},
                None, r["统计区间"], r["测试频率"], r["链接"]))
    regions = provider_regions()
    for r in out:
        reg = regions.get(r["provider"])
        r["category"] = reg["category"] if reg else "海外"
        r["company"] = reg["company"] if reg else ""
        r["catNote"] = (reg or {}).get("note", "")
    return out


SOURCES = {
    "AI Ping": {
        "tpsDef": "Decode TPS（不含 TTFT）",
        "ttftStats": [["p50", "P50"], ["p75", "P75"], ["p90", "P90"], ["p95", "P95"], ["p99", "P99"], ["mean", "均值"], ["site", "P90 站点公布（序列口径）"]],
        "tpsStats": [["mean", "均值（站点公布）"], ["p50", "P50"], ["p75", "P75 慢尾"], ["p90", "P90 慢尾"], ["p95", "P95 慢尾"], ["p99", "P99 慢尾"]],
        "defaults": {"ttft": "p50", "tps": "p50"},
        "setting": "国内北京/上海/深圳/成都发起；同模型各服务商同批次测试；无缓存。逐请求日志显示：输入为几十~几百 token 的短 prompt，输出基本固定 1024 token；每服务商每 6 小时约 5 次请求。分位数由我们从 AI Ping 公开逐请求日志计算（只含成功请求），均值与站点公布一致。",
        "window": None,  # filled from the data in main()
    },
    "OpenRouter": {
        "tpsDef": "吞吐（含 TTFT，端到端）",
        "ttftStats": [["p50", "P50"], ["p75", "P75"], ["p90", "P90"], ["p95", "P95"], ["p99", "P99"], ["mean", "均值"]],
        "tpsStats": [["p50", "P50"], ["p75", "P75 慢尾"], ["p90", "P90 慢尾"], ["p95", "P95 慢尾"], ["p99", "P99 慢尾"]],
        "defaults": {"ttft": "p50", "tps": "p50"},
        "setting": "真实用户流量（非定时测试），输入/输出长度、并发、地域均不固定。吞吐 = 输出 token / (请求发出→响应结束)，含 TTFT 与推理 token，只统计输出 >50 token 的请求。部署格式为厂商自报。",
        "window": None,  # filled from the data in main()
    },
    "Artificial Analysis": {
        "tpsDef": "Output Speed（含 TTFT，端到端）",
        "ttftStats": [["mean", "5 日均值"]],
        "tpsStats": [["mean", "5 日均值"]],
        "defaults": {"ttft": "mean", "tps": "mean"},
        "setting": "合成负载，输入约 1k / 10k / 100k token 三档；并发负载下测；测量点 GCP us-central1（美国），TTFT 含网络时延。每 6 小时一轮（已弃用模型每 18 小时）取中位数，再对 5 日求平均。Output Speed 含 TTFT，100k 档受 prefill 拖累明显偏低。",
        "window": None,  # filled from the data in main()
    },
}


def main():
    w = bs.windows()
    for name, key in (("AI Ping", "aiping"), ("OpenRouter", "openrouter"), ("Artificial Analysis", "aa")):
        SOURCES[name]["window"] = w[key]
    data = {"records": build(), "sources": SOURCES, "models": bs.MODELS, "categories": CATEGORIES,
            "officialFormats": bs.official_formats()}
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    html = TEMPLATE.read_text(encoding="utf-8").replace("/*__DATA__*/null", payload)
    OUT.write_text(html, encoding="utf-8")
    print(f"wrote {OUT} ({len(data['records'])} points)")


if __name__ == "__main__":
    main()
