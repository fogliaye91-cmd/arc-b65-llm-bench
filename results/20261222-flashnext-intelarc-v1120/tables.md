# Qwen3.8-Flash-Next 测速表 — 2026-12-22

口径：2×B65 · intel-arc-inference-server v1.12.0 · 冷前缀 · n=3 中位（预热丢弃）· post-first（tokSOut）· tier A

> 除非特别注明，均为 C1 单请求、`bench` 测速。

| 模型 | 量化 | 卡数 | 引擎 / 版本 | Decode | Prefill | TTFT (短/中/长) | 上下文 (Max/实测) | Parity |
|---|---|---|---|---|---|---|---|---|
| Qwen3.8-Flash-Next | int3 experts g64 GPTQ + int4 g64 rest (W4A16) | 2×B65 | intel-arc-inference-server v1.12.0 | 231.54 | 3.8k @19K | 394ms / 4.96s@19K / 22.1s@92K | 256K / 92K | `unmeasured` |

## 逐格明细

| 格 | prompt tok | completion tok | TTFT s | cold_input tok/s | post_first tok/s | TPOT ms | e2e s | n_valid/n |
|---|---|---|---|---|---|---|---|---|
| p0_code_g1024 | 82 | 1024 | 0.4168 | 196.74 | 139.27 | 7.2 | 7.787 | 3/3 |
| p0_reasoning_g1024 | 105 | 335 | 0.3941 | 266.57 | 231.54 | 4.3 | 1.8268 | 3/3 |
| p27000_summarize_g512 | 18961 | 512 | 4.9553 | 3826.41 | 148.22 | 6.7 | 8.4404 | 3/3 |
| p131071_summarize_g512 | 91596 | 512 | 22.0644 | 4151.3 | 137.75 | 7.3 | 25.7853 | 3/3 |

> 数字来源：results.json（唯一数字源）；未测字段写「未测/未注明」。
