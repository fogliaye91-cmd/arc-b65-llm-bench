# arc-b65-llm-bench

**语言 / Language:** [English](README.md) | **简体中文**

双路 Intel Arc Pro B65 工作站上的本地 LLM 推理基准测试记录：测试规范、台账、冻结题库与可复现 harness。

> 📊 **在线交互式看板（支持 1×B65 / 2×B65 筛选、多配色切换、版本趋势图）**：[https://fogliaye91-cmd.github.io/arc-b65-llm-bench/](https://fogliaye91-cmd.github.io/arc-b65-llm-bench/)

- **测试规范（出数门槛）**：[`docs/TESTING-STANDARD.md`](docs/TESTING-STANDARD.md)
- **避坑指南**：[`docs/LESSONS-LEARNED.md`](docs/LESSONS-LEARNED.md)
- **台账（DNR / WIN / OPEN）**：[`LEDGER.md`](LEDGER.md)
- **硬件身份模板**：[`profiles/dual-arc-pro-b65.json`](profiles/dual-arc-pro-b65.json)
- **冻结题库**：[`fixtures/`](fixtures/)（sanity-12、parity-20、语料，附 `SHA256SUMS`）
- **harness**：[`harness/run_bench.py`](harness/run_bench.py)、[`harness/compile_report.py`](harness/compile_report.py)
- **微缩场景题库（102 条分级提示词）**：[`prompts/diorama-100.json`](prompts/diorama-100.json)（在线看板切到「微缩场景题库」页）
- **原始结果**：[`results/`](results/)（按 run_id 分目录）

## 硬件

| 项 | 值 |
|---|---|
| GPU | 2× Intel Arc Pro B65，32.5 GB 显存/卡（可用约 30.3 GiB） |
| 显存带宽 | 608 GB/s（Intel ARK；注意 B60 是 456 GB/s） |
| 主机 | AMD EPYC 7302 16-Core / 123.5 GiB RAM |
| 默认拓扑 | TP2（双卡张量并行） |

## 口径声明

- 计时：客户端单调钟 + 流式 SSE，`post_first_rate`（tokSOut）= (completion−1) ÷ (首 token → 结束)，**主指标**；五列分列（TTFT / cold_input / post-first / TPOT / e2e），从不合并
- 采样：速度用 model-card / server 默认；greedy temp=0 只用于 parity 与质量判定
- 冷前缀：每个实测请求带唯一熵段，校验 `cached_tokens == 0`
- 统计：预热 1 次丢弃 + n=3（Tier A）取中位；输出 ≥128 token 才算 headline
- 并发：除注明外均为 C1（单请求）
- 所有数字均为 **Tier A（自用参考）**；`parity=unmeasured` 的条目**仅作速度观察**，不是该模型的「答案速度」（标准 §5.3）

## 横向对比表（精选最优 · 截至 2026-12-23）

> 统一说明：除非特别注明，均为 **C1 单请求**、客户端单调钟 `bench` 测速（Tier A 自用参考）。`parity=unmeasured` 仅作速度观察。TTFT 三格为「短 prompt / 中长上下文 / 长上下文」，`@` 后是 prompt token 数。

| 模型 | 量化 | 卡数 | 引擎 / 版本 | Decode | Prefill | TTFT (短/中/长) | 上下文 (Max/实测) | Parity |
|---|---|---|---|---:|---:|---|---|---|
| **qwen4-35b-uncensored** | W4A16 | 2×B65 | xenithium `v0.1.0` | **480.8** | 6.8k `@19K` | 31ms / — / 14.2s`@92K` | 1M / 92K | `unmeasured` |
| **qwen4-35b-a3b** | W4A16 | 2×B65 | intel-arc-infer `v1.13.0` | **394.7** | 8.4k `@19K` | 216ms / 2.24s`@19K` / 9.89s`@92K` | 1M / 92K | `unmeasured` |
| **qwen4-35b-a3b** | W4A16 | 1×B65 | xenithium `v0.2.0` | **369.3** | 4.7k `@92K` | 38ms / — / 19.6s`@92K` | 1M / 92K | `unmeasured` |
| **qwen38-flash-next** | int3 experts + int4 g64 | 2×B65 | intel-arc-infer `v1.13.0` | **249.2** | 3.8k `@19K` | 377ms / 4.95s`@19K` / 22.0s`@92K` | 262K / 92K | `unmeasured` |
| **hy4.1-flash** | IQ2_XXS gu / IQ2_S+IQ2_XXS dn + Q8_G32 dense + DERISKED 50-tensor overlay (uncensored) | 2×B65 | B-Line `v1.5.7` (TP2, DBlaze-V3 cut=0.05, GPU vision) | 119.9 | 873 `@19K` | 154ms / 21.3s@19K / 106.4s@90K | 256K / 90K | `unmeasured` |
| **nemochonk-mistral** | MXFP4+FP8 | 2×B65 | xe-serve `v0.18.0` | **95.1** | 4.1k `@14K` | 140ms / 3.34s`@14K` / 19.6s`@65K` | 262K / 65K | `unmeasured` |
| **muse-glimmer-1.5-30b** | INT4 QAT | 2×B65 | xe-serve `v0.18.0` | **95.2** | 2.7k `@13K` | 188ms / 4.89s`@13K` / 29.5s`@62K` | 1M / 62K | `unmeasured` |
| **deepseek-v4.1-flash-1214** | EXL3 2.25bpw | 2×B65 | xe-serve `v0.17.0` (PP2) | **27.3** | 1.5k `@63K` | 1.34s / 11.4s`@13K` / 42.4s`@63K` | 131K / 63K | `unmeasured` |

**Notable Trends：**
- **2026-12-26 B-Line v1.5.7 Hy4.1-flash DERISKED Tier A（2×B65，Tier A reasoning 格）**：reasoning **119.9** / code 88.71 / 27K 摘要 83.55 / 91K 摘要 70.28 post-first tok/s；prefill 873`@19K` / 845`@90K` tok/s；TTFT 131ms（48 tok）/ 21.25s`@19K` / 106.37s`@90K`；sanity 9/12（I3、I4、R4），quality strict 8/10 · semantic 8/10（json、capital 空答）；status partial，`spec_parity unmeasured`。对照 v1.5.6 stock（76.99 / 59.02 / 55.79 / 48.86，prefill 488 / 477，quality 10/10）：reasoning +55.7%、code +50.3%、prefill +78.9%，但 quality 掉到 8/10——且本轮是 DERISKED（无审核）50 张量 overlay，v1.5.6 的 DERISKED 只跑过 smoke，所以这不是纯引擎版本对照。
- **2026-12-26 B-Line v1.5.6 Hy4.1-flash 新模型（2×B65，Tier A reasoning 格）**：reasoning **76.99** / code 59.02 / 27K 摘要 55.79 / 91K 摘要 48.86 post-first tok/s；prefill 488`@19K` / 477`@90K` tok/s；TTFT 142ms / 38.02s`@19K` / 188.51s`@90K`；262K ctx int4 KV，DBlaze-V3（`--spec-mode exact --drafter-cut 0.05`），原生 GPU BF16 视觉开启。质量 strict 10/10 · semantic 10/10；sanity 9/12（T=0 贪心思考自疑循环挂掉 I3/R4；关 `--default-thinking off` 后为 11/12，仅剩 T4 纯文本函数调用格式问题）。`spec_parity unmeasured`。
- **2026-12-24 B-Line v1.5.1 双模型 Tier A（2×B65，Tier A reasoning 格）**：`muse-glimmer-1.5-30b`（DBlaze-P7，无 KVQSA，1M int4 KV）**229.6** tok/s（code 141.4；prefill 3175@18K；TTFT 93ms/38.29s@88K；sanity 8/12、quality strict 8/10 · semantic 9/10）；`nemochonk-nano-95b-a7b`（DBlaze-2 V2 零参数默认，512K int4 KV）**142.2** tok/s（code 88.4；prefill 3117@19K；TTFT 96ms/36.36s@91K；sanity 12/12、quality 10/10）。同引擎版本只保留最优一行：v1.5.1 的 10 域 512 tok 口径（muse 162.9 / KVQSA 153.6）未重复入库；`deepseek-v4.1-flash-1214` v0.19.0 由 host-gb 42（20.56）更新为 host-gb 80（**22.09**，code 26.20，prefill 1485@90K）。
- **2026-12-22/23 intel-arc-inference-server v1.12.0 → v1.13.0（Qwen3.8-Flash-Next int3，2×B65 TP2，DFlash2）**：reasoning **231.5 → 249.2**（+7.6%）/ code 139.3 → 143.6（+3.1%）/ 27K 148.2 → 140.2（−5.4%）/ 91K 137.8 → 138.3（+0.4%）tok/s；prefill 持平（3829`@19K` / 4158`@92K`）；TTFT 377ms / 4.95s`@19K` / 22.0s`@92K`；sanity 12/12。v1.13.0 带 `--vision on`（card0 专家驻留 0.830 vs 1.12.0 测速时 vision off 的 0.842）。
- **2026-12-23 intel-arc-inference-server v1.13.0 Qwen4-35B-A3B 双卡（W4A16 AutoRound int4 g64，1M ctx，vision on，DFlash2）**：reasoning **394.66**（1.9.1：401.8，−1.8%）/ code 262.54（262.5，持平）/ 27K 251.61（250.9，+0.3%）/ 91K **235.14**（213.9，+9.9%）tok/s；prefill 8449`@19K` / 9256`@92K`（1.9.1 8858`@92K`）；TTFT 216ms / 2.24s`@19K` / 9.89s`@92K`（短 TTFT 84→216 ms）；sanity 12/12。
- **2026-12-23 xe-serve v0.19.0 四模型复测（Tier A，n=3 中位，冷前缀，post-first）**：`qwen4-35b-a3b-exl3-4.17` 1×B65 **214.01** tok/s（code 179.58；prefill 6631@19K；TTFT 56ms/2.85s@19K/15.90s@92K）；`nemochonk-mistral` 2×B65 **136.88** tok/s（code 108.27；prefill 4754@19K；TTFT 166ms/3.96s@19K/25.59s@91K）；`muse-glimmer-1.5-30b` 1×B65 **113.85** tok/s（code 62.56；prefill 1537@18K；TTFT 288ms/11.94s@18K/93.87s@88K）；`deepseek-v4.1-flash-1214` 2×B65 PP2 host-gb 42 **20.56** tok/s（code 25.37；prefill 918@19K；TTFT 3.41s/20.19s@19K/69.22s@90K）。均取 Tier A reasoning 格，与精选主表中 v0.18.0 短 prompt code 格 / 不同 host-gb 口径不同，仅作量级参考，主表未替换。
- **2026-12-22 B-Line v1.4.2 → v1.5.0-rc1 双卡（2×B65，10 域 ×3 reps ×512 tok，T=1.0 p=0.95，post-first）**：`nemochonk-nano-95b-a7b`（MXFP4 专家 + Q8_0 dense，KV int4，512K ctx）v1.4.2 DBlaze-2 V2 **95.5** → v1.4.3 自适应 Wide-Tree cut=0.30 **151.1** → v1.4.4 零参数默认 **179.4** tok/s（TTFT 87→72→74 ms；Tier A reasoning 格 126.9，prefill 3158@19K，sanity 12/12、quality strict 10/10）；`muse-glimmer-1.5-30b`（W4-g32 + QAT g256，KV int4，1M ctx，DBlaze-P7，xhigh）v1.4.4 **159.5** tok/s（TTFT 92 ms；Tier A reasoning 格 **217.6**，prefill 2680@18K，sanity 8/12、quality strict 7/10 · semantic 8/10）；v1.5.0-rc1 Layer-1 Engram 嫁接 A/B：α=0 **162.3** / α=1 **138.1** tok/s（α=1 减速 8–12%、高难 QA 净 +1 题，生产维持 v1.4.4 不开 engram）。**注意**：10 域 512 tok 口径与表中 Tier A reasoning 格及 12-21 的 HTTP 端到端口径均不同，不可直接横比。
- **2026-12-22 Qwen3.8-Flash-Next × intel-arc-inference-server v1.12.0（官方推荐 int3 专家导出，2×B65 TP2，DFlash2，262K ctx，bf16 KV）**：Tier A reasoning 格 **231.5** tok/s（code 139.3 / 27K 摘要 148.2 / 91K 摘要 137.8）；prefill 3826`@19K` / 4151`@92K`；TTFT 0.394s / 4.96s`@19K` / 22.1s`@92K`；sanity 12/12；`spec_parity unmeasured`。较旧行 2026-12-10 xenithium v0.1.0（154.0，同 262K/92K 测点）高约 50%，但引擎与量化不同，仅作量级参考。
- `nemochonk-mistral` 在 `xe-serve` 系列上 decode 连续回退、prefill 小幅提升：`v0.16.1` 116.4 → `v0.17.0` 105.9 → `v0.18.0` 95.1 tok/s（prefill 3.8k → 4.1k → 4.1k `@13-14K`）；同期 spec 接受率 57.7% → 47.6% → 39.1%，属采样波动范围，未定位到引擎回归。
- `deepseek-v4.1-flash-1214`：`v0.16.0` 33.9（reasoning 短格）→ `v0.16.1-opt` 25.0 → `v0.17.0` 27.3 tok/s（`--moe-host-gb 80`，比 32G 的 21.2 高约 29%）。注意 `v0.17.0` 的 prefill 测点为 63.5K、`v0.16.0` 为 89.8K，两者只能作量级参考。
- **2026-12-21 B-Line v1.4.2-rc1 双卡首测（⚠️ HTTP 端到端口径，含 prefill，不是 post-first tokSOut）**：`muse-glimmer-1.5-30b`（W4-g32 + QAT g256 overlay，DBlaze-P7，int4 KV，131K ctx）greedy 600 tok n=3 中位 **162.7** tok/s（GSM8K 风格 202.4 / 中文 161.9 / 代码 162.7；xhigh；`low` 掉到 89.5，接受率 9%），sampled T=1/p=0.95/k=64：GSM8K 170.4 / 中文 99.6；prefill 2536@168；接受率 22–29%；对比上游 2×B70（greedy 292.4 / sampled 243.7）约 0.70×（20 vs 32 Xe 核）。`nemochonk-nano-95b-a7b`（MXFP4+Q8 包，TP2 int8-v4，16K ctx，MTP-3）greedy **76.2** tok/s（208 tok 单次）/ 85.8（74 tok 短答），prefill 322@25，约 0.7× 2×B70（114–120），单次测量未做 n=3。TTFT / 长上下文 / 质量均未测，`spec_parity unmeasured`。**不可与表中 post-first 数字直接比较**。
- **2026-12-21 单卡补充（Tier A 4 格 / server default）**：`qwen4-35b-uncensored` 1×B65 `xenithium v0.2.0` **349.1** tok/s（与双卡 480.8 同为 Tier A reasoning 格，约 −27%）；`muse-glimmer-1.5-30b` 1×B65 `xe-serve v0.18.0` **107.2** tok/s（code 格 56.1，27K 摘要 45.9，88K 摘要 16.5）。注意：旧表中 xe-serve 行的 decode 是短 prompt coding 格，与本轮 Tier A reasoning 格口径不同，不能直接与 95.2 / 77.9 比大小。
- `muse-glimmer-1.5-30b` 单卡→双卡收益有限：`v0.17.0-rc.1` 单卡 67.1 → 双卡 77.9 tok/s（+16%，prefill 1.6k→2.7k 提升更大），`v0.18.0` 双卡 95.2；说明该模型 decode 受 drafter 接受率（12–20%）制约而非带宽。

<details>
<summary><b>点击展开：完整历史横评表（2026-12-05 ~ 2026-12-26，共 61 行）</b></summary>

| 日期 | 模型名称 | 量化情况 | 卡数 | 使用引擎 | decode 速度 | prefill 速度 | 上下文长度 | 首字时间 TTFT | 并发数量 | 测速方式 |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-26 | hy4.1-flash (DERISKED) ★ | IQ2_XXS gu / IQ2_S+IQ2_XXS dn + Q8_G32 dense + Blackfrost DERISKED 50-tensor overlay（KV int4） | 2×B65 | B-Line v1.5.7（TP2，DBlaze-V3 `--spec-mode exact --drafter-cut 0.05`，原生 GPU BF16 Vision，4 slots，Tier A） | 119.9 tok/s（reasoning 格；code 88.71） | 873 tok/s @ 18552 tok | 262144 max / 89925 实测 | 131 ms（48 tok）/ 21.25 s（18552 tok）/ 106.37 s（89925 tok） | C1（单请求） | bench（Tier A，n=3，status partial，sanity 9/12，quality 8/10·8/10，parity unmeasured） |
| 2026-12-26 | hy4.1-flash ★ | IQ2_XXS gu / IQ2_S+IQ2_XXS dn + Q8_G32 dense（KV int4） | 2×B65 | B-Line v1.5.6（TP2，DBlaze-V3 `--spec-mode exact --drafter-cut 0.05`，原生 GPU BF16 Vision，Tier A） | 76.99 tok/s（reasoning 格；code 59.02） | 488.0 tok/s @ 18553 tok | 262144 max / 89925 实测 | 142 ms / 38.02 s（18553 tok）/ 188.51 s（89925 tok） | C1（单请求） | bench（Tier A，n=3，status partial，sanity 9/12，parity unmeasured） |
| 2026-12-24 | muse-glimmer-1.5-30b ★ | 权重 W4-g32 + QAT g256（KV int4） | 2×B65 | B-Line v1.5.1（TP2，DBlaze-P7，无 KVQSA，Tier A） | 229.6 tok/s | 3175 tok/s @ 18368 tok | 1048576 max / 88317 实测 | 93 ms（179 tok）/ 38.29 s（88317 tok） | C1（单请求） | bench 测速 |
| 2026-12-24 | nemochonk-nano-95b-a7b ★ | 权重 MXFP4 专家 + Q8_0 dense（KV int4） | 2×B65 | B-Line v1.5.1（TP2，DBlaze-2 V2，Tier A） | 142.2 tok/s | 3117 tok/s @ 18840 tok | 524288 max / 91364 实测 | 96 ms（42 tok）/ 36.36 s（91364 tok） | C1（单请求） | bench 测速 |
| 2026-12-23 | nemochonk-nano-95b-a7b ★ | 权重 MXFP4 专家 + Q8_0 dense（KV int4） | 2×B65 | B-Line v1.5.0（TP2，DBlaze-2 V2 零参数默认） | 179.0 tok/s | 未测 | 524288 max / 未测长文 | 62 ms（短 prompt） | C1（单请求） | bench 测速（10 域 512 tok，T=1.0 p=0.95，n=3，post-first） |
| 2026-12-23 | muse-glimmer-1.5-30b ★ | 权重 W4-g32 + QAT g256（KV int4） | 2×B65 | B-Line v1.5.0（TP2，DBlaze-P7） | 158.3 tok/s | 未测 | 1048576 max / 未测长文 | 92 ms（短 prompt） | C1（单请求） | bench 测速（10 域 512 tok，T=1.0 p=0.95，n=3，post-first） |
| 2026-12-23 | qwen38-flash-next ★ | 权重 int3 专家 + int4 g64（KV bf16） | 2×B65 | intel-arc-inference-server v1.13.0（TP2，DFlash2，视觉） | 249.19 tok/s | 3828.76 tok/s @ 18960 tok | 262K max / 91596 实测 | 0.377 s（105 tok）/ 4.95 s（18960 tok）/ 22.03 s（91596 tok） | C1（单请求） | bench 测速 |
| 2026-12-23 | qwen4-35b-a3b ★ | 权重 W4A16（AutoRound int4 g64；KV bf16） | 2×B65 | intel-arc-inference-server v1.13.0（TP2，DFlash2，视觉） | 394.66 tok/s | 8448.7 tok/s @ 18930 tok | 1M max / 91566 实测 | 0.216 s（76 tok）/ 2.24 s（18930 tok）/ 9.89 s（91566 tok） | C1（单请求） | bench 测速 |
| 2026-12-23 | qwen4-35b-a3b-exl3-4.17 ★ | 权重 EXL3 4.17bpw（PLE ngram int8，KV int8） | 1×B65 | xe-serve v0.19.0（TP1，MTP-K2，max-seq 262144） | 214.01 tok/s（reasoning 格；code 179.58） | 6631 tok/s @ 18930 tok | 262144 max / 91566 实测 | 0.056 s（76 tok）/ 2.85 s（18930 tok）/ 15.90 s（91566 tok） | C1（单请求） | bench 测速（Tier A，n=3 中位，冷前缀，post-first） |
| 2026-12-23 | nemochonk-mistral ★ | 权重 MXFP4 专家 + FP8 dense（KV FP8） | 2×B65 | xe-serve v0.19.0（TP2，mtp-k 3，max-seq 262144） | 136.88 tok/s（reasoning 格；code 108.27） | 4754 tok/s @ 18840 tok | 262144 max / 91364 实测 | 0.166 s（61 tok）/ 3.96 s（18840 tok）/ 25.59 s（91364 tok） | C1（单请求） | bench 测速（Tier A，n=3 中位，冷前缀，post-first） |
| 2026-12-23 | muse-glimmer-1.5-30b ★ | 权重 INT4 QAT（W4A8，gs=256；KV 全局 int4 / SWA FP16） | 1×B65 | xe-serve v0.19.0（TP1，device 1，dflash-k 11，max-seq 262144） | 113.85 tok/s（reasoning 格；code 62.56） | 1537 tok/s @ 18355 tok | 262144 max / 88305 实测 | 0.288 s（186 tok）/ 11.94 s（18355 tok）/ 93.87 s（88305 tok） | C1（单请求） | bench 测速（Tier A，n=3 中位，冷前缀，post-first） |
| 2026-12-23 | deepseek-v4.1-flash-1214 | EXL3 2.25bpw（Engram FP8） | 2×B65 | xe-serve v0.19.0（PP2 auto，host-gb 80，DSpark 5，max-seq 131072，yoco auto） | 22.09 tok/s（reasoning 格；code 26.20） | 1485 tok/s @ 89842 tok（27K 1203） | 131072 max / 89842 实测 | 2.10 s（77 tok）/ 15.40 s（18537 tok）/ 60.49 s（89842 tok） | C1（单请求） | bench 测速（Tier A，n=3 中位，冷前缀，post-first） |
| 2026-12-22 | muse-glimmer-1.5-30b ★ | 权重 W4-g32 + QAT g256（KV int4） | 2×B65 | B-Line v1.5.0-rc1（TP2，DBlaze-P7，Engram α=1） | 138.1 tok/s | 未测 | 1048576 max / 未测长文 | 96 ms（短 prompt） | C1（单请求） | bench 测速（10 域 512 tok，T=1.0 p=0.95，n=3，post-first） |
| 2026-12-22 | muse-glimmer-1.5-30b ★ | 权重 W4-g32 + QAT g256（KV int4） | 2×B65 | B-Line v1.5.0-rc1（TP2，DBlaze-P7，Engram α=0 关闭） | 162.3 tok/s | 未测 | 1048576 max / 未测长文 | 92 ms（短 prompt） | C1（单请求） | bench 测速（10 域 512 tok，T=1.0 p=0.95，n=3，post-first） |
| 2026-12-22 | muse-glimmer-1.5-30b ★ | 权重 W4-g32 + QAT g256（KV int4） | 2×B65 | B-Line v1.4.4（TP2，DBlaze-P7，Tier A） | 217.6 tok/s | 2680 tok/s @ 18367 tok | 1048576 max / 88316 实测 | 94 ms（179 tok）/ 42.20 s（88316 tok） | C1（单请求） | bench 测速 |
| 2026-12-22 | nemochonk-nano-95b-a7b ★ | 权重 MXFP4 专家 + Q8_0 dense（KV int4） | 2×B65 | B-Line v1.4.4（TP2，DBlaze-2 V2，Tier A） | 126.9 tok/s | 3158 tok/s @ 18840 tok | 524288 max / 91364 实测 | 98 ms（42 tok）/ 35.70 s（91364 tok） | C1（单请求） | bench 测速 |
| 2026-12-22 | nemochonk-nano-95b-a7b ★ | 权重 MXFP4 专家 + Q8_0 dense（KV int4） | 2×B65 | B-Line v1.4.4（TP2，DBlaze-2 V2 零参数默认） | 179.4 tok/s | 未测 | 524288 max / 未测长文 | 74 ms（短 prompt） | C1（单请求） | bench 测速（10 域 512 tok，T=1.0 p=0.95，n=3，post-first） |
| 2026-12-22 | muse-glimmer-1.5-30b ★ | 权重 W4-g32 + QAT g256（KV int4） | 2×B65 | B-Line v1.4.4（TP2，DBlaze-P7） | 159.5 tok/s | 未测 | 1048576 max / 未测长文 | 92 ms（短 prompt） | C1（单请求） | bench 测速（10 域 512 tok，T=1.0 p=0.95，n=3，post-first） |
| 2026-12-22 | nemochonk-nano-95b-a7b ★ | 权重 MXFP4 专家 + Q8_0 dense（KV int4） | 2×B65 | B-Line v1.4.3（TP2，DBlaze-2 V2 tw7 cut=0.30） | 151.1 tok/s | 未测 | 524288 max / 未测长文 | 72 ms（短 prompt） | C1（单请求） | bench 测速（10 域 512 tok，T=1.0 p=0.95，n=3，post-first） |
| 2026-12-22 | nemochonk-nano-95b-a7b ★ | 权重 MXFP4 专家 + Q8_0 dense（KV int4） | 2×B65 | B-Line v1.4.2（TP2，DBlaze-2 V2） | 95.5 tok/s | 未测 | 524288 max / 未测长文 | 87 ms（短 prompt） | C1（单请求） | bench 测速（10 域 512 tok，T=1.0 p=0.95，n=3，post-first） |
| 2026-12-22 | qwen38-flash-next ★ | 权重 int3 专家 + int4 g64（KV bf16） | 2×B65 | intel-arc-inference-server v1.12.0（TP2，DFlash2） | 231.54 tok/s | 3826.41 tok/s @ 18961 tok | 262K max / 91596 实测 | 0.394 s（105 tok）/ 4.96 s（18961 tok）/ 22.06 s（91596 tok） | C1（单请求） | bench 测速 |
| 2026-12-21 | muse-glimmer-1.5-30b ★ | 权重 W4-g32 + QAT g256（KV int4） | 2×B65 | B-Line v1.4.2-rc1（TP2，DBlaze-P7） | 162.7 tok/s | 2536 tok/s @ 168 tok | 131072 max / 未测长文 | 未测 | C1（单请求） | HTTP 端到端（含 prefill，xhigh，n=3 中位） |
| 2026-12-21 | nemochonk-nano-95b-a7b ★ | 权重 MXFP4 专家 + Q8_0 dense（KV int8-v4） | 2×B65 | B-Line v1.4.2-rc1（TP2，MTP-3） | 76.2 tok/s | 322 tok/s @ 25 tok | 16384 max / 未测长文 | 未测 | C1（单请求） | HTTP 端到端（greedy，单次） |
| 2026-12-21 | muse-glimmer-1.5-30b ★ | 权重 INT4 QAT（W4A8，gs=256；KV 全局 int4 / SWA FP16） | 1×B65 | xe-serve v0.18.0（TP1，device 1） | 107.15 tok/s | 1530 tok/s @ 18357 tok | 1M max / 88306 实测 | 0.339 s（186 tok）/ 12.00 s（18357 tok）/ 94.20 s（88306 tok） | C1（单请求） | bench 测速（Tier A 4 格） |
| 2026-12-21 | qwen4-35b-uncensored ★ | 权重 W4A16（KV int8-v4） | 1×B65 | xenithium-server v0.2.0（TP1，GPU0） | 349.1 tok/s | 5297 tok/s @ 18929 tok | 1M max / 91565 实测 | 0.037 s（77 tok）/ 3.57 s（18929 tok）/ 19.08 s（91565 tok） | C1（单请求） | bench 测速（Tier A 4 格） |
| 2026-12-20 | muse-glimmer-1.5-30b ★ | 权重 INT4 QAT（W4A8，gs=256；KV 全局 int4 / SWA FP16） | 2×B65 | xe-serve v0.18.0（TP2） | 95.23 tok/s | 2719 tok/s @ 13298 tok | 1M max / 62448 实测 | 0.188 s（172 tok）/ 4.89 s（13298 tok）/ 29.49 s（62448 tok） | C1（单请求） | bench 测速 |
| 2026-12-20 | nemochonk-mistral ★ | 权重 MXFP4 专家 + FP8 dense（KV FP8） | 2×B65 | xe-serve v0.18.0（TP2） | 95.1 tok/s | 4079 tok/s @ 13617 tok | 262K max / 64505 实测 | 0.140 s（38 tok）/ 3.34 s（13617 tok）/ 19.61 s（64505 tok） | C1（单请求） | bench 测速 |
| 2026-12-20 | muse-glimmer-1.5-30b ★ | 权重 INT4 QAT（W4A8，gs=256；KV 全局 int4 / SWA FP16） | 2×B65 | xe-serve v0.17.0（TP2） | 92.95 tok/s | 2746 tok/s @ 13300 tok | 1M max / 62449 实测 | 0.176 s（172 tok）/ 4.84 s（13300 tok）/ 29.48 s（62449 tok） | C1（单请求） | bench 测速 |
| 2026-12-20 | nemochonk-mistral ★ | 权重 MXFP4 专家 + FP8 dense（KV FP8） | 2×B65 | xe-serve v0.17.0（TP2） | 105.9 tok/s | 4109 tok/s @ 13618 tok | 262K max / 64505 实测 | 0.152 s（41 tok）/ 3.31 s（13618 tok）/ 19.36 s（64505 tok） | C1（单请求） | bench 测速 |
| 2026-12-20 | deepseek-v4.1-flash-1214 | EXL3 2.25bpw（Engram FP8） | 2×B65 | xe-serve v0.17.0（PP2，host-gb 80） | 27.33 tok/s | 1498 tok/s @ 63480 tok | 131072 max / 63480 实测 | 1.34 s（61 tok）/ 11.42 s（13402 tok）/ 42.38 s（63480 tok） | C1（单请求） | bench 测速 |
| 2026-12-19 | muse-glimmer-1.5-30b ★ | 权重 INT4 QAT（W4A8，gs=256；KV 全局 int4 / SWA FP16） | 2×B65 | xe-serve v0.17.0-rc.1（TP2） | 77.85 tok/s | 2699 tok/s @ 13298 tok | 1M max / 62449 实测 | 0.189 s（172 tok）/ 4.93 s（13298 tok）/ 30.54 s（62449 tok） | C1（单请求） | bench 测速 |
| 2026-12-19 | muse-glimmer-1.5-30b ★ | 权重 INT4 QAT（W4A8，gs=256；KV 全局 int4 / SWA FP16） | 1×B65 | xe-serve v0.17.0-rc.1 | 67.09 tok/s | 1564 tok/s @ 13299 tok | 262K max / 62449 实测 | 0.333 s（173 tok）/ 8.50 s（13299 tok）/ 58.41 s（62449 tok） | C1（单请求） | bench 测速 |
| 2026-12-19 | nemochonk-mistral ★ | 权重 MXFP4 专家 + FP8 dense（KV FP8） | 2×B65 | xe-serve v0.16.1 | 116.44 tok/s | 3828 tok/s @ 13616 tok | 262K max / 64505 实测 | 0.153 s（43 tok）/ 3.56 s（13616 tok）/ 20.92 s（64505 tok） | C1（单请求） | bench 测速 |
| 2026-12-19 | nemochonk-mistral（agent 任务（真实前端编码任务）） | 权重 MXFP4 专家 + FP8 dense（KV FP8） | 2×B65 | xe-serve v0.16.1 | 88.7–102.5 tok/s（任务内中位） | 未测（前缀缓存命中 97.7–98.3%） | 262K max / 167638 实测 | 0.42–0.53 s（中位）/ 18.3 s（最大） | C1（串行） | 模拟 agent 环境测速 |
| 2026-12-18 | deepseek-v4.1-flash-1214 | EXL3 2.25bpw（Engram FP8） | 2×B65 | xe-serve v0.16.1-opt | 24.97 tok/s | 1337 tok/s @ 89842 tok | 131072 max / 89842 实测 | 1.89 s（76 tok）/ 67.20 s（89842 tok） | C1（单请求） | bench 测速 |
| 2026-12-17 | deepseek-v4.1-flash-1214 ★ | EXL3 2.25bpw（Engram FP8） | 2×B65 | xe-serve v0.16.0 | 33.94 tok/s | 1373 tok/s @ 89840 tok | 131072 max / 89840 实测 | 1.16 s（75 tok）/ 65.42 s（89840 tok） | C1（单请求） | bench 测速 |
| 2026-12-17 | qwen4-35b-a3b ★ | 权重 W4A16（专家 int4 + dense int8） | 1×B65 | xenithium-server v0.2.0 | 369.3 tok/s | 4661 tok/s @ 91567 tok | 1M max / 91567 实测 | 38 ms（74 tok）/ 19.64 s（91567 tok） | C1（单请求） | bench 测速 |
| 2026-12-17 | qwen4-35b-a3b ★ | 权重 W4A16 | 1×B65 | intel-arc-inference-server v1.9.1 | 307.1 tok/s | 4926 tok/s @ 91566 tok | 262K max / 91566 实测 | 78 ms（76 tok）/ 18.59 s（91566 tok） | C1（单请求） | bench 测速 |
| 2026-12-17 | qwen4-35b-a3b ★ | 权重 W4A16 | 2×B65 | intel-arc-inference-server v1.9.1 | 401.8 tok/s | 8858 tok/s @ 91566 tok | 1M max / 97557 实测 | 84 ms（76 tok）/ 10.34 s（91566 tok） | C1（单请求） | bench 测速 |
| 2026-12-16 | qwen4-35b-a3b | 权重 W4A16（专家 int4 + dense int8） | 2×B65 | xenithium-server v0.2.0 | 392 tok/s（客户端；服务端 330） | 未注明 | 1M max / 未注明实测 | 32.3 ms | C1（单请求） | bench 测速 |
| 2026-12-16 | qwen4-35b-a3b-exl3-4.17 | EXL3 4.17bpw | 2×B65 | xe-serve v0.15.0-opt | 264.5 tok/s | 未注明 | 未注明 | 39.0 ms | C1（单请求） | bench 测速 |
| 2026-12-10 | qwen4-35b-uncensored ★ | 权重 W4A16 | 2×B65 | xenithium-server v0.1.0 | 480.8 tok/s | 6823 tok/s @ 18930 tok | 1M max / 91566 实测 | 31 ms（51 tok）/ 14.21 s（91566 tok） | C1（单请求） | bench 测速 |
| 2026-12-10 | qwen4-35b-a3b ★ | 权重 W4A16 | 2×B65 | xenithium-server v0.1.0 | 436.1 tok/s | 6819 tok/s @ 18928 tok | 1M max / 91566 实测 | 32 ms（51 tok）/ 14.21 s（91566 tok） | C1（单请求） | bench 测速 |
| 2026-12-10 | qwen38-flash-next ★ | 权重 W4A16 | 2×B65 | xenithium-server v0.1.0 | 154.0 tok/s | 2933 tok/s @ 18959 tok | 262K max / 91594 实测 | 133 ms / 32.01 s（91594 tok） | C1（单请求） | bench 测速 |
| 2026-12-09 | qwen4-35b-a3b（Xenithium 线上 B-Line） | 4-bit 专家 + int8 稠密 | 2×B65 | xenithium B-Line 调优版 | 404 tok/s | 未注明 | 1M max | 34.4 ms | C1（单请求） | bench 测速 |
| 2026-12-09 | qwen4-35b-a3b（Xenithium 官方 v0.1.0） | 4-bit 专家 + int8 稠密 | 2×B65 | xenithium-server v0.1.0 | 269 tok/s | 未注明 | 262K max | 39.4 ms | C1（单请求） | bench 测速 |
| 2026-12-09 | qwen4-35b-a3b（Xenithium 线上 B-Line） | 4-bit 专家 + int8 稠密 | 1×B65 | xenithium B-Line 调优版 | 289 tok/s | 未注明 | 1M max | 42.2 ms | C1（单请求） | bench 测速 |
| 2026-12-09 | qwen4-35b-a3b（Xenithium 官方 v0.1.0） | 4-bit 专家 + int8 稠密 | 1×B65 | xenithium-server v0.1.0 | 130 tok/s | 未注明 | 262K max | 40.9 ms | C1（单请求） | bench 测速 |
| 2026-12-09 | qwen38-flash-next（Xenithium 线上 B-Line） | 4-bit 专家 + int8 稠密 | 2×B65 | xenithium B-Line 调优版 | 150 tok/s | 未注明 | 未注明 | 114 ms | C1（单请求） | bench 测速 |
| 2026-12-09 | qwen38-flash-next（Xenithium 官方 v0.1.0） | 4-bit 专家 + int8 稠密 | 2×B65 | xenithium-server v0.1.0 | 74.3 tok/s | 未注明 | 未注明 | 148 ms | C1（单请求） | bench 测速 |
| 2026-12-07 | qwen4-35b-a3b ※旧轮 | 权重 W4A16 | 2×B65 | xenithium-server 版本未捕获 | 461.0 tok/s | 8040 tok/s @ 41441 tok | 1M max / 198143 实测 | 30 ms（51 tok）/ 26.5 s（198143 tok） | C1（单请求） | bench 测速 |
| 2026-12-07 | qwen38-flash-next ※旧轮A | 权重 W4A16 | 2×B65 | xenithium-server 版本未捕获 | 167.4 tok/s | 3020 tok/s @ 18960 tok | 262K max / 91596 实测 | 99 ms / 31.47 s（91596 tok） | C1（单请求） | bench 测速 |
| 2026-12-07 | qwen38-flash-next ※旧轮B | 权重 W4A16 | 2×B65 | xenithium-server 版本未捕获 | 187.1 tok/s | 2988 tok/s @ 41470 tok | 262K max / 198166 实测 | 102 ms / 70.8 s（198166 tok） | C1（单请求） | bench 测速 |
| 2026-12-05 | qwen4-35b-a3b（Xenithium 移植版） | 4-bit 专家 + int8 稠密 | 2×B65 | xenithium 移植版 | 363 tok/s（混合中位） | ~8100 tok/s @ 32K | 1M max | 32–47 ms | C1；16 流总吞吐 931 tok/s | bench 测速 |
| 2026-12-05 | qwen4-35b-a3b（Xenithium 移植版，drafter 关） | 4-bit 专家 + int8 稠密 | 2×B65 | xenithium 移植版 | 172 tok/s | 未注明 | 1M max | 未注明 | C1（单请求） | bench 测速 |
| 2026-12-05 | qwen4-35b-a3b（Xenithium 移植版） | 4-bit 专家 + int8 稠密 | 1×B65 | xenithium 移植版 | 263 tok/s | 未注明 | 1M max | 38–55 ms | C1（单请求） | bench 测速 |
| 2026-12-05 | qwen4-35b-a3b（Xenithium 移植版，drafter 关） | 4-bit 专家 + int8 稠密 | 1×B65 | xenithium 移植版 | 130 tok/s | 未注明 | 1M max | 未注明 | C1（单请求） | bench 测速 |
| 2026-12-05 | qwen4-35b-a3b | Q4_K_M + 专家 LRU | 1×B65 | inferzero | 50+ tok/s | 未测 | 256K max | 未注明 | C1（单请求） | 手测（非 bench） |
| 2026-12-05 | qwen4-35b-a3b（llama.cpp Vulkan） | Q4_K_M | 1×B65 | llama.cpp Vulkan | 44.2 tok/s | 570 tok/s @ 32K | 256K max | 未注明 | C1（单请求） | bench 测速 |
| 2026-12-05 | qwen4-35b-a3b（llama.cpp Vulkan） | Q4_K_M | 2×B65 | llama.cpp Vulkan | 38.4 tok/s | 未注明 | 256K max | 未注明 | C1（单请求） | bench 测速 |
| 2026-12-05 | qwen4-35b-a3b（llama.cpp SYCL） | Q4_K_M | 2×B65 | llama.cpp SYCL | 7.3–7.6 tok/s | 708.9 tok/s @ 32K | 256K max | 未注明 | C1（单请求） | bench 测速 |

图例：★ = 该轮实测 · ※ = 历史轮次原样填入。已排除 3 行外部引擎/他机参考数据（非本机 2×B65 测量）。
各轮口径差异与配置 A/B 见 [`docs/ROUND-NOTES.md`](docs/ROUND-NOTES.md)，台账见 [`LEDGER.md`](LEDGER.md)。

</details>

> 台账（WIN/DNR/OPEN）见 [`LEDGER.md`](LEDGER.md) · 分轮备注见 [`docs/ROUND-NOTES.md`](docs/ROUND-NOTES.md)


## 已知限制

1. 横评表除注明外全部为 **Tier A** 且多数 `spec_parity unmeasured`；按标准 §9 只能自用参考，不能当对外结论。
2. 跨轮次口径不完全一致：2026-12-10 起为 tierA 4 格同口径；12-16、12-07、12-05 为各自套件（表中已标注），跨轮次只能比量级。
3. 并发维度基本空白：几乎全部为 C1，仅 12-05 一行记录过 16 流总吞吐 931 tok/s。
4. 质量评测、视觉输入、Tier B/C 完整矩阵（n=5、18 格）尚未跑过。
5. `fixtures/corpus` 为冻结的模板生成技术文本（4 个文件，各约 276 KB，去重后约一半行唯一），用于长 prompt 填充；它不是外部真实语料，与标准 §3.3「多样化自然文本」有差距，**升级 Tier B 的待办**：替换为真实外部开源文本切片（Wikipedia / 开源代码仓库），避免 speculative decoding（DFlash2 / DSpark）接受率虚高。
6. 2026-12-17 之后的多轮结果已按台账格式补入 `LEDGER.md`（WIN-006 起，按日期升序）；截至 2026-12-26 有 11 个 run 目录的 raw 数据随仓库发布，其余标注 `archived (not in repo)`。

## License

[Apache License 2.0](LICENSE)。引用本项目数据或结论时请注明仓库地址与对应 run_id / WIN 编号。

## 复现

```bash
# 1) 起一个 OpenAI 兼容服务（任意引擎），设置地址
export BENCH_URL=http://127.0.0.1:8000/v1
export BENCH_API_KEY=...            # 可留空

# 2) Tier A 测速（4 格，预热 1 + n=3 取中位）
python3 harness/run_bench.py --model <served-name> --suite speed --tier A --n 3 \
    --out runs/<run_id>

# 3) sanity 12 / quality 10 / parity 20
python3 harness/run_bench.py --model <served-name> --suite sanity  --out runs/<run_id>
python3 harness/run_bench.py --model <served-name> --suite quality --out runs/<run_id>
python3 harness/run_bench.py --model <served-name> --suite parity  --parity-items 20 \
    --parity-label drafter-on --out runs/<run_id>

# 4) 从 results.json 渲染 11 列表格
python3 harness/compile_report.py --run runs/<run_id> --out runs/<run_id>/tables.md

# 5) 校验冻结题库未被改动
cd fixtures && sha256sum -c SHA256SUMS
```

harness 只依赖 Python 3 标准库；不内置任何端点、密钥或本机路径。`--tier B` 跑 18 格完整矩阵，耗时较长。

## 微缩场景题库

`prompts/diorama-100.json` 收录 102 条微缩场景提示词（00 号 + 0A 号 + 01–100），用于给任意模型做同题横向出图/建模测试。在线看板顶部切到「微缩场景题库」页即可按难度筛选、搜索、点标题复制；页面配色与基准看板共用同一套 7 色方案（切换器仅显示色块）。

- 分级规则（按内容长度与段落数）：**简单** ≤350 字且 ≤5 段；**困难** ≥1200 字或 ≥20 段；其余为**普通**。分布：简单 40 / 普通 37 / 困难 25。
- 原始来源中的模型品牌字段与品牌字样已全部剔除，仅保留出处与作者信息；`00` 号「鹈鹕骑单车」与 `0A` 号「斯巴达鹈鹕千里走单骑」为本题库原创题。
- 题库页面数据由 `docs/prompts.js`（`PROMPT_DATA`）内嵌提供，与 `prompts/diorama-100.json` 内容一致，便于 GitHub Pages 静态部署。
