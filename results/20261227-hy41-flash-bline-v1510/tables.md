# hy4.1-flash 测速表 — 2026-12-27

口径：2×B65 · B-Line v1.5.10 · 冷前缀 · n=3 中位（预热丢弃）· post-first（tokSOut）· tier A

> 除非特别注明，均为 C1 单请求、`bench` 测速。

| 模型 | 量化 | 卡数 | 引擎 / 版本 | Decode | Prefill | TTFT (短/中/长) | 上下文 (Max/实测) | Parity |
|---|---|---|---|---|---|---|---|---|
| hy4.1-flash | IQ2_XXS gu / IQ2_S+IQ2_XXS dn + Q8_G32 dense | 2×B65 | B-Line v1.5.10 | 134.73 | 1.4k @19K | 136ms / 13.2s@19K / 65.2s@90K | 256K / 90K | `unmeasured` |

## 逐格明细

| 格 | prompt tok | completion tok | TTFT s | cold_input tok/s | post_first tok/s | TPOT ms | e2e s | n_valid/n |
|---|---|---|---|---|---|---|---|---|
| p0_code_g1024 | 47 | 1024 | 0.1157 | 413.37 | 88.02 | 11.4 | 11.7376 | 3/3 |
| p0_reasoning_g1024 | 67 | 494 | 0.1355 | 494.46 | 134.73 | 7.4 | 3.7948 | 3/3 |
| p27000_summarize_g512 | 18551 | 512 | 13.1967 | 1405.73 | 92.73 | 10.8 | 18.702 | 3/3 |
| p131071_summarize_g512 | 89926 | 512 | 65.1952 | 1379.33 | 85.42 | 11.7 | 71.1772 | 3/3 |

> 数字来源：results.json（唯一数字源）；未测字段写「未测/未注明」。
