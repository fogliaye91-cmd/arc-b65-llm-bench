# hy4.1-flash 测速表 — 2026-12-26

口径：2×B65 · B-Line v1.5.7 · 冷前缀 · n=3 中位（预热丢弃）· post-first（tokSOut）· tier A

> 除非特别注明，均为 C1 单请求、`bench` 测速。

| 模型 | 量化 | 卡数 | 引擎 / 版本 | Decode | Prefill | TTFT (短/中/长) | 上下文 (Max/实测) | Parity |
|---|---|---|---|---|---|---|---|---|
| hy4.1-flash | IQ2_XXS gu / IQ2_S+IQ2_XXS dn + Q8_G32 dense (DERISKED 50-tensor overlay) | 2×B65 | B-Line v1.5.7 | 119.88 | 0.9k @19K | 154ms / 21.3s@19K / 106.4s@90K | 256K / 90K | `unmeasured` |

## 逐格明细

| 格 | prompt tok | completion tok | TTFT s | cold_input tok/s | post_first tok/s | TPOT ms | e2e s | n_valid/n |
|---|---|---|---|---|---|---|---|---|
| p0_code_g1024 | 48 | 1024 | 0.1314 | 365.3 | 88.71 | 11.3 | 11.6623 | 3/3 |
| p0_reasoning_g1024 | 67 | 641 | 0.1539 | 428.85 | 119.88 | 8.3 | 6.032 | 3/3 |
| p27000_summarize_g512 | 18552 | 512 | 21.2528 | 872.92 | 83.55 | 12.0 | 27.3934 | 3/3 |
| p131071_summarize_g512 | 89925 | 512 | 106.3653 | 845.44 | 70.28 | 14.2 | 113.6299 | 3/3 |

> 数字来源：results.json（唯一数字源）；未测字段写「未测/未注明」。
