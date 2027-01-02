#!/usr/bin/env python3
"""Render canonical report tables from results/<run_id>/results.json (+ identity.json).

Usage
  python3 harness/compile_report.py --run results/20261217-example --out results/20261217-example/tables.md
  python3 harness/compile_report.py --run results/20261217-example --md-row
  python3 harness/compile_report.py --run results/20261217-example --md-row --format full

Two table formats:
  compact (default, README front page, 9 columns):
    model | quant | gpus | engine/version | decode | prefill | ttft(short/mid/long) |
    context(max/observed) | parity
    Concurrency and method are stated once above the table (all C1 / bench) instead of
    being repeated on every row; parity comes from parity-summary.json.
  full (11 columns, TESTING-STANDARD §4):
    date | model | quant | gpus | engine | decode | prefill | context | ttft | concurrency | method

Numbers come only from results.json / identity.json / parity-summary.json - never typed by hand.
"""
import argparse
import json
import sys
from pathlib import Path

COLS = ["日期", "模型名称", "量化情况", "卡数", "使用引擎", "decode 速度", "prefill 速度",
        "上下文长度", "首字时间 TTFT", "并发数量", "测速方式"]

COMPACT_COLS = ["模型", "量化", "卡数", "引擎 / 版本", "Decode", "Prefill",
                "TTFT (短/中/长)", "上下文 (Max/实测)", "Parity"]


def load_json(p, required=False):
    p = Path(p)
    if not p.exists():
        if required:
            raise FileNotFoundError(f"Required file not found: {p}")
        return {}
    try:
        raw = p.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"Invalid UTF-8 in {p}: {exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {p}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(
            f"Expected JSON object in {p}, got {type(data).__name__}"
        )
    return data


