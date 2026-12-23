# Qwen3.8-Flash-Next 测速表 — 2026-12-23

口径：2×B65 · intel-arc-inference-server v1.13.0 · 冷前缀 · n=3 中位（预热丢弃）· post-first（tokSOut）· tier A

> 除非特别注明，均为 C1 单请求、`bench` 测速。

| 模型 | 量化 | 卡数 | 引擎 / 版本 | Decode | Prefill | TTFT (短/中/长) | 上下文 (Max/实测) | Parity |
|---|---|---|---|---|---|---|---|---|
| Qwen3.8-Flash-Next | int3 experts g64 GPTQ + int4 g64 rest (W4A16) | 2×B65 | intel-arc-inference-server v1.13.0 | 249.19 | 3.8k @19K | 377ms / 4.95s@19K / 22.0s@92K | 256K / 92K | `unmeasured` |

## 逐格明细

| 格 | prompt tok | completion tok | TTFT s | cold_input tok/s | post_first tok/s | TPOT ms | e2e s | n_valid/n |
|---|---|---|---|---|---|---|---|---|
| p0_code_g1024 | 82 | 1024 | 0.3794 | 212.93 | 143.61 | 7.0 | 7.5028 | 3/3 |
| p0_reasoning_g1024 | 105 | 343 | 0.3772 | 279.33 | 249.19 | 4.0 | 1.735 | 3/3 |
| p27000_summarize_g512 | 18960 | 512 | 4.952 | 3828.76 | 140.15 | 7.1 | 8.5755 | 3/3 |
| p131071_summarize_g512 | 91596 | 512 | 22.0263 | 4158.48 | 138.31 | 7.2 | 25.7208 | 3/3 |

> 数字来源：results.json（唯一数字源）；未测字段写「未测/未注明」。
