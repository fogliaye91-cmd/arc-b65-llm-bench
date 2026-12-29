#!/usr/bin/env python3
"""arc-b65-llm-bench harness - TESTING-STANDARD v1.0 implementation.

Suites
  speed   : Tier A (4 cells) / Tier B-C (18 cells). 1 warmup discarded + n measured,
            median reported. Each measured request carries a unique entropy prefix so
            the prefix cache stays cold.
  sanity  : 12 frozen checks (fixtures/sanity-12.json). Denominator is always 12.
  quality : 10-item exact-answer battery, strict + semantic reported separately.
  parity  : fixtures/parity-prompts.json (first 20 fixed items + optional parametric
            extension is NOT shipped here; keep N identical across both arms).

Timing columns (client monotonic clock, kept separate, never merged):
  ttft_s           request send -> first SSE output token
  cold_input_rate  prompt_tokens / ttft_s        (includes scheduling, not engine-native)
  post_first_rate  (completion_tokens - 1) / (end - first_token)   == tokSOut (headline)
  tpot_s           (end - first_token) / (completion_tokens - 1)
  e2e_s            request send -> completion

Examples
  python3 harness/run_bench.py --model my-model --suite speed --tier A --n 3 --out runs/x
  python3 harness/run_bench.py --model my-model --suite sanity --out runs/x
  python3 harness/run_bench.py --model my-model --suite parity --parity-items 20 \
      --parity-label drafter-on --out runs/x

Endpoint comes from --url or env BENCH_URL; key comes from --api-key-file or env BENCH_API_KEY.
Results are merged into <out>/results.json (canonical source of truth).
"""
import argparse
import hashlib
import json
import os
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures"
DEFAULT_CORPUS = FIXTURES / "corpus"

# ---------------------------------------------------------------- http

_ALLOWED_SCHEMES = ("http", "https")
_SENSITIVE_HEADERS = frozenset({"authorization", "proxy-authorization"})
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

def validate_url(url, key="", allow_insecure_http=False):
    """Validate endpoint URL scheme/host/port and guard cleartext HTTP with credentials."""
    parsed = urllib.parse.urlparse(url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in _ALLOWED_SCHEMES:
        raise ValueError(
            f"unsupported URL scheme {parsed.scheme!r}; only http and https are allowed"
        )
    host = (parsed.hostname or "").lower()
    if not host:
        raise ValueError(f"URL is missing a hostname: {url!r}")
    _ = parsed.port  # raises ValueError on invalid port numbers
    if key and scheme == "http" and host not in LOOPBACK_HOSTS and not allow_insecure_http:
        raise ValueError(
            f"Refusing to send API key over cleartext http:// to non-loopback host {host!r}; "
            "use https:// or pass --allow-insecure-http to override"
        )
    return parsed

def _url_origin(url):
    parsed = validate_url(url)
    scheme = parsed.scheme.lower()
    port = parsed.port if parsed.port is not None else (443 if scheme == "https" else 80)
    return (scheme, parsed.hostname.lower(), port)

class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject non-HTTP(S) redirects and strip credentials across origin boundaries."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        resolved_url = (
            newurl if urllib.parse.urlparse(newurl).scheme
            else urllib.parse.urljoin(req.full_url, newurl)
        )
        try:
            new_origin = _url_origin(resolved_url)
        except ValueError as exc:
            raise urllib.error.HTTPError(
                req.full_url,
                code,
                f"{msg} - Redirection to url '{newurl}' is not allowed: {exc}",
                headers,
                fp,
            ) from exc

        new_req = super().redirect_request(req, fp, code, msg, headers, resolved_url)
        if new_req is None:
            return None

        if _url_origin(req.full_url) != new_origin:
            for hdr_dict in (new_req.headers, new_req.unredirected_hdrs):
                for hdr in [k for k in hdr_dict if k.lower() in _SENSITIVE_HEADERS]:
                    del hdr_dict[hdr]
        return new_req

_OPENER = urllib.request.build_opener(SafeRedirectHandler())

def _headers(key):
    h = {"Content-Type": "application/json"}
    if key:
        h["Authorization"] = f"Bearer {key}"
    return h

def _open_json_request(url, body, key, timeout=1800, allow_insecure_http=False):
    validate_url(url, key=key, allow_insecure_http=allow_insecure_http)
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=_headers(key))
    return _OPENER.open(req, timeout=timeout)

