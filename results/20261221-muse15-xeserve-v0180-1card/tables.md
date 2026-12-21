# Muse-Glimmer-1.5-30B 测速表 — 2026-12-21

口径：1×B65 · xe-serve v0.18.0 · 冷前缀 · n=3 中位（预热丢弃）· post-first（tokSOut）· tier A

> 除非特别注明，均为 C1 单请求、`bench` 测速。

| 模型 | 量化 | 卡数 | 引擎 / 版本 | Decode | Prefill | TTFT (短/中/长) | 上下文 (Max/实测) | Parity |
|---|---|---|---|---|---|---|---|---|
| Muse-Glimmer-1.5-30B | INT4 QAT (W4A8, gs=256) | 1×B65 | xe-serve v0.18.0 | 107.15 | 1.5k @18K | 339ms / 12.0s@18K / 94.2s@88K | 1M / 88K | `unmeasured` |

## 逐格明细

| 格 | prompt tok | completion tok | TTFT s | cold_input tok/s | post_first tok/s | TPOT ms | e2e s | n_valid/n |
|---|---|---|---|---|---|---|---|---|
| p0_code_g1024 | 167 | 1024 | 0.3339 | 500.15 | 56.1 | 17.8 | 18.5698 | 3/3 |
| p0_reasoning_g1024 | 186 | 816 | 0.3394 | 548.35 | 107.15 | 9.3 | 7.9452 | 3/3 |
| p27000_summarize_g512 | 18357 | 512 | 11.9999 | 1529.85 | 45.87 | 21.8 | 23.1337 | 3/3 |
| p131071_summarize_g512 | 88306 | 512 | 94.2016 | 937.42 | 16.52 | 60.5 | 125.1285 | 3/3 |

> 数字来源：results.json（唯一数字源）；未测字段写「未测/未注明」。
