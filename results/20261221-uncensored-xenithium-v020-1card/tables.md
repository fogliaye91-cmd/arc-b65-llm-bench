# Qwen4-35B-Uncensored 测速表 — 2026-12-21

口径：1×B65 · xenithium-server v0.2.0 · 冷前缀 · n=3 中位（预热丢弃）· post-first（tokSOut）· tier A

> 除非特别注明，均为 C1 单请求、`bench` 测速。

| 模型 | 量化 | 卡数 | 引擎 / 版本 | Decode | Prefill | TTFT (短/中/长) | 上下文 (Max/实测) | Parity |
|---|---|---|---|---|---|---|---|---|
| Qwen4-35B-Uncensored | W4A16 | 1×B65 | xenithium-server v0.2.0 | 349.1 | 5.3k @19K | 37ms / 3.57s@19K / 19.1s@92K | 1M / 92K | `unmeasured` |

## 逐格明细

| 格 | prompt tok | completion tok | TTFT s | cold_input tok/s | post_first tok/s | TPOT ms | e2e s | n_valid/n |
|---|---|---|---|---|---|---|---|---|
| p0_code_g1024 | 51 | 1024 | 0.035 | 1457.14 | 218.94 | 4.6 | 4.7077 | 3/3 |
| p0_reasoning_g1024 | 77 | 738 | 0.0366 | 2103.83 | 349.1 | 2.9 | 2.2158 | 3/3 |
| p27000_summarize_g512 | 18929 | 512 | 3.5736 | 5296.9 | 213.78 | 4.7 | 5.964 | 3/3 |
| p131071_summarize_g512 | 91565 | 512 | 19.081 | 4798.65 | 217.68 | 4.6 | 21.4741 | 3/3 |

> 数字来源：results.json（唯一数字源）；未测字段写「未测/未注明」。
