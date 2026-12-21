# Muse-Glimmer-1.5-30B 测速表 — 2026-12-20

口径：2×B65 · xe-serve v0.18.0（TP2） · 冷前缀 · n=3 中位（预热丢弃）· post-first（tokSOut）· tier A

| 日期 | 模型名称 | 量化情况 | 卡数 | 使用引擎 | decode 速度 | prefill 速度 | 上下文长度 | 首字时间 TTFT | 并发数量 | 测速方式 |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-20 | Muse-Glimmer-1.5-30B | INT4 QAT (W4A8, gs=256)（KV int4 (SWA FP16)） | 2×B65 | xe-serve v0.18.0（TP2） | 95.23 tok/s | 2719.0 tok/s @ 13298 tok | 1M max / 62448 实测 | 0.188 s / 4.89 s（13298 tok） | C1（单请求） | bench 测速 |

## 逐格明细

| 格 | prompt tok | completion tok | TTFT s | cold_input tok/s | post_first tok/s | TPOT ms | e2e s | n_valid/n |
|---|---|---|---|---|---|---|---|---|
| decode_short | 172 | 320 | 0.188 | 未测 | 95.23 | 未测 | 未测 | 3/3 |
| prefill_19k | 13298 | 未测 | 4.89 | 2719.0 | 未测 | 未测 | 未测 | 3/3 |
| prefill_90k | 62448 | 未测 | 29.493 | 2117.5 | 未测 | 未测 | 未测 | 3/3 |

> 数字来源：results.json（唯一数字源）；未测字段写「未测/未注明」。
