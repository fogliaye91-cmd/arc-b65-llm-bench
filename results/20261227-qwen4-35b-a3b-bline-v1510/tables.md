# qwen4-35b-a3b 测速表 — 2026-12-27

口径：2×B65 · B-Line v1.5.10 · 冷前缀 · n=3 中位（预热丢弃）· post-first（tokSOut）· tier A

> 除非特别注明，均为 C1 单请求、`bench` 测速。

| 模型 | 量化 | 卡数 | 引擎 / 版本 | Decode | Prefill | TTFT (短/中/长) | 上下文 (Max/实测) | Parity |
|---|---|---|---|---|---|---|---|---|
| qwen4-35b-a3b | W4A16 (AutoRound int4, g128) | 2×B65 | B-Line v1.5.10 | 417.67 | 7.8k @19K | 33ms / 2.44s@19K / 11.4s@92K | 1M / 92K | `unmeasured` |

## 逐格明细

| 格 | prompt tok | completion tok | TTFT s | cold_input tok/s | post_first tok/s | TPOT ms | e2e s | n_valid/n |
|---|---|---|---|---|---|---|---|---|
| p0_code_g1024 | 51 | 1024 | 0.0313 | 1634.62 | 253.59 | 3.9 | 4.0653 | 3/3 |
| p0_reasoning_g1024 | 77 | 818 | 0.033 | 2319.28 | 417.67 | 2.4 | 1.9892 | 3/3 |
| p27000_summarize_g512 | 18931 | 512 | 2.44 | 7758.61 | 262.97 | 3.8 | 4.387 | 3/3 |
| p131071_summarize_g512 | 91567 | 512 | 11.3554 | 8063.74 | 241.9 | 4.1 | 13.4922 | 3/3 |

> 数字来源：results.json（唯一数字源）；未测字段写「未测/未注明」。
