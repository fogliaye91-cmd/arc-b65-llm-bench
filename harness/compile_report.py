#!/usr/bin/env python3
"""Render canonical report tables from results/<run_id>/results.json (+ identity.json).

Usage
  python3 harness/compile_report.py --run results/20261217-example --out results/20261217-example/tables.md
  python3 harness/compile_report.py --run results/20261217-example --md-row

Output is the fixed 11-column report table (TESTING-STANDARD §4):
  date | model | quant | gpus | engine | decode | prefill | context | ttft | concurrency | method
Numbers come only from results.json / identity.json - never typed by hand.
"""
import argparse
import json
import sys
from pathlib import Path

COLS = ["日期", "模型名称", "量化情况", "卡数", "使用引擎", "decode 速度", "prefill 速度",
        "上下文长度", "首字时间 TTFT", "并发数量", "测速方式"]


def load_json(p):
    p = Path(p)
    return json.loads(p.read_text()) if p.exists() else {}


def speed_cells(results):
    """Return {cell_name: cell_dict} normalized to the standard schema.
    Accepts suites.speed.cells, flat cells, and the legacy xe-serve bench format
    (cells with median_post_tps / median_prefill_tps)."""
    if "suites" in results:
        raw = (results["suites"].get("speed") or {}).get("cells") or {}
    else:
        raw = results.get("cells") or {}
    out = {}
    for name, c in raw.items():
        if "median" in c:
            out[name] = c
            continue
        m = {}
        if "median_post_tps" in c:
            m["post_first_rate"] = c.get("median_post_tps")
            m["ttft_s"] = c.get("median_ttft_s")
            m["prompt_tokens"] = c.get("median_prompt_n")
            m["completion_tokens"] = c.get("median_completion_n")
        if "median_prefill_tps" in c:
            m["cold_input_rate"] = c.get("median_prefill_tps")
            m["ttft_s"] = c.get("median_ttft_s")
            m["prompt_tokens"] = c.get("median_prompt_n")
        out[name] = {"cell": name, "median": m,
                     "runs": c.get("runs", []),
                     "n_valid": len(c.get("runs", [])) or None,
                     "n": len(c.get("runs", [])) or None}
    return out


def engine_label(eng):
    name = (eng.get("name") or "未注明").strip()
    ver = (eng.get("version_or_commit") or "").strip()
    if not ver:
        return name
    for prefix in (name, name.replace("-", " ")):
        if ver.lower().startswith(prefix.lower()):
            ver = ver[len(prefix):].strip()
    return f"{name} {ver}".strip()


def fmt_ctx(n):
    if not n:
        return "未注明"
    if n >= 1048576:
        return f"{n // 1048576}M"
    if n >= 1024:
        return f"{n // 1024}K"
    return str(n)