def http_json(url, body, key, timeout=1800, allow_insecure_http=False):
    with _open_json_request(url, body, key, timeout=timeout,
                            allow_insecure_http=allow_insecure_http) as r:
        return json.load(r)

def stream_chat(url, body, key, timeout=1800, allow_insecure_http=False):
    """Streaming chat; returns timings + usage. First token = first non-empty delta."""
    validate_url(url, key=key, allow_insecure_http=allow_insecure_http)
    body = dict(body)
    body["stream"] = True
    body.setdefault("stream_options", {"include_usage": True})
    t0 = time.monotonic()
    first_t = None
    usage = None
    finish = None
    parts = []
    with _open_json_request(url, body, key, timeout=timeout,
                            allow_insecure_http=allow_insecure_http) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                obj = json.loads(payload)
            except json.JSONDecodeError:
                continue
            if obj.get("usage"):
                usage = obj["usage"]
            ch = (obj.get("choices") or [{}])[0]
            if ch.get("finish_reason"):
                finish = ch["finish_reason"]
            delta = ch.get("delta") or {}
            piece = (delta.get("content") or delta.get("reasoning")
                     or delta.get("reasoning_content") or "")
            if piece and first_t is None:
                first_t = time.monotonic()
            if piece:
                parts.append(piece)
    t1 = time.monotonic()
    if first_t is None:
        raise RuntimeError("no output tokens received")
    return {"ttft_s": round(first_t - t0, 4), "e2e_s": round(t1 - t0, 4),
            "first_to_end_s": round(t1 - first_t, 4), "text": "".join(parts),
            "usage": usage, "finish_reason": finish}

def timings(r):
    u = r["usage"] or {}
    pt = int(u.get("prompt_tokens", 0))
    ct = int(u.get("completion_tokens", 0))
    row = {"ttft_s": r["ttft_s"], "e2e_s": r["e2e_s"], "prompt_tokens": pt,
           "completion_tokens": ct, "finish_reason": r["finish_reason"]}
    if ct >= 2:
        post = (ct - 1) / r["first_to_end_s"] if r["first_to_end_s"] > 0 else None
        row["post_first_rate"] = round(post, 2) if post else None
        row["tpot_s"] = round(r["first_to_end_s"] / (ct - 1), 5) if post else None
    if pt and r["ttft_s"] > 0:
        row["cold_input_rate"] = round(pt / r["ttft_s"], 2)
    row["sha256"] = hashlib.sha256(r["text"].encode()).hexdigest()[:16]
    return row

# ---------------------------------------------------------------- corpus / cells

def build_text(target_tokens, corpus_dir):
    """Assemble frozen corpus text until ~target_tokens (4 chars/token heuristic;
    actual prompt_tokens come from the server usage, never from this estimate)."""
    need = target_tokens * 4
    buf, total = [], 0
    for f in sorted(Path(corpus_dir).rglob("*.md")):
        t = f.read_text(errors="replace")
        buf.append(t)
        total += len(t)
        if total >= need:
            break
    return "\n\n".join(buf)[:need]

CODE_P = ("Write a complete Python implementation of an LRU cache with threading locks "
          "and benchmarks.")
REASON_P = ("A train travels 120 km at 60 km/h and returns 120 km at 40 km/h. Explain the "
            "average speed for the whole journey, showing the calculation.")
SUM_TAIL = "\n\nSummarize the above technical notes accurately in about 300 words."
CONT_TAIL = "\n\nContinue with an in-depth technical discussion of cache eviction strategies."

