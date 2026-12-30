# qwen4-35b-a3b 测速表 — 2026-12-30

口径：2×B65 · intel-arc-inference-server v2.0.0 · 冷前缀 · n=3 中位（预热丢弃）· post-first（tokSOut）· tier A

> 除非特别注明，均为 C1 单请求、`bench` 测速。

| 模型 | 量化 | 卡数 | 引擎 / 版本 | Decode | Prefill | TTFT (短/中/长) | 上下文 (Max/实测) | Parity |
|---|---|---|---|---|---|---|---|---|
| qwen4-35b-a3b | W4A16 (AutoRound int4, g64, GPTQ) | 2×B65 | intel-arc-inference-server v2.0.0 | 414.38 | 11.1k @19K | 117ms / 1.71s@19K / 9.17s@92K | 1M / 92K | `unmeasured` |

## 逐格明细

| 格 | prompt tok | completion tok | TTFT s | cold_input tok/s | post_first tok/s | TPOT ms | e2e s | n_valid/n |
|---|---|---|---|---|---|---|---|---|
| p0_code_g1024 | 51 | 1024 | 0.0359 | 1424.5 | 233.65 | 4.3 | 4.4142 | 3/3 |
| p0_reasoning_g1024 | 76 | 697 | 0.1169 | 650.13 | 414.38 | 2.4 | 1.7965 | 3/3 |
| p27000_summarize_g512 | 18931 | 512 | 1.7109 | 11064.94 | 246.6 | 4.1 | 3.7831 | 3/3 |
| p131071_summarize_g512 | 91566 | 512 | 9.1716 | 9983.54 | 224.68 | 4.4 | 11.4429 | 3/3 |

> 数字来源：results.json（唯一数字源）；未测字段写「未测/未注明」。
