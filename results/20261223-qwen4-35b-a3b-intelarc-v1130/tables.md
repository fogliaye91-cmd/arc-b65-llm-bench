# Qwen4-35B-A3B 测速表 — 2026-12-23

口径：2×B65 · intel-arc-inference-server v1.13.0 · 冷前缀 · n=3 中位（预热丢弃）· post-first（tokSOut）· tier A

> 除非特别注明，均为 C1 单请求、`bench` 测速。

| 模型 | 量化 | 卡数 | 引擎 / 版本 | Decode | Prefill | TTFT (短/中/长) | 上下文 (Max/实测) | Parity |
|---|---|---|---|---|---|---|---|---|
| Qwen4-35B-A3B | W4A16 (AutoRound int4 g64 GPTQ) | 2×B65 | intel-arc-inference-server v1.13.0 | 394.66 | 8.4k @19K | 216ms / 2.24s@19K / 9.89s@92K | 1M / 92K | `unmeasured` |

## 逐格明细

| 格 | prompt tok | completion tok | TTFT s | cold_input tok/s | post_first tok/s | TPOT ms | e2e s | n_valid/n |
|---|---|---|---|---|---|---|---|---|
| p0_code_g1024 | 51 | 1024 | 0.052 | 942.31 | 262.54 | 3.8 | 3.957 | 3/3 |
| p0_reasoning_g1024 | 76 | 731 | 0.2163 | 351.36 | 394.66 | 2.5 | 2.2319 | 3/3 |
| p27000_summarize_g512 | 18930 | 512 | 2.2407 | 8448.7 | 251.61 | 4.0 | 4.2453 | 3/3 |
| p131071_summarize_g512 | 91566 | 512 | 9.8929 | 9255.73 | 235.14 | 4.3 | 12.0583 | 3/3 |

> 数字来源：results.json（唯一数字源）；未测字段写「未测/未注明」。