def tier_cells(tier, corpus_dir):
    """Return {name: (prompt, max_tokens, expect_exact_or_None)}."""
    t = lambda tk: build_text(tk, corpus_dir)
    long8, long27, long131 = t(8192), t(27000), t(131071)
    p512, p2048, p4096 = t(512), t(2048), t(4096)
    cells = {
        # Tier A quick set (4 cells)
        "p0_code_g1024": (CODE_P, 1024, None),
        "p0_reasoning_g1024": (REASON_P, 1024, None),
        "p27000_summarize_g512": (long27 + SUM_TAIL, 512, None),
        "p131071_summarize_g512": (long131 + SUM_TAIL, 512, None),
        # Tier B/C cold-input matrix (g1): prefill cells
        "p512_g1": (p512 + CONT_TAIL, 1, None),
        "p2048_g1": (p2048 + CONT_TAIL, 1, None),
        "p4096_g1": (p4096 + CONT_TAIL, 1, None),
        "p8192_g1": (long8 + CONT_TAIL, 1, None),
        "p131071_g1": (long131 + CONT_TAIL, 1, None),
        # Tier B/C decode matrix (locked output length, short runs excluded)
        "p512_g32": (p512 + CONT_TAIL, 32, 32),
        "p512_g128": (p512 + CONT_TAIL, 128, 128),
        "p512_g256": (p512 + CONT_TAIL, 256, 256),
        "p512_g512": (p512 + CONT_TAIL, 512, 512),
        "p8192_g32": (long8 + CONT_TAIL, 32, 32),
        "p8192_g128": (long8 + CONT_TAIL, 128, 128),
        "p8192_g256": (long8 + CONT_TAIL, 256, 256),
        "p8192_g512": (long8 + CONT_TAIL, 512, 512),
        "p131071_g128": (long131 + CONT_TAIL, 128, 128),
    }
    tiers = {
        "A": ["p0_code_g1024", "p0_reasoning_g1024",
              "p27000_summarize_g512", "p131071_summarize_g512"],
        "B": ["p0_code_g1024", "p0_reasoning_g1024", "p8192_summarize_g512",
              "p131071_summarize_g512",
              "p512_g1", "p2048_g1", "p4096_g1", "p8192_g1", "p131071_g1",
              "p512_g32", "p512_g128", "p512_g256", "p512_g512",
              "p8192_g32", "p8192_g128", "p8192_g256", "p8192_g512",
              "p131071_g128"],
    }
    cells["p8192_summarize_g512"] = (long8 + SUM_TAIL, 512, None)
    names = tiers.get(tier) or tiers["B"]
    return {k: cells[k] for k in names}

# ---------------------------------------------------------------- speed

def run_cell(name, prompt, max_tokens, n, key, url, model, expect_exact=None,
             allow_insecure_http=False):
    """1 warmup + n measured. expect_exact: runs whose completion_tokens differ are
    marked short=True and excluded from the median (standard §3.1)."""
    rows = []
    for i in range(n + 1):  # index 0 = warmup (discarded)
        entropy = f"[run-{i}-{os.urandom(4).hex()}] " if i > 0 else "[warmup] "
        body = {"model": model, "messages": [{"role": "user", "content": entropy + prompt}],
                "max_tokens": max_tokens}
        row = timings(stream_chat(url + "/chat/completions", body, key,
                                  allow_insecure_http=allow_insecure_http))
        row["run"] = i
        row["short"] = bool(expect_exact and row["completion_tokens"] != expect_exact)
        if i > 0:
            rows.append(row)
        print(f"  [{name}] run{i} pt={row['prompt_tokens']} ct={row['completion_tokens']} "
              f"ttft={row['ttft_s']} post1={row.get('post_first_rate')} e2e={row['e2e_s']}"
              f"{' SHORT' if row['short'] else ''}", flush=True)
    good = [r for r in rows if not r["short"]]
    med = {}
    for k in ("ttft_s", "e2e_s", "post_first_rate", "cold_input_rate", "tpot_s",
              "prompt_tokens", "completion_tokens"):
        vals = [r[k] for r in good if r.get(k) is not None]
        med[k] = round(statistics.median(vals), 4) if vals else None
    return {"cell": name, "n": n, "n_valid": len(good), "n_short": len(rows) - len(good),
            "median": med, "runs": rows}

# ---------------------------------------------------------------- scoring helpers

def _no_dup_pairs(pairs):
    seen = set()
    for k, _ in pairs:
        if k in seen:
            raise ValueError(f"duplicate key: {k}")
        seen.add(k)
    return dict(pairs)

def strict_json(text):
    """Parse exactly one JSON value; reject duplicate keys and extra prose."""
    t = text.strip()
    if t.startswith("```"):
        t = t.split("```")[1]
        if t.startswith("json"):
            t = t[4:]
    return json.loads(t, object_pairs_hook=_no_dup_pairs)

