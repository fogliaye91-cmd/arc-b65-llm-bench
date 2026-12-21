# Muse-Glimmer-1.5-30B 测速表 — 2026-12-20

口径：2×B65 · xe-serve v0.18.0（TP2） · 冷前缀 · n=3 中位（预热丢弃）· post-first（tokSOut）· tier A

> 除非特别注明，均为 C1 单请求、`bench` 测速。

| 模型 | 量化 | 卡数 | 引擎 / 版本 | Decode | Prefill | TTFT (短/中/长) | 上下文 (Max/实测) | Parity |
|---|---|---|---|---|---|---|---|---|
| Muse-Glimmer-1.5-30B | INT4 QAT (W4A8, gs=256) | 2×B65 | xe-serve v0.18.0（TP2） | 95.23 | 2.7k @13K | 188ms / 4.89s@13K / 29.5s@62K | 1M / 62K | `unmeasured` |

## 逐格明细

| 格 | prompt tok | completion tok | TTFT s | cold_input tok/s | post_first tok/s | TPOT ms | e2e s | n_valid/n |
|---|---|---|---|---|---|---|---|---|
| decode_short | 172 | 320 | 0.188 | 未测 | 95.23 | 未测 | 未测 | 3/3 |
| prefill_19k | 13298 | 未测 | 4.89 | 2719.0 | 未测 | 未测 | 未测 | 3/3 |
| prefill_90k | 62448 | 未测 | 29.493 | 2117.5 | 未测 | 未测 | 未测 | 3/3 |

> 数字来源：results.json（唯一数字源）；未测字段写「未测/未注明」。