def summarize(run_dir):
    run_dir = Path(run_dir)
    ident = load_json(run_dir / "identity.json")
    res = load_json(run_dir / "results.json")
    cells = speed_cells(res)
    hw = ident.get("hardware", {})
    eng = ident.get("engine", {})
    mod = ident.get("model", {})
    qd = ident.get("quant_disclosure", {})
    rt = ident.get("runtime", {})
    pr = ident.get("protocol", {})

    def med(cell, key):
        c = cells.get(cell) or {}
        return (c.get("median") or {}).get(key)

    decode = med("p0_reasoning_g1024", "post_first_rate") or med("p0_code_g1024", "post_first_rate")
    if decode is None:
        decode = next((med(c, "post_first_rate") for c in cells
                       if med(c, "post_first_rate") is not None), None)
    prefill_cell = next((c for c in ("p27000_summarize_g512", "p131071_summarize_g512",
                                     "p8192_summarize_g512") if c in cells), None)
    if prefill_cell is None:
        prefill_cell = next((c for c in cells if med(c, "cold_input_rate") is not None), None)
    prefill = med(prefill_cell, "cold_input_rate") if prefill_cell else None
    prefill_pt = med(prefill_cell, "prompt_tokens") if prefill_cell else None
    ttft_short = med("p0_reasoning_g1024", "ttft_s")
    ttft_long = med(prefill_cell, "ttft_s") if prefill_cell else None
    ttft_long_pt = med(prefill_cell, "prompt_tokens") if prefill_cell else None
    gpus = hw.get("gpu_count")
    gpu_model = hw.get("gpu_model", "未注明")
    short_gpu = gpu_model.split()[-1] if gpu_model else "GPU"
    ctx = rt.get("context_tokens")
    observed = max([v for v in [med(c, "prompt_tokens") for c in cells] if v] or [0]) or None
    if ttft_short is None:
        ttft_short = next((med(c, "ttft_s") for c in cells
                           if med(c, "ttft_s") is not None), None)
    ttft = "未注明"
    if ttft_short is not None:
        ttft = f"{ttft_short} s"
        if ttft_long is not None:
            ttft += f" / {ttft_long} s（{ttft_long_pt} tok）"
    quant = qd.get("weights", "未注明")
    if qd.get("kv"):
        quant += f"（KV {qd['kv']}）"
    row = {
        "日期": pr.get("date_utc", "未注明"),
        "模型名称": mod.get("family") or res.get("model", "未注明"),
        "量化情况": quant,
        "卡数": f"{gpus}×{short_gpu}" if gpus else "未注明",
        "使用引擎": engine_label(eng),
        "decode 速度": f"{decode} tok/s" if decode is not None else "未测",
        "prefill 速度": (f"{prefill} tok/s @ {prefill_pt} tok"
                         if prefill is not None else "未测"),
        "上下文长度": (f"{fmt_ctx(ctx)} max / {observed} 实测"
                       if ctx and observed else (f"{fmt_ctx(ctx)} max" if ctx else "未注明")),
        "首字时间 TTFT": ttft,
        "并发数量": "C1（单请求）",
        "测速方式": "bench 测速",
    }
    return row, cells, ident, res


def md_row(row):
    return "| " + " | ".join(str(row[c]) for c in COLS) + " |"


def render(run_dir):
    row, cells, ident, res = summarize(run_dir)
    lines = [f"# {row['模型名称']} 测速表 — {row['日期']}", ""]
    pr = ident.get("protocol", {})
    lines.append(f"口径：{row['卡数']} · {row['使用引擎']} · 冷前缀 · "
                 f"n={pr.get('n', '未注明')} 中位（预热丢弃）· post-first（tokSOut）· "
                 f"tier {pr.get('tier', '未注明')}")
    lines += ["", "| " + " | ".join(COLS) + " |",
              "|" + "---|" * len(COLS), md_row(row), "",
              "## 逐格明细", "",
              "| 格 | prompt tok | completion tok | TTFT s | cold_input tok/s | "
              "post_first tok/s | TPOT ms | e2e s | n_valid/n |",
              "|---|---|---|---|---|---|---|---|---|"]
    for name, c in cells.items():
        m = c.get("median") or {}
        tpot = m.get("tpot_s")
        v = lambda x: "未测" if x is None else x
        lines.append("| {} | {} | {} | {} | {} | {} | {} | {} | {}/{} |".format(
            name, v(m.get("prompt_tokens")), v(m.get("completion_tokens")), v(m.get("ttft_s")),
            v(m.get("cold_input_rate")), v(m.get("post_first_rate")),
            round(tpot * 1000, 2) if tpot else "未测", v(m.get("e2e_s")),
            v(c.get("n_valid")), v(c.get("n"))))
    lines += ["", "> 数字来源：results.json（唯一数字源）；未测字段写「未测/未注明」。", ""]
    return "\n".join(lines), row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--md-row", action="store_true")
    a = ap.parse_args()
    text, row = render(a.run)
    if a.md_row:
        print(md_row(row))
    elif a.out:
        Path(a.out).write_text(text)
        print("wrote", a.out)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