def eq_type(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(eq_type(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(eq_type(x, y) for x, y in zip(a, b))
    return a == b

def parse_tool_call(resp):
    """Return (name, args_dict) of exactly one structured tool call, or raise."""
    msg = resp["choices"][0]["message"]
    calls = msg.get("tool_calls") or []
    if len(calls) != 1:
        raise ValueError(f"expected 1 tool call, got {len(calls)}")
    fn = calls[0]["function"]
    return fn["name"], json.loads(fn["arguments"], object_pairs_hook=_no_dup_pairs)

# ---------------------------------------------------------------- suites

def suite_sanity(args, key, out):
    fixture = json.loads((FIXTURES / "sanity-12.json").read_text())
    res = []
    for c in fixture["items"]:
        body = {"model": args.model, "temperature": 0, "max_tokens": 2048,
                "messages": [{"role": "user", "content": c["content"]}]}
        if c["kind"] == "tool":
            body["tools"] = c["tools"]
            body["tool_choice"] = "auto"
        detail = ""
        try:
            r = http_json(args.url + "/chat/completions", body, key,
                          allow_insecure_http=args.allow_insecure_http)
            if c["kind"] == "json":
                ok = eq_type(strict_json(r["choices"][0]["message"]["content"] or ""),
                             c["expected"])
            elif c["kind"] == "exact":
                ok = (r["choices"][0]["message"]["content"] or "").strip() == c["expected"]
            else:
                name, call_args = parse_tool_call(r)
                ok = name == c["expected"][0] and call_args == c["expected"][1]
        except Exception as e:
            ok, detail = False, f"{type(e).__name__}: {e}"
        item = {"id": c["id"], "category": c["category"], "passed": ok}
        if detail:
            item["reason"] = detail
        res.append(item)
        print(f"  [{'PASS' if ok else 'FAIL'}] {c['id']} ({c['category']}) {detail[:60]}",
              flush=True)
    cats = {}
    for cat in ("instruction", "retrieval", "tool_call"):
        sub = [r for r in res if r["category"] == cat]
        cats[cat] = {"passed": sum(r["passed"] for r in sub), "total": len(sub)}
    out["cells"]["sanity"] = {"items": res, "passed": sum(r["passed"] for r in res),
                              "total": len(res), "categories": cats,
                              "note": "denominator is 12; skipped/failed count in denominator"}

QUALITY_ITEMS = [
    ("arithmetic", "Return only the integer result of 137 * 29.", "3973"),
    ("average-speed", "Travel 120 km at 60 km/h then 120 km at 40 km/h. Return only the average speed in km/h, as a number.", "48"),
    ("logic", "All dax are wugs. No wugs are zibs. Can a dax be a zib? Reply only yes or no.", "no"),
    ("json", "Return exactly this JSON object with no prose: key answer has integer value 42.", '{"answer":42}'),
    ("python", "What does Python print for list(range(7))[1::2]? Return only the printed list.", "[1, 3, 5]"),
    ("capital", "What is the capital of Australia? Reply with only the city name.", "canberra"),
    ("sort", "Sort these numbers descending and reply with only the comma-separated result: 5, 41, 7, 23, 9.", "41, 23, 9, 7, 5"),
    ("math2", "If a shirt costs 80 yuan and is discounted by 25 percent, what is the final price in yuan? Reply only the number.", "60"),
    ("count", "How many letters are in the word 'strawberry'? Reply only the number.", "10"),
    ("negation", "The following sentence is false: 'The sky is not blue.' Is the sky blue? Reply only yes or no.", "yes"),
]

def suite_quality(args, key, out):
    res = []
    for name, q, expected in QUALITY_ITEMS:
        body = {"model": args.model, "messages": [{"role": "user", "content": q}],
                "temperature": 0, "max_tokens": 512}
        r = http_json(args.url + "/chat/completions", body, key,
                      allow_insecure_http=args.allow_insecure_http)
        text = r["choices"][0]["message"]["content"] or ""
        ok_str = expected.lower() in text.lower()
        ok_sem = ok_str
        try:
            ok_sem = (eq_type(strict_json(text), json.loads(expected))
                      if expected.startswith(("{", "[")) else ok_str)
        except Exception:
            pass
        res.append({"item": name, "expected": expected, "passed_strict": ok_str,
                    "passed_semantic": ok_sem, "answer": text.strip()[:200]})
        print(f"  [{'PASS' if ok_str else ('SEM' if ok_sem else 'FAIL')}] {name}: "
              f"{text.strip()[:80]!r}", flush=True)
    out["cells"]["battery"] = {"items": res,
                               "pass_strict": sum(r["passed_strict"] for r in res),
                               "pass_semantic": sum(r["passed_semantic"] for r in res),
                               "total": len(res),
                               "note": "both scoring levels reported per standard §5.2"}

def suite_parity(args, key, out):
    fixture = json.loads((FIXTURES / "parity-prompts.json").read_text())
    qs = fixture["items"][:args.parity_items]
    res = []
    for item in qs:
        body = {"model": args.model, "messages": [{"role": "user", "content": item["prompt"]}],
                "temperature": 0, "max_tokens": 256}
        r = http_json(args.url + "/chat/completions", body, key,
                      allow_insecure_http=args.allow_insecure_http)
        text = r["choices"][0]["message"]["content"] or ""
        res.append({"id": item["id"], "prompt_sha256": item["sha256"],
                    "output_sha256": hashlib.sha256(text.encode()).hexdigest(),
                    "answer": text.strip()[:120]})
        if (item["id"] + 1) % 20 == 0:
            print(f"  parity {item['id'] + 1}/{len(qs)}", flush=True)
    out["parity_label"] = os.environ.get("PARITY_LABEL", args.parity_label)
    out["parity_items_requested"] = len(qs)
    out["cells"]["parity"] = {"items": res}

# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--url", default=os.environ.get("BENCH_URL", "http://127.0.0.1:8000/v1"))
    ap.add_argument("--model", required=True)
    ap.add_argument("--api-key-file", type=Path, default=None,
                    help="Path to a file containing the API key (otherwise reads BENCH_API_KEY)")
    ap.add_argument("--allow-insecure-http", action="store_true",
                    help="Allow sending API key over cleartext http:// to non-loopback hosts")
    ap.add_argument("--suite", choices=["speed", "sanity", "quality", "parity"],
                    default="speed")
    ap.add_argument("--tier", choices=["A", "B", "C"], default="A")
    ap.add_argument("--cells", default="")
    ap.add_argument("--n", type=int, default=3)
    ap.add_argument("--parity-items", type=int, default=20)
    ap.add_argument("--parity-label", default="arm")
    ap.add_argument("--corpus", default=str(DEFAULT_CORPUS))
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    if args.api_key_file is not None:
        try:
            key = args.api_key_file.read_text(encoding="utf-8").strip()
        except OSError as e:
            ap.error(f"failed to read --api-key-file {args.api_key_file}: {e}")
    else:
        key = os.environ.get("BENCH_API_KEY", "").strip()
    try:
        validate_url(args.url, key=key, allow_insecure_http=args.allow_insecure_http)
    except ValueError as exc:
        ap.error(f"invalid --url: {exc}")
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / "results.json"
    out = json.loads(path.read_text()) if path.exists() else {}
    out.setdefault("schema", 1)
    out.setdefault("tool", "arc-b65-llm-bench/run_bench.py")
    out.setdefault("protocol", "xenithium-standard-v1")
    out.setdefault("model", args.model)
    out["sampling"] = ("server default" if args.suite == "speed"
                       else "temperature=0 (greedy)")
    out["timing_source"] = "client monotonic, streaming SSE, usage from include_usage"
    out.setdefault("suites", {})
    cur = {"suite": args.suite, "tier": args.tier, "n": args.n,
           "cache_state": "cold per measured run (unique entropy prefix)", "cells": {}}

    if args.suite == "speed":
        cells = tier_cells(args.tier, args.corpus)
        filt = set(args.cells.split(",")) if args.cells else None
        for name, (prompt, mt, exact) in cells.items():
            if filt and name not in filt:
                continue
            print(f"cell {name}", flush=True)
            cur["cells"][name] = run_cell(name, prompt, mt, args.n, key, args.url,
                                          args.model, expect_exact=exact,
                                          allow_insecure_http=args.allow_insecure_http)
    elif args.suite == "sanity":
        suite_sanity(args, key, cur)
    elif args.suite == "quality":
        suite_quality(args, key, cur)
    else:
        suite_parity(args, key, cur)

    out["suites"][args.suite] = cur
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print("saved", path, flush=True)

if __name__ == "__main__":
    sys.exit(main())
