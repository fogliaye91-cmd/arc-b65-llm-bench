# arc-b65-llm-bench

**Language:** **English** | [简体中文](README.zh-CN.md)

Local LLM inference benchmark records on a dual Intel Arc Pro B65 workstation: testing standard, ledger, frozen fixtures and a reproducible harness.

> 📊 **Interactive dashboard (1×B65 / 2×B65 filters, 7 color palettes, version trend charts)**: [https://fogliaye91-cmd.github.io/arc-b65-llm-bench/](https://fogliaye91-cmd.github.io/arc-b65-llm-bench/)

- **Testing standard (gating rules)**: [`docs/TESTING-STANDARD.md`](docs/TESTING-STANDARD.md)
- **Lessons learned**: [`docs/LESSONS-LEARNED.md`](docs/LESSONS-LEARNED.md)
- **Ledger (DNR / WIN / OPEN)**: [`LEDGER.md`](LEDGER.md)
- **Hardware identity template**: [`profiles/dual-arc-pro-b65.json`](profiles/dual-arc-pro-b65.json)
- **Frozen fixtures**: [`fixtures/`](fixtures/) (sanity-12, parity-20, corpus, with `SHA256SUMS`)
- **Harness**: [`harness/run_bench.py`](harness/run_bench.py), [`harness/compile_report.py`](harness/compile_report.py)
- **Diorama prompt library (102 graded prompts)**: [`prompts/diorama-100.json`](prompts/diorama-100.json) (switch to the "Diorama Prompts" tab in the dashboard)
- **Raw results**: [`results/`](results/) (one directory per run_id)

## Hardware

| Item | Value |
|---|---|
| GPU | 2× Intel Arc Pro B65, 32.5 GB VRAM per card (~30.3 GiB usable) |
| Memory bandwidth | 608 GB/s (Intel ARK; note: B60 is 456 GB/s) |
| Host | AMD EPYC 7302 16-Core / 123.5 GiB RAM |
| Default topology | TP2 (two-card tensor parallel) |

## Measurement methodology

- Timing: client monotonic clock + streaming SSE; `post_first_rate` (tokSOut) = (completion−1) ÷ (first token → end) is the **primary metric**; five columns kept separate (TTFT / cold_input / post-first / TPOT / e2e), never merged
- Sampling: model-card / server defaults for speed; greedy temp=0 only for parity and quality judging
- Cold prefix: every measured request carries a unique entropy segment; verifies `cached_tokens == 0`
- Statistics: 1 warmup discarded + n=3 (Tier A) median; outputs must be ≥128 tokens to count as a headline
- Concurrency: C1 (single request) unless noted
- All numbers are **Tier A (self-reference)**; rows with `parity=unmeasured` are **speed observations only**, not the model's "answer speed" (standard §5.3)

## Cross-model comparison (selected best, as of 2026-12-23)

> Note: unless otherwise stated, all rows are **C1 single request**, client monotonic `bench` timing (Tier A self-reference). `parity=unmeasured` is a speed observation only. TTFT shows "short prompt / mid context / long context"; the number after `@` is the prompt token count.

| Model | Quantization | Cards | Engine / Version | Decode | Prefill | TTFT (short/mid/long) | Context (Max/tested) | Parity |
|---|---|---|---:|---|---:|---:|---|---|---|
| **qwen4-35b-uncensored** | W4A16 | 2×B65 | xenithium `v0.1.0` | **480.8** | 6.8k `@19K` | 31ms / — / 14.2s`@92K` | 1M / 92K | `unmeasured` |
| **qwen4-35b-a3b** | W4A16 | 2×B65 | intel-arc-infer `v1.13.0` | **394.7** | 8.4k `@19K` | 216ms / 2.24s`@19K` / 9.89s`@92K` | 1M / 92K | `unmeasured` |
| **qwen4-35b-a3b** | W4A16 | 1×B65 | xenithium `v0.2.0` | **369.3** | 4.7k `@92K` | 38ms / — / 19.6s`@92K` | 1M / 92K | `unmeasured` |
| **qwen38-flash-next** | int3 experts + int4 g64 | 2×B65 | intel-arc-infer `v1.13.0` | **249.2** | 3.8k `@19K` | 377ms / 4.95s`@19K` / 22.0s`@92K` | 262K / 92K | `unmeasured` |
| **hy4.1-flash** | IQ2_XXS gu / IQ2_S+IQ2_XXS dn + Q8_G32 dense + DERISKED 50-tensor overlay (uncensored) | 2×B65 | B-Line `v1.5.7` (TP2, DBlaze-V3 cut=0.05, GPU vision) | 119.9 | 873 `@19K` | 154ms / 21.3s@19K / 106.4s@90K | 256K / 90K | `unmeasured` |
| **nemochonk-mistral** | MXFP4+FP8 | 2×B65 | xe-serve `v0.18.0` | **95.1** | 4.1k `@14K` | 140ms / 3.34s`@14K` / 19.6s`@65K` | 262K / 65K | `unmeasured` |
| **muse-glimmer-1.5-30b** | INT4 QAT | 2×B65 | xe-serve `v0.18.0` | **95.2** | 2.7k `@13K` | 188ms / 4.89s`@13K` / 29.5s`@62K` | 1M / 62K | `unmeasured` |
| **deepseek-v4.1-flash-1214** | EXL3 2.25bpw | 2×B65 | xe-serve `v0.17.0` (PP2) | **27.3** | 1.5k `@63K` | 1.34s / 11.4s`@13K` / 42.4s`@63K` | 131K / 63K | `unmeasured` |

**Notable Trends:**
- **2026-12-26 B-Line v1.5.7 Hy4.1-flash DERISKED Tier A (2×B65, Tier A reasoning cell)**: reasoning **119.9** / code 88.71 / 27K summary 83.55 / 91K summary 70.28 post-first tok/s; prefill 873`@19K` / 845`@90K` tok/s; TTFT 131ms (48 tok) / 21.25s`@19K` / 106.37s`@90K`; sanity 9/12 (I3, I4, R4), quality strict 8/10 · semantic 8/10 (json, capital empty answers); status partial, `spec_parity unmeasured`. vs v1.5.6 stock (76.99 / 59.02 / 55.79 / 48.86, prefill 488 / 477, quality 10/10): reasoning +55.7%, code +50.3%, prefill +78.9%, but quality drops to 8/10 — and this run uses the DERISKED (uncensored) 50-tensor overlay, which on v1.5.6 only had a smoke test, so the delta is not a pure engine-version comparison.
- **2026-12-26 B-Line v1.5.6 Hy4.1-flash new model (2×B65, Tier A reasoning cell)**: reasoning **76.99** / code 59.02 / 27K summary 55.79 / 91K summary 48.86 post-first tok/s; prefill 488`@19K` / 477`@90K` tok/s; TTFT 142ms / 38.02s`@19K` / 188.51s`@90K`; KV int4 at 262K ctx, DBlaze-V3 (`--spec-mode exact --drafter-cut 0.05`), native GPU BF16 Vision on. Quality strict 10/10 · semantic 10/10; sanity 9/12 (greedy T=0 thinking self-doubt loop on I3/R4; with `--default-thinking off` sanity becomes 11/12, remaining T4 fail is plain-text function call format). `spec_parity unmeasured`.
- **2026-12-24 B-Line v1.5.1 dual-model Tier A (2×B65, Tier A reasoning cell)**: `muse-glimmer-1.5-30b` (DBlaze-P7, no KVQSA, 1M int4 KV) **229.6** tok/s (code 141.4; prefill 3175@18K; TTFT 93ms/38.29s@88K; sanity 8/12, quality strict 8/10 · semantic 9/10); `nemochonk-nano-95b-a7b` (DBlaze-2 V2 zero-flag default, 512K int4 KV) **142.2** tok/s (code 88.4; prefill 3117@19K; TTFT 96ms/36.36s@91K; sanity 12/12, quality 10/10). One best row per engine version: the v1.5.1 10-domain 512-tok cells (muse 162.9 / KVQSA 153.6) are not duplicated; `deepseek-v4.1-flash-1214` v0.19.0 updated from host-gb 42 (20.56) to host-gb 80 (**22.09**, code 26.20, prefill 1485@90K).
- **2026-12-22/23 intel-arc-inference-server v1.12.0 → v1.13.0 (Qwen3.8-Flash-Next int3, 2×B65 TP2, DFlash2)**: reasoning **231.5 → 249.2** (+7.6%) / code 139.3 → 143.6 (+3.1%) / 27K 148.2 → 140.2 (−5.4%) / 91K 137.8 → 138.3 (+0.4%) tok/s; prefill flat (3829`@19K` / 4158`@92K`); TTFT 377ms / 4.95s`@19K` / 22.0s`@92K`; sanity 12/12. v1.13.0 ran with `--vision on` (card0 expert residency 0.830 vs 0.842 when 1.12.0 was benchmarked with vision off).
- **2026-12-23 intel-arc-inference-server v1.13.0 Qwen4-35B-A3B dual-card (W4A16 AutoRound int4 g64, 1M ctx, vision on, DFlash2)**: reasoning **394.66** (1.9.1: 401.8, −1.8%) / code 262.54 (262.5, flat) / 27K 251.61 (250.9, +0.3%) / 91K **235.14** (213.9, +9.9%) tok/s; prefill 8449`@19K` / 9256`@92K` (1.9.1 8858`@92K`); TTFT 216ms / 2.24s`@19K` / 9.89s`@92K` (short TTFT 84→216 ms); sanity 12/12.
- **2026-12-23 xe-serve v0.19.0 four-model rerun (Tier A, n=3 median, cold prefix, post-first)**: `qwen4-35b-a3b-exl3-4.17` 1×B65 **214.01** tok/s (code 179.58; prefill 6631@19K; TTFT 56ms/2.85s@19K/15.90s@92K); `nemochonk-mistral` 2×B65 **136.88** tok/s (code 108.27; prefill 4754@19K; TTFT 166ms/3.96s@19K/25.59s@91K); `muse-glimmer-1.5-30b` 1×B65 **113.85** tok/s (code 62.56; prefill 1537@18K; TTFT 288ms/11.94s@18K/93.87s@88K); `deepseek-v4.1-flash-1214` 2×B65 PP2 host-gb 42 **20.56** tok/s (code 25.37; prefill 918@19K; TTFT 3.41s/20.19s@19K/69.22s@90K). All are the Tier A reasoning cell; the main table's v0.18.0 short-prompt code cell / different host-gb protocol are not directly comparable — magnitude reference only, main table not replaced.
- **2026-12-22 B-Line v1.4.2 → v1.5.0-rc1 dual-card (2×B65, 10 domains × 3 reps × 512 tok, T=1.0 p=0.95, post-first)**: `nemochonk-nano-95b-a7b` (MXFP4 experts + Q8_0 dense, KV int4, 512K ctx) v1.4.2 DBlaze-2 V2 **95.5** → v1.4.3 adaptive Wide-Tree cut=0.30 **151.1** → v1.4.4 zero-flag default **179.4** tok/s (TTFT 87→72→74 ms; Tier A reasoning cell 126.9, prefill 3158@19K, sanity 12/12, quality strict 10/10); `muse-glimmer-1.5-30b` (W4-g32 + QAT g256, KV int4, 1M ctx, DBlaze-P7, xhigh) v1.4.4 **159.5** tok/s (TTFT 92 ms; Tier A reasoning cell **217.6**, prefill 2680@18K, sanity 8/12, quality strict 7/10 · semantic 8/10); v1.5.0-rc1 Layer-1 Engram graft A/B: α=0 **162.3** / α=1 **138.1** tok/s (α=1 slows 8–12%, hard QA net +1 question, production stays on v1.4.4 without engram). **Note**: the 10-domain 512-tok protocol differs from the Tier A reasoning cell in the table and the 12-21 HTTP end-to-end protocol — not directly comparable.
- **2026-12-22 Qwen3.8-Flash-Next × intel-arc-inference-server v1.12.0 (official int3 expert export, 2×B65 TP2, DFlash2, 262K ctx, bf16 KV)**: Tier A reasoning cell **231.5** tok/s (code 139.3 / 27K summary 148.2 / 91K summary 137.8); prefill 3826`@19K` / 4151`@92K`; TTFT 0.394s / 4.96s`@19K` / 22.1s`@92K`; sanity 12/12; `spec_parity unmeasured`. About 50% higher than the older 2026-12-10 xenithium v0.1.0 row (154.0, same 262K/92K points), but engine and quantization differ — magnitude reference only.
- `nemochonk-mistral` on the `xe-serve` series shows consecutive decode regressions with small prefill gains: `v0.16.1` 116.4 → `v0.17.0` 105.9 → `v0.18.0` 95.1 tok/s (prefill 3.8k → 4.1k → 4.1k `@13-14K`); spec acceptance 57.7% → 47.6% → 39.1% over the same runs, within sampling noise — no engine regression identified.
- `deepseek-v4.1-flash-1214`: `v0.16.0` 33.9 (reasoning short cell) → `v0.16.1-opt` 25.0 → `v0.17.0` 27.3 tok/s (`--moe-host-gb 80`, ~29% higher than 32G's 21.2). Note `v0.17.0`'s prefill point is 63.5K and `v0.16.0`'s is 89.8K — magnitude reference only.
- **2026-12-21 B-Line v1.4.2-rc1 dual-card first run (⚠️ HTTP end-to-end protocol, includes prefill, not post-first tokSOut)**: `muse-glimmer-1.5-30b` (W4-g32 + QAT g256 overlay, DBlaze-P7, int4 KV, 131K ctx) greedy 600 tok n=3 median **162.7** tok/s (GSM8K-style 202.4 / Chinese 161.9 / code 162.7; xhigh; `low` drops to 89.5, acceptance 9%), sampled T=1/p=0.95/k=64: GSM8K 170.4 / Chinese 99.6; prefill 2536@168; acceptance 22–29%; vs upstream 2×B70 (greedy 292.4 / sampled 243.7) ≈ 0.70× (20 vs 32 Xe cores). `nemochonk-nano-95b-a7b` (MXFP4+Q8 pack, TP2 int8-v4, 16K ctx, MTP-3) greedy **76.2** tok/s (208 tok single run) / 85.8 (74 tok short answer), prefill 322@25, ≈ 0.7× 2×B70 (114–120), single run without n=3. TTFT / long context / quality not measured, `spec_parity unmeasured`. **Not directly comparable with the post-first numbers in the table.**
- **2026-12-21 single-card supplement (Tier A 4 cells / server default)**: `qwen4-35b-uncensored` 1×B65 `xenithium v0.2.0` **349.1** tok/s (same Tier A reasoning cell as dual-card 480.8, about −27%); `muse-glimmer-1.5-30b` 1×B65 `xe-serve v0.18.0` **107.2** tok/s (code cell 56.1, 27K summary 45.9, 88K summary 16.5). Note: the xe-serve rows in the old table use the short-prompt coding cell as decode; the Tier A reasoning cell here is a different protocol and cannot be compared directly with 95.2 / 77.9.
- `muse-glimmer-1.5-30b` single→dual card gain is limited: `v0.17.0-rc.1` single 67.1 → dual 77.9 tok/s (+16%, prefill 1.6k→2.7k gains more), `v0.18.0` dual 95.2; decode is limited by drafter acceptance (12–20%), not bandwidth.

<details>
<summary><b>Click to expand: full historical comparison table (2026-12-05 ~ 2026-12-26, 61 rows)</b></summary>

| Date | Model | Quantization | Cards | Engine | Decode | Prefill | Context | TTFT | Concurrency | Method |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-26 | hy4.1-flash (DERISKED) ★ | IQ2_XXS gu / IQ2_S+IQ2_XXS dn + Q8_G32 dense + Blackfrost DERISKED 50-tensor overlay（KV int4） | 2×B65 | B-Line v1.5.7（TP2，DBlaze-V3 `--spec-mode exact --drafter-cut 0.05`，原生 GPU BF16 Vision，4 slots，Tier A） | 119.9 tok/s（reasoning 格；code 88.71） | 873 tok/s @ 18552 tok | 262144 max / 89925 实测 | 131 ms（48 tok）/ 21.25 s（18552 tok）/ 106.37 s（89925 tok） | C1（单请求） | bench（Tier A，n=3，status partial，sanity 9/12，quality 8/10·8/10，parity unmeasured） |
| 2026-12-26 | hy4.1-flash ★ | IQ2_XXS gu / IQ2_S+IQ2_XXS dn + Q8_G32 dense（KV int4） | 2×B65 | B-Line v1.5.6（TP2，DBlaze-V3 `--spec-mode exact --drafter-cut 0.05`，原生 GPU BF16 Vision，Tier A） | 76.99 tok/s（reasoning 格；code 59.02） | 488.0 tok/s @ 18553 tok | 262144 max / 89925 实测 | 142 ms / 38.02 s（18553 tok）/ 188.51 s（89925 tok） | C1（单请求） | bench（Tier A，n=3，status partial，sanity 9/12，parity unmeasured） |
| 2026-12-24 | muse-glimmer-1.5-30b ★ | weights W4-g32 + QAT g256 (KV int4) | 2×B65 | B-Line v1.5.1 (TP2, DBlaze-P7, no KVQSA, Tier A) | 229.6 tok/s | 3175 tok/s @ 18368 tok | 1048576 max / 88317 tested | 93 ms (179 tok)/ 38.29 s (88317 tok) | C1 (single request) | bench |
| 2026-12-24 | nemochonk-nano-95b-a7b ★ | weights MXFP4 experts + Q8_0 dense (KV int4) | 2×B65 | B-Line v1.5.1 (TP2, DBlaze-2 V2, Tier A) | 142.2 tok/s | 3117 tok/s @ 18840 tok | 524288 max / 91364 tested | 96 ms (42 tok)/ 36.36 s (91364 tok) | C1 (single request) | bench |
| 2026-12-23 | nemochonk-nano-95b-a7b ★ | weights MXFP4 experts + Q8_0 dense (KV int4) | 2×B65 | B-Line v1.5.0 (TP2, DBlaze-2 V2 zero-flag default) | 179.0 tok/s | not measured | 524288 max / long ctx n/a | 62 ms (short prompt) | C1 (single request) | bench (10 domains x 512 tok, T=1.0 p=0.95, n=3, post-first) |
| 2026-12-23 | muse-glimmer-1.5-30b ★ | weights W4-g32 + QAT g256 (KV int4) | 2×B65 | B-Line v1.5.0 (TP2, DBlaze-P7) | 158.3 tok/s | not measured | 1048576 max / long ctx n/a | 92 ms (short prompt) | C1 (single request) | bench (10 domains x 512 tok, T=1.0 p=0.95, n=3, post-first) |
| 2026-12-23 | qwen38-flash-next ★ | 权重 int3 专家 + int4 g64（KV bf16） | 2×B65 | intel-arc-inference-server v1.13.0（TP2，DFlash2，视觉） | 249.19 tok/s | 3828.76 tok/s @ 18960 tok | 262K max / 91596 实测 | 0.377 s（105 tok）/ 4.95 s（18960 tok）/ 22.03 s（91596 tok） | C1（单请求） | bench 测速 |
| 2026-12-23 | qwen4-35b-a3b ★ | 权重 W4A16（AutoRound int4 g64；KV bf16） | 2×B65 | intel-arc-inference-server v1.13.0（TP2，DFlash2，视觉） | 394.66 tok/s | 8448.7 tok/s @ 18930 tok | 1M max / 91566 实测 | 0.216 s（76 tok）/ 2.24 s（18930 tok）/ 9.89 s（91566 tok） | C1（单请求） | bench 测速 |
| 2026-12-23 | qwen4-35b-a3b-exl3-4.17 ★ | weights EXL3 4.17bpw (PLE ngram int8, KV int8) | 1×B65 | xe-serve v0.19.0 (TP1, MTP-K2, max-seq 262144) | 214.01 tok/s (reasoning cell; code 179.58) | 6631 tok/s @ 18930 tok | 262144 max / 91566 tested | 0.056 s (76 tok)/ 2.85 s (18930 tok)/ 15.90 s (91566 tok) | C1 (single request) | bench (Tier A, n=3 median, cold prefix, post-first) |
| 2026-12-23 | nemochonk-mistral ★ | weights MXFP4 experts + FP8 dense (KV FP8) | 2×B65 | xe-serve v0.19.0 (TP2, mtp-k 3, max-seq 262144) | 136.88 tok/s (reasoning cell; code 108.27) | 4754 tok/s @ 18840 tok | 262144 max / 91364 tested | 0.166 s (61 tok)/ 3.96 s (18840 tok)/ 25.59 s (91364 tok) | C1 (single request) | bench (Tier A, n=3 median, cold prefix, post-first) |
| 2026-12-23 | muse-glimmer-1.5-30b ★ | weights INT4 QAT (W4A8, gs=256; KV global int4 / SWA FP16) | 1×B65 | xe-serve v0.19.0 (TP1, device 1, dflash-k 11, max-seq 262144) | 113.85 tok/s (reasoning cell; code 62.56) | 1537 tok/s @ 18355 tok | 262144 max / 88305 tested | 0.288 s (186 tok)/ 11.94 s (18355 tok)/ 93.87 s (88305 tok) | C1 (single request) | bench (Tier A, n=3 median, cold prefix, post-first) |
| 2026-12-23 | deepseek-v4.1-flash-1214 | EXL3 2.25bpw (Engram FP8) | 2×B65 | xe-serve v0.19.0 (PP2 auto, host-gb 80, DSpark 5, max-seq 131072, yoco auto) | 22.09 tok/s (reasoning cell; code 26.20) | 1485 tok/s @ 89842 tok (27K 1203) | 131072 max / 89842 tested | 2.10 s (77 tok)/ 15.40 s (18537 tok)/ 60.49 s (89842 tok) | C1 (single request) | bench (Tier A, n=3 median, cold prefix, post-first) |
| 2026-12-22 | muse-glimmer-1.5-30b ★ | weights W4-g32 + QAT g256 (KV int4) | 2×B65 | B-Line v1.5.0-rc1 (TP2, DBlaze-P7, Engram α=1) | 138.1 tok/s | not measured | 1048576 max / long ctx n/a | 96 ms (short prompt) | C1 (single request) | bench (10 domains x 512 tok, T=1.0 p=0.95, n=3, post-first) |
| 2026-12-22 | muse-glimmer-1.5-30b ★ | weights W4-g32 + QAT g256 (KV int4) | 2×B65 | B-Line v1.5.0-rc1 (TP2, DBlaze-P7, Engram α=0 off) | 162.3 tok/s | not measured | 1048576 max / long ctx n/a | 92 ms (short prompt) | C1 (single request) | bench (10 domains x 512 tok, T=1.0 p=0.95, n=3, post-first) |
| 2026-12-22 | muse-glimmer-1.5-30b ★ | weights W4-g32 + QAT g256 (KV int4) | 2×B65 | B-Line v1.4.4 (TP2, DBlaze-P7, Tier A) | 217.6 tok/s | 2680 tok/s @ 18367 tok | 1048576 max / 88316 tested | 94 ms (179 tok)/ 42.20 s (88316 tok) | C1 (single request) | bench |
| 2026-12-22 | nemochonk-nano-95b-a7b ★ | weights MXFP4 experts + Q8_0 dense (KV int4) | 2×B65 | B-Line v1.4.4 (TP2, DBlaze-2 V2, Tier A) | 126.9 tok/s | 3158 tok/s @ 18840 tok | 524288 max / 91364 tested | 98 ms (42 tok)/ 35.70 s (91364 tok) | C1 (single request) | bench |
| 2026-12-22 | nemochonk-nano-95b-a7b ★ | weights MXFP4 experts + Q8_0 dense (KV int4) | 2×B65 | B-Line v1.4.4 (TP2, DBlaze-2 V2 zero-flag default) | 179.4 tok/s | not measured | 524288 max / long ctx n/a | 74 ms (short prompt) | C1 (single request) | bench (10 domains x 512 tok, T=1.0 p=0.95, n=3, post-first) |
| 2026-12-22 | muse-glimmer-1.5-30b ★ | weights W4-g32 + QAT g256 (KV int4) | 2×B65 | B-Line v1.4.4 (TP2, DBlaze-P7) | 159.5 tok/s | not measured | 1048576 max / long ctx n/a | 92 ms (short prompt) | C1 (single request) | bench (10 domains x 512 tok, T=1.0 p=0.95, n=3, post-first) |
| 2026-12-22 | nemochonk-nano-95b-a7b ★ | weights MXFP4 experts + Q8_0 dense (KV int4) | 2×B65 | B-Line v1.4.3 (TP2, DBlaze-2 V2 tw7 cut=0.30) | 151.1 tok/s | not measured | 524288 max / long ctx n/a | 72 ms (short prompt) | C1 (single request) | bench (10 domains x 512 tok, T=1.0 p=0.95, n=3, post-first) |
| 2026-12-22 | nemochonk-nano-95b-a7b ★ | weights MXFP4 experts + Q8_0 dense (KV int4) | 2×B65 | B-Line v1.4.2 (TP2, DBlaze-2 V2) | 95.5 tok/s | not measured | 524288 max / long ctx n/a | 87 ms (short prompt) | C1 (single request) | bench (10 domains x 512 tok, T=1.0 p=0.95, n=3, post-first) |
| 2026-12-22 | qwen38-flash-next ★ | weights int3 experts + int4 g64 (KV bf16) | 2×B65 | intel-arc-inference-server v1.12.0 (TP2, DFlash2) | 231.54 tok/s | 3826.41 tok/s @ 18961 tok | 262K max / 91596 tested | 0.394 s (105 tok)/ 4.96 s (18961 tok)/ 22.06 s (91596 tok) | C1 (single request) | bench |
| 2026-12-21 | muse-glimmer-1.5-30b ★ | weights W4-g32 + QAT g256 (KV int4) | 2×B65 | B-Line v1.4.2-rc1 (TP2, DBlaze-P7) | 162.7 tok/s | 2536 tok/s @ 168 tok | 131072 max / long ctx n/a | not measured | C1 (single request) | HTTP end-to-end (incl. prefill, xhigh, n=3 median) |
| 2026-12-21 | nemochonk-nano-95b-a7b ★ | weights MXFP4 experts + Q8_0 dense (KV int8-v4) | 2×B65 | B-Line v1.4.2-rc1 (TP2, MTP-3) | 76.2 tok/s | 322 tok/s @ 25 tok | 16384 max / long ctx n/a | not measured | C1 (single request) | HTTP end-to-end (greedy, single run) |
| 2026-12-21 | muse-glimmer-1.5-30b ★ | weights INT4 QAT (W4A8, gs=256; KV global int4 / SWA FP16) | 1×B65 | xe-serve v0.18.0 (TP1, device 1) | 107.15 tok/s | 1530 tok/s @ 18357 tok | 1M max / 88306 tested | 0.339 s (186 tok)/ 12.00 s (18357 tok)/ 94.20 s (88306 tok) | C1 (single request) | bench (Tier A 4 cells) |
| 2026-12-21 | qwen4-35b-uncensored ★ | weights W4A16 (KV int8-v4) | 1×B65 | xenithium-server v0.2.0 (TP1, GPU0) | 349.1 tok/s | 5297 tok/s @ 18929 tok | 1M max / 91565 tested | 0.037 s (77 tok)/ 3.57 s (18929 tok)/ 19.08 s (91565 tok) | C1 (single request) | bench (Tier A 4 cells) |
| 2026-12-20 | muse-glimmer-1.5-30b ★ | weights INT4 QAT (W4A8, gs=256; KV global int4 / SWA FP16) | 2×B65 | xe-serve v0.18.0 (TP2) | 95.23 tok/s | 2719 tok/s @ 13298 tok | 1M max / 62448 tested | 0.188 s (172 tok)/ 4.89 s (13298 tok)/ 29.49 s (62448 tok) | C1 (single request) | bench |
| 2026-12-20 | nemochonk-mistral ★ | weights MXFP4 experts + FP8 dense (KV FP8) | 2×B65 | xe-serve v0.18.0 (TP2) | 95.1 tok/s | 4079 tok/s @ 13617 tok | 262K max / 64505 tested | 0.140 s (38 tok)/ 3.34 s (13617 tok)/ 19.61 s (64505 tok) | C1 (single request) | bench |
| 2026-12-20 | muse-glimmer-1.5-30b ★ | weights INT4 QAT (W4A8, gs=256; KV global int4 / SWA FP16) | 2×B65 | xe-serve v0.17.0 (TP2) | 92.95 tok/s | 2746 tok/s @ 13300 tok | 1M max / 62449 tested | 0.176 s (172 tok)/ 4.84 s (13300 tok)/ 29.48 s (62449 tok) | C1 (single request) | bench |
| 2026-12-20 | nemochonk-mistral ★ | weights MXFP4 experts + FP8 dense (KV FP8) | 2×B65 | xe-serve v0.17.0 (TP2) | 105.9 tok/s | 4109 tok/s @ 13618 tok | 262K max / 64505 tested | 0.152 s (41 tok)/ 3.31 s (13618 tok)/ 19.36 s (64505 tok) | C1 (single request) | bench |
| 2026-12-20 | deepseek-v4.1-flash-1214 | EXL3 2.25bpw (Engram FP8) | 2×B65 | xe-serve v0.17.0 (PP2, host-gb 80) | 27.33 tok/s | 1498 tok/s @ 63480 tok | 131072 max / 63480 tested | 1.34 s (61 tok)/ 11.42 s (13402 tok)/ 42.38 s (63480 tok) | C1 (single request) | bench |
| 2026-12-19 | muse-glimmer-1.5-30b ★ | weights INT4 QAT (W4A8, gs=256; KV global int4 / SWA FP16) | 2×B65 | xe-serve v0.17.0-rc.1 (TP2) | 77.85 tok/s | 2699 tok/s @ 13298 tok | 1M max / 62449 tested | 0.189 s (172 tok)/ 4.93 s (13298 tok)/ 30.54 s (62449 tok) | C1 (single request) | bench |
| 2026-12-19 | muse-glimmer-1.5-30b ★ | weights INT4 QAT (W4A8, gs=256; KV global int4 / SWA FP16) | 1×B65 | xe-serve v0.17.0-rc.1 | 67.09 tok/s | 1564 tok/s @ 13299 tok | 262K max / 62449 tested | 0.333 s (173 tok)/ 8.50 s (13299 tok)/ 58.41 s (62449 tok) | C1 (single request) | bench |
| 2026-12-19 | nemochonk-mistral ★ | weights MXFP4 experts + FP8 dense (KV FP8) | 2×B65 | xe-serve v0.16.1 | 116.44 tok/s | 3828 tok/s @ 13616 tok | 262K max / 64505 tested | 0.153 s (43 tok)/ 3.56 s (13616 tok)/ 20.92 s (64505 tok) | C1 (single request) | bench |
| 2026-12-19 | nemochonk-mistral (agent task (real frontend coding task)) | weights MXFP4 experts + FP8 dense (KV FP8) | 2×B65 | xe-serve v0.16.1 | 88.7–102.5 tok/s (in-task median) | not measured (prefix cache hit 97.7-98.3%) | 262K max / 167638 tested | 0.42–0.53 s (median)/ 18.3 s (max) | C1 (serial) | simulated agent workload |
| 2026-12-18 | deepseek-v4.1-flash-1214 | EXL3 2.25bpw (Engram FP8) | 2×B65 | xe-serve v0.16.1-opt | 24.97 tok/s | 1337 tok/s @ 89842 tok | 131072 max / 89842 tested | 1.89 s (76 tok)/ 67.20 s (89842 tok) | C1 (single request) | bench |
| 2026-12-17 | deepseek-v4.1-flash-1214 ★ | EXL3 2.25bpw (Engram FP8) | 2×B65 | xe-serve v0.16.0 | 33.94 tok/s | 1373 tok/s @ 89840 tok | 131072 max / 89840 tested | 1.16 s (75 tok)/ 65.42 s (89840 tok) | C1 (single request) | bench |
| 2026-12-17 | qwen4-35b-a3b ★ | weights W4A16 (experts int4 + dense int8) | 1×B65 | xenithium-server v0.2.0 | 369.3 tok/s | 4661 tok/s @ 91567 tok | 1M max / 91567 tested | 38 ms (74 tok)/ 19.64 s (91567 tok) | C1 (single request) | bench |
| 2026-12-17 | qwen4-35b-a3b ★ | weights W4A16 | 1×B65 | intel-arc-inference-server v1.9.1 | 307.1 tok/s | 4926 tok/s @ 91566 tok | 262K max / 91566 tested | 78 ms (76 tok)/ 18.59 s (91566 tok) | C1 (single request) | bench |
| 2026-12-17 | qwen4-35b-a3b ★ | weights W4A16 | 2×B65 | intel-arc-inference-server v1.9.1 | 401.8 tok/s | 8858 tok/s @ 91566 tok | 1M max / 97557 tested | 84 ms (76 tok)/ 10.34 s (91566 tok) | C1 (single request) | bench |
| 2026-12-16 | qwen4-35b-a3b | weights W4A16 (experts int4 + dense int8) | 2×B65 | xenithium-server v0.2.0 | 392 tok/s (client-side; server-side 330) | n/a | 1M max / n/a (tested) | 32.3 ms | C1 (single request) | bench |
| 2026-12-16 | qwen4-35b-a3b-exl3-4.17 | EXL3 4.17bpw | 2×B65 | xe-serve v0.15.0-opt | 264.5 tok/s | n/a | n/a | 39.0 ms | C1 (single request) | bench |
| 2026-12-10 | qwen4-35b-uncensored ★ | weights W4A16 | 2×B65 | xenithium-server v0.1.0 | 480.8 tok/s | 6823 tok/s @ 18930 tok | 1M max / 91566 tested | 31 ms (51 tok)/ 14.21 s (91566 tok) | C1 (single request) | bench |
| 2026-12-10 | qwen4-35b-a3b ★ | weights W4A16 | 2×B65 | xenithium-server v0.1.0 | 436.1 tok/s | 6819 tok/s @ 18928 tok | 1M max / 91566 tested | 32 ms (51 tok)/ 14.21 s (91566 tok) | C1 (single request) | bench |
| 2026-12-10 | qwen38-flash-next ★ | weights W4A16 | 2×B65 | xenithium-server v0.1.0 | 154.0 tok/s | 2933 tok/s @ 18959 tok | 262K max / 91594 tested | 133 ms / 32.01 s (91594 tok) | C1 (single request) | bench |
| 2026-12-09 | qwen4-35b-a3b (Xenithium prod B-Line) | 4-bit experts + int8 dense | 2×B65 | xenithium B-Line tuned build | 404 tok/s | n/a | 1M max | 34.4 ms | C1 (single request) | bench |
| 2026-12-09 | qwen4-35b-a3b (Xenithium official v0.1.0) | 4-bit experts + int8 dense | 2×B65 | xenithium-server v0.1.0 | 269 tok/s | n/a | 262K max | 39.4 ms | C1 (single request) | bench |
| 2026-12-09 | qwen4-35b-a3b (Xenithium prod B-Line) | 4-bit experts + int8 dense | 1×B65 | xenithium B-Line tuned build | 289 tok/s | n/a | 1M max | 42.2 ms | C1 (single request) | bench |
| 2026-12-09 | qwen4-35b-a3b (Xenithium official v0.1.0) | 4-bit experts + int8 dense | 1×B65 | xenithium-server v0.1.0 | 130 tok/s | n/a | 262K max | 40.9 ms | C1 (single request) | bench |
| 2026-12-09 | qwen38-flash-next (Xenithium prod B-Line) | 4-bit experts + int8 dense | 2×B65 | xenithium B-Line tuned build | 150 tok/s | n/a | n/a | 114 ms | C1 (single request) | bench |
| 2026-12-09 | qwen38-flash-next (Xenithium official v0.1.0) | 4-bit experts + int8 dense | 2×B65 | xenithium-server v0.1.0 | 74.3 tok/s | n/a | n/a | 148 ms | C1 (single request) | bench |
| 2026-12-07 | qwen4-35b-a3b ※old round | weights W4A16 | 2×B65 | xenithium-server version not captured | 461.0 tok/s | 8040 tok/s @ 41441 tok | 1M max / 198143 tested | 30 ms (51 tok)/ 26.5 s (198143 tok) | C1 (single request) | bench |
| 2026-12-07 | qwen38-flash-next ※old round A | weights W4A16 | 2×B65 | xenithium-server version not captured | 167.4 tok/s | 3020 tok/s @ 18960 tok | 262K max / 91596 tested | 99 ms / 31.47 s (91596 tok) | C1 (single request) | bench |
| 2026-12-07 | qwen38-flash-next ※old round B | weights W4A16 | 2×B65 | xenithium-server version not captured | 187.1 tok/s | 2988 tok/s @ 41470 tok | 262K max / 198166 tested | 102 ms / 70.8 s (198166 tok) | C1 (single request) | bench |
| 2026-12-05 | qwen4-35b-a3b (Xenithium ported build) | 4-bit experts + int8 dense | 2×B65 | xenithium ported build | 363 tok/s (mixed median) | ~8100 tok/s @ 32K | 1M max | 32–47 ms | C1; 16-stream total 931 tok/s | bench |
| 2026-12-05 | qwen4-35b-a3b (Xenithium ported build, drafter off) | 4-bit experts + int8 dense | 2×B65 | xenithium ported build | 172 tok/s | n/a | 1M max | n/a | C1 (single request) | bench |
| 2026-12-05 | qwen4-35b-a3b (Xenithium ported build) | 4-bit experts + int8 dense | 1×B65 | xenithium ported build | 263 tok/s | n/a | 1M max | 38–55 ms | C1 (single request) | bench |
| 2026-12-05 | qwen4-35b-a3b (Xenithium ported build, drafter off) | 4-bit experts + int8 dense | 1×B65 | xenithium ported build | 130 tok/s | n/a | 1M max | n/a | C1 (single request) | bench |
| 2026-12-05 | qwen4-35b-a3b | Q4_K_M + experts LRU | 1×B65 | inferzero | 50+ tok/s | not measured | 256K max | n/a | C1 (single request) | manual (not bench) |
| 2026-12-05 | qwen4-35b-a3b (llama.cpp Vulkan) | Q4_K_M | 1×B65 | llama.cpp Vulkan | 44.2 tok/s | 570 tok/s @ 32K | 256K max | n/a | C1 (single request) | bench |
| 2026-12-05 | qwen4-35b-a3b (llama.cpp Vulkan) | Q4_K_M | 2×B65 | llama.cpp Vulkan | 38.4 tok/s | n/a | 256K max | n/a | C1 (single request) | bench |
| 2026-12-05 | qwen4-35b-a3b (llama.cpp SYCL) | Q4_K_M | 2×B65 | llama.cpp SYCL | 7.3–7.6 tok/s | 708.9 tok/s @ 32K | 256K max | n/a | C1 (single request) | bench |

Legend: ★ = measured in that round · ※ = historical round entered as-is. 3 rows of external-engine / other-machine reference data (not local 2×B65 measurements) are excluded.
Protocol differences per round and configuration A/Bs are in [`docs/ROUND-NOTES.md`](docs/ROUND-NOTES.md); ledger in [`LEDGER.md`](LEDGER.md).

</details>

> Ledger (WIN/DNR/OPEN): [`LEDGER.md`](LEDGER.md) · per-round notes: [`docs/ROUND-NOTES.md`](docs/ROUND-NOTES.md)


## Known limitations

1. Except where noted, the comparison table is all **Tier A** and most rows are `spec_parity unmeasured`; per standard §9 these are self-reference only and must not be treated as external conclusions.
2. Protocols differ across rounds: from 2026-12-10 onward it is the Tier A 4-cell protocol; 12-16, 12-07 and 12-05 use their own suites (noted in the table) — compare magnitudes only.
3. Concurrency is largely blank: almost all rows are C1; only the 12-05 row records a 16-stream aggregate of 931 tok/s.
4. Quality evaluation, vision input and the full Tier B/C matrix (n=5, 18 cells) have not been run yet.
5. `fixtures/corpus` is frozen template-generated technical text (4 files, ~276 KB each, about half the lines unique after dedup) used to fill long prompts; it is not real external corpus and falls short of standard §3.3 "diverse natural text". **Tier B TODO**: replace with real open-source text slices (Wikipedia / open-source repositories) to avoid inflated speculative decoding (DFlash2 / DSpark) acceptance.
6. Since 2026-12-17 rounds are recorded in `LEDGER.md` (WIN-006 onward, ascending by date); 11 run directories ship raw data in `results/` as of 2026-12-26, the rest are marked `archived (not in repo)`.

## License

[Apache License 2.0](LICENSE). When citing data or conclusions from this project, please include the repository URL and the corresponding run_id / WIN number.

## Reproduce

```bash
# 1) Start an OpenAI-compatible server (any engine) and set the endpoint
export BENCH_URL=http://127.0.0.1:8000/v1
export BENCH_API_KEY=...            # optional

# 2) Tier A speed (4 cells, 1 warmup + n=3 median)
python3 harness/run_bench.py --model <served-name> --suite speed --tier A --n 3 \
    --out runs/<run_id>

# 3) sanity 12 / quality 10 / parity 20
python3 harness/run_bench.py --model <served-name> --suite sanity  --out runs/<run_id>
python3 harness/run_bench.py --model <served-name> --suite quality --out runs/<run_id>
python3 harness/run_bench.py --model <served-name> --suite parity  --parity-items 20 \
    --parity-label drafter-on --out runs/<run_id>

# 4) Render the 11-column table from results.json
python3 harness/compile_report.py --run runs/<run_id> --out runs/<run_id>/tables.md

# 5) Verify the frozen fixtures are unchanged
cd fixtures && sha256sum -c SHA256SUMS
```

The harness depends only on the Python 3 standard library; no endpoints, keys or local paths are built in. `--tier B` runs the full 18-cell matrix and takes longer.

## Diorama prompt library

`prompts/diorama-100.json` contains 102 diorama-scene prompts (No. 00 + 0A + 01–100) for same-prompt cross-model image/modeling tests. Switch to the "Diorama Prompts" tab at the top of the dashboard to filter by difficulty, search, and click a title to copy; the page shares the same 7 color palettes as the benchmark dashboard (the switcher shows color swatches only).

- Difficulty rule (by length and paragraph count): **Easy** ≤350 chars and ≤5 paragraphs; **Hard** ≥1200 chars or ≥20 paragraphs; the rest are **Medium**. Distribution: Easy 40 / Medium 37 / Hard 25.
- Model-brand fields and brand wording from the original sources were removed; only source and author info is kept; No. `00` "pelican riding a bicycle" and `0A` "Spartan pelican long ride" are original to this library.
- The page data is embedded in `docs/prompts.js` (`PROMPT_DATA`), identical to `prompts/diorama-100.json`, for static GitHub Pages deployment.
