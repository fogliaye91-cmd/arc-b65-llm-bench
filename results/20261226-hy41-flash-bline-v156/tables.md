# hy4.1-flash 测速表 — 2026-12-26

口径：2×B65 · B-Line v1.5.6 · 冷前缀 · n=3 中位（预热丢弃）· post-first（tokSOut）· tier A

> 除非特别注明，均为 C1 单请求、`bench` 测速。

| 模型 | 量化 | 卡数 | 引擎 / 版本 | Decode | Prefill | TTFT (短/中/长) | 上下文 (Max/实测) | Parity |
|---|---|---|---|---|---|---|---|---|
| hy4.1-flash | IQ2_XXS gu / IQ2_S+IQ2_XXS dn + Q8_G32 dense | 2×B65 | B-Line v1.5.6 | 76.99 | 0.5k @19K | 142ms / 38.0s@19K / 188.5s@90K | 256K / 90K | `unmeasured` |

## 逐格明细

| 格 | prompt tok | completion tok | TTFT s | cold_input tok/s | post_first tok/s | TPOT ms | e2e s | n_valid/n |
|---|---|---|---|---|---|---|---|---|
| p0_code_g1024 | 48 | 1024 | 0.1189 | 403.7 | 59.02 | 16.9 | 17.4499 | 3/3 |
| p0_reasoning_g1024 | 66 | 673 | 0.1418 | 466.1 | 76.99 | 13.0 | 8.9064 | 3/3 |
| p27000_summarize_g512 | 18553 | 512 | 38.0164 | 488.0 | 55.79 | 17.9 | 47.1962 | 3/3 |
| p131071_summarize_g512 | 89925 | 512 | 188.5056 | 477.04 | 48.86 | 20.5 | 198.9635 | 3/3 |

> 数字来源：results.json（唯一数字源）；未测字段写「未测/未注明」。
