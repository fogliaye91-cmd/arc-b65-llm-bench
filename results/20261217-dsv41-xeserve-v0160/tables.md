# DeepSeek-V4.1-Flash 1214 测速表 — 2026-12-17

口径：2×B65 · xe-serve 0.16.0 · 冷前缀 · n=3 中位（预热丢弃）· post-first（tokSOut）· tier A

> 除非特别注明，均为 C1 单请求、`bench` 测速。

| 模型 | 量化 | 卡数 | 引擎 / 版本 | Decode | Prefill | TTFT (短/中/长) | 上下文 (Max/实测) | Parity |
|---|---|---|---|---|---|---|---|---|
| DeepSeek-V4.1-Flash 1214 | EXL3 2.25bpw | 2×B65 | xe-serve 0.16.0 | 33.94 | 1.2k @19K | 1.16s / 15.3s@19K / 65.4s@90K | 128K / 90K | `unmeasured` |

## 逐格明细

| 格 | prompt tok | completion tok | TTFT s | cold_input tok/s | post_first tok/s | TPOT ms | e2e s | n_valid/n |
|---|---|---|---|---|---|---|---|---|
| p0_code_g1024 | 57 | 1024 | 1.1491 | 49.6 | 27.06 | 37.0 | 38.8978 | 3/3 |
| p0_reasoning_g1024 | 75 | 332 | 1.1579 | 64.77 | 33.94 | 29.5 | 12.6214 | 3/3 |
| p27000_summarize_g512 | 18539 | 512 | 15.3329 | 1208.97 | 28.21 | 35.5 | 33.4472 | 3/3 |
| p131071_summarize_g512 | 89840 | 512 | 65.4229 | 1373.23 | 24.03 | 41.6 | 86.6295 | 3/3 |

> 数字来源：results.json（唯一数字源）；未测字段写「未测/未注明」。