def _as_dict(value, field_name):
    """Return a dict for an optional JSON object field; treat None as {}, reject non-dicts."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(
            f"Expected JSON object for '{field_name}', got {type(value).__name__}"
        )
    return value


def speed_cells(results):
    """Return {cell_name: cell_dict} normalized to the standard schema.
    Accepts suites.speed.cells, flat cells, and the legacy xe-serve bench format
    (cells with median_post_tps / median_prefill_tps)."""
    results = _as_dict(results, "results")
    if "suites" in results:
        suites = _as_dict(results["suites"], "suites")
        speed = _as_dict(suites.get("speed"), "suites.speed")
        raw = _as_dict(speed.get("cells"), "suites.speed.cells")
    else:
        raw = _as_dict(results.get("cells"), "cells")
    out = {}
    for name, c in raw.items():
        c = _as_dict(c, f"cells.{name}")
        if "median" in c:
            _as_dict(c.get("median"), f"cells.{name}.median")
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
        runs = c.get("runs")
        if runs is None:
            runs = []
        elif not isinstance(runs, list):
            raise ValueError(
                f"Expected JSON array for 'cells.{name}.runs', got {type(runs).__name__}"
            )
        out[name] = {"cell": name, "median": m,
                     "runs": runs,
                     "n_valid": len(runs) or None,
                     "n": len(runs) or None}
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


def fmt_k(n):
    """6823 -> 6.8k ; 1498 -> 1.5k"""
    if not n:
        return "—"
    return f"{n / 1000:.1f}k"


def fmt_tok_k(n):
    """91566 -> 92K ; 13298 -> 13K"""
    if not n:
        return "—"
    return f"{round(n / 1000)}K"


def fmt_secs(s):
    if s is None:
        return "—"
    if s < 1:
        return f"{s * 1000:.0f}ms"
    if s < 10:
        return f"{s:.2f}s"
    return f"{s:.1f}s"


def summarize(run_dir):
    run_dir = Path(run_dir)
    if not run_dir.exists():
        raise FileNotFoundError(f"Run directory not found: {run_dir}")
    if not run_dir.is_dir():
        raise NotADirectoryError(f"Run path is not a directory: {run_dir}")
    ident = load_json(run_dir / "identity.json")
    res = load_json(run_dir / "results.json", required=True)
    ps = load_json(run_dir / "parity-summary.json")
    cells = speed_cells(res)
    hw = _as_dict(ident.get("hardware"), "identity.hardware")
    eng = _as_dict(ident.get("engine"), "identity.engine")
    mod = _as_dict(ident.get("model"), "identity.model")
    qd = _as_dict(ident.get("quant_disclosure"), "identity.quant_disclosure")
    rt = _as_dict(ident.get("runtime"), "identity.runtime")
    pr = _as_dict(ident.get("protocol"), "identity.protocol")

    def med(cell, key):
        c = _as_dict(cells.get(cell), f"cells.{cell}")
        return _as_dict(c.get("median"), f"cells.{cell}.median").get(key)

    decode = None
    for _c in ("p0_reasoning_g1024", "p0_code_g1024", "decode_card_code", "decode_short"):
        decode = med(_c, "post_first_rate")
        if decode is not None:
            break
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
    gpu_tokens = str(gpu_model).split() if gpu_model is not None else []
    short_gpu = gpu_tokens[-1] if gpu_tokens else "GPU"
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
    quant = qd.get("weights") or "未注明"
    if qd.get("kv"):
        quant += f"（KV {qd['kv']}）"
    row = {
        "日期": pr.get("date_utc") or "未注明",
        "模型名称": mod.get("family") or res.get("model") or "未注明",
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

    # ---- compact row (README front page) ----
    # TTFT slots: short prompt, then long-context points ordered by prompt size
    ttfts = [(med(c, "prompt_tokens"), med(c, "ttft_s")) for c in cells
             if med(c, "ttft_s") is not None and med(c, "cold_input_rate") is not None
             and (med(c, "prompt_tokens") or 0) >= 2000]
    ttfts.sort()
    ttft_slots = [fmt_secs(ttft_short), "—", "—"]
    if len(ttfts) == 1:
        ttft_slots[2] = f"{fmt_secs(ttfts[0][1])}@{fmt_tok_k(ttfts[0][0])}"
    elif len(ttfts) >= 2:
        ttft_slots[1] = f"{fmt_secs(ttfts[0][1])}@{fmt_tok_k(ttfts[0][0])}"
        ttft_slots[2] = f"{fmt_secs(ttfts[-1][1])}@{fmt_tok_k(ttfts[-1][0])}"
    sp = _as_dict(ps.get("spec_parity"), "parity-summary.spec_parity")
    parity = sp.get("status") or "unmeasured"
    if sp.get("identity"):
        parity = f"{parity} {sp['identity']}"
    quant_short = qd.get("weights") or "未注明"
    compact = {
        "模型": row["模型名称"],
        "量化": quant_short,
        "卡数": row["卡数"],
        "引擎 / 版本": row["使用引擎"],
        "Decode": f"{decode}" if decode is not None else "未测",
        "Prefill": (f"{fmt_k(prefill)} @{fmt_tok_k(prefill_pt)}"
                    if prefill is not None else "未测"),
        "TTFT (短/中/长)": " / ".join(ttft_slots),
        "上下文 (Max/实测)": (f"{fmt_ctx(ctx)} / {fmt_tok_k(observed)}"
                              if ctx and observed else fmt_ctx(ctx)),
        "Parity": f"`{parity}`",
    }
    return row, compact, cells, ident, res


def md_row(row):
    return "| " + " | ".join(str(row[c]) for c in COLS) + " |"


def md_compact_row(row):
    return "| " + " | ".join(str(row[c]) for c in COMPACT_COLS) + " |"


def render(run_dir):
    row, compact, cells, ident, res = summarize(run_dir)
    lines = [f"# {row['模型名称']} 测速表 — {row['日期']}", ""]
    pr = _as_dict(ident.get("protocol"), "identity.protocol")
    lines.append(f"口径：{row['卡数']} · {row['使用引擎']} · 冷前缀 · "
                 f"n={pr.get('n', '未注明')} 中位（预热丢弃）· post-first（tokSOut）· "
                 f"tier {pr.get('tier', '未注明')}")
    lines += ["", "> 除非特别注明，均为 C1 单请求、`bench` 测速。", "",
              "| " + " | ".join(COMPACT_COLS) + " |",
              "|" + "---|" * len(COMPACT_COLS), md_compact_row(compact), "",
              "## 逐格明细", "",
              "| 格 | prompt tok | completion tok | TTFT s | cold_input tok/s | "
              "post_first tok/s | TPOT ms | e2e s | n_valid/n |",
              "|---|---|---|---|---|---|---|---|---|"]
    for name, c in cells.items():
        m = _as_dict(c.get("median"), f"cells.{name}.median")
        tpot = m.get("tpot_s")
        v = lambda x: "未测" if x is None else x
        lines.append("| {} | {} | {} | {} | {} | {} | {} | {} | {}/{} |".format(
            name, v(m.get("prompt_tokens")), v(m.get("completion_tokens")), v(m.get("ttft_s")),
            v(m.get("cold_input_rate")), v(m.get("post_first_rate")),
            round(tpot * 1000, 2) if tpot else "未测", v(m.get("e2e_s")),
            v(c.get("n_valid")), v(c.get("n"))))
    lines += ["", "> 数字来源：results.json（唯一数字源）；未测字段写「未测/未注明」。", ""]
    return "\n".join(lines), row, compact


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--md-row", action="store_true")
    ap.add_argument("--format", choices=["compact", "full"], default="compact")
    a = ap.parse_args(argv)
    try:
        text, row, compact = render(a.run)
        if a.md_row:
            print(md_row(row) if a.format == "full" else md_compact_row(compact))
        elif a.out:
            out_path = Path(a.out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(text, encoding="utf-8")
            print("wrote", a.out)
        else:
            print(text)
    except (FileNotFoundError, NotADirectoryError, ValueError, json.JSONDecodeError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
