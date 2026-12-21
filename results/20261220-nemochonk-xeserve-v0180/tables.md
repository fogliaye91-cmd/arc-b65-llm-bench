# NemoChonk-Nano-95B-A7B 测速表 — 2026-12-20

口径：2×B65 · xe-serve v0.18.0（TP2） · 冷前缀 · n=3 中位（预热丢弃）· post-first（tokSOut）· tier A

| 日期 | 模型名称 | 量化情况 | 卡数 | 使用引擎 | decode 速度 | prefill 速度 | 上下文长度 | 首字时间 TTFT | 并发数量 | 测速方式 |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-20 | NemoChonk-Nano-95B-A7B | MXFP4 experts + FP8 dense（KV FP8） | 2×B65 | xe-serve v0.18.0（TP2） | 90.38 tok/s | 4079.0 tok/s @ 13617 tok | 256K max / 64505 实测 | 0.18 s / 3.338 s（13617 tok） | C1（单请求） | bench 测速 |

## 逐格明细

| 格 | prompt tok | completion tok | TTFT s | cold_input tok/s | post_first tok/s | TPOT ms | e2e s | n_valid/n |
|---|---|---|---|---|---|---|---|---|
| decode_short | 47 | 320 | 0.18 | 未测 | 90.38 | 未测 | 未测 | 3/3 |
| prefill_19k | 13617 | 未测 | 3.338 | 4079.0 | 未测 | 未测 | 未测 | 3/3 |
| prefill_90k | 64505 | 未测 | 19.612 | 3289.0 | 未测 | 未测 | 未测 | 3/3 |
| decode_card_code | 38 | 320 | 0.14 | 未测 | 95.1 | 未测 | 未测 | 3/3 |

> 数字来源：results.json（唯一数字源）；未测字段写「未测/未注明」。
