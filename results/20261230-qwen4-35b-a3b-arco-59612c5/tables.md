# qwen4-35b-a3b 测速表 — 2026-12-30

口径：2×B65 · Arco 59612c5 · 冷前缀 · n=3 中位（预热丢弃）· post-first（tokSOut）· tier A

> 除非特别注明，均为 C1 单请求、`bench` 测速。

| 模型 | 量化 | 卡数 | 引擎 / 版本 | Decode | Prefill | TTFT (短/中/长) | 上下文 (Max/实测) | Parity |
|---|---|---|---|---|---|---|---|---|
| qwen4-35b-a3b | W4A16 (AutoRound int4, g128) | 2×B65 | Arco 59612c5 | 478.57 | 10.8k @19K | 32ms / 1.75s@19K / 8.64s@92K | 256K / 92K | `unmeasured` |

## 逐格明细

| 格 | prompt tok | completion tok | TTFT s | cold_input tok/s | post_first tok/s | TPOT ms | e2e s | n_valid/n |
|---|---|---|---|---|---|---|---|---|
| p0_code_g1024 | 51 | 1024 | 0.0299 | 1706.48 | 303.96 | 3.3 | 3.3956 | 3/3 |
| p0_reasoning_g1024 | 76 | 718 | 0.032 | 2389.94 | 478.57 | 2.1 | 1.473 | 3/3 |
| p27000_summarize_g512 | 18929 | 512 | 1.753 | 10798.06 | 276.53 | 3.6 | 3.5979 | 3/3 |
| p131071_summarize_g512 | 91566 | 512 | 8.6407 | 10597.17 | 258.22 | 3.9 | 10.6188 | 3/3 |

> 数字来源：results.json（唯一数字源）；未测字段写「未测/未注明」。
