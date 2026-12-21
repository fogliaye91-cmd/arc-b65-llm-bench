# arc-b65-llm-bench

双路 Intel Arc Pro B65 工作站上的本地 LLM 推理基准测试记录：测试规范、台账、冻结题库与可复现 harness。

- **测试规范（出数门槛）**：[`docs/TESTING-STANDARD.md`](docs/TESTING-STANDARD.md)
- **避坑指南**：[`docs/LESSONS-LEARNED.md`](docs/LESSONS-LEARNED.md)
- **台账（DNR / WIN / OPEN）**：[`LEDGER.md`](LEDGER.md)
- **硬件身份模板**：[`profiles/dual-arc-pro-b65.json`](profiles/dual-arc-pro-b65.json)
- **冻结题库**：[`fixtures/`](fixtures/)（sanity-12、parity-20、语料，附 `SHA256SUMS`）
- **harness**：[`harness/run_bench.py`](harness/run_bench.py)、[`harness/compile_report.py`](harness/compile_report.py)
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

## 横向对比表（截至 2026-12-20）

| 日期 | 模型名称 | 量化情况 | 卡数 | 使用引擎 | decode 速度 | prefill 速度 | 上下文长度 | 首字时间 TTFT | 并发数量 | 测速方式 |
|---|---|---|---|---|---|---|---|---|---|---|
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

图例：★ = 该轮实测 · ※ = 历史轮次原样填入。
已排除：3 行外部引擎/他机参考数据（非本机 2×B65 测量）。

### 台账摘录（WIN-001~005 精选，Tier A；WIN-001~019 全量见 `LEDGER.md`）

| ID | 引擎 / 版本 | 模型 & 量化 | 拓扑 | Code | Reason | 长上下文 Decode | Prefill | Sanity / Quality | Parity |
|---|---|---|---|---|---:|---:|---|---|---|---:|
| **WIN-001** | xenithium | Qwen4-35B-A3B `W4A16` + DFlash2 | 2×B65 TP2 | 281 | 466 | 256 `@41K` / 225 `@198K` | 7.5–8.0k | — | lossless (20/20) |
| **WIN-002** | xenithium | FlashNext 125B MoE `W4A16` + DFlash2 | 2×B65 TP2 | 136 | 187 | 106 `@41K` / 89 `@198K` | 2.8–3.0k | — | lossless (20/20) |
| **WIN-003** | xe-serve `0.15-rc4` | Qwen4-35B-A3B `EXL3 4.17` + DFlash2 (k=7) | 2×B65 TP2 | 211.5 | 299.5 | 182.8 `@92K` | 9.6k `@19K` | 12/12 · 9/10 (语义 10/10) | unmeasured |
| **WIN-004** | xe-serve `0.15-rc4` | Qwen4-35B-A3B `EXL3 4.17` + DFlash2 (k=7) | 1×B65 TP1 | 159.5 | 271.7 | 153.2 `@92K` | 6.0k `@19K` / 5.1k `@92K` | 12/12 · 9/10 (语义 10/10) | unmeasured |
| **WIN-005** | xe-serve `0.15.0` | DeepSeek-V4.1-Flash `EXL3 2.25bpw` + DSpark(5) | 2×B65 PP2* | 23.8 | 27.5 | 22.4 `@19K` / 20.1 `@90K` | 0.54k `@19K` / 0.80k `@90K` | 11/12 · 9/10 (语义 9/10) | unmeasured |

*\*WIN-005 含 FP8 Engram、`--moe-host-gb 88`，max_seq 131K；Sanity 失败项为 R4 `JSONDecodeError`。*

### 分轮备注（脱敏）

- **2026-12-20 xe-serve v0.18.0（2×B65，n=3）**：Muse Glimmer 95.23 tok/s（v0.17.0 为 92.95，+2.5%；接受率 19.02% vs 15.09%，target_layer_ids 修复生效）；NemoChonk code 格 95.1（v0.17.0 为 105.9，接受率 39.09% vs 47.56%，属采样波动范围），普通短 prompt 格 90.38（v0.17.0 为 83.91，+7.7%）；prefill 4079@13617 / 3289@64505。
- **2026-12-20 xe-serve v0.17.0（2×B65，n=3）**：Muse 92.95 tok/s（rc.1 同配置 77.85，+19.4%；接受率 15.09%）；NemoChonk code 格 105.9（接受率 47.56%）、普通短 prompt 格 83.91；DeepSeek-V4.1-Flash 27.33 tok/s（greedy，DSpark=5，接受率 61.97%），prefill 1173@13402 / 1498@63480。
- **2026-12-19 agent 任务测速（NemoChonk，xe-serve v0.16.1，2×B65）**：模拟 agent 环境，两个真实前端编码任务。任务 1：38 轮 / 68 次工具调用（失败 7）/ 平均 prompt 141,443 tok / 输出中位 1,011 tok/步 / decode 中位 88.7 tok/s；任务 2：58 轮 / 68 次工具调用（失败 10）/ 平均 prompt 119,968 tok / decode 中位 102.5 tok/s；两任务前缀缓存命中 97.7% / 98.3%。
- **2026-12-19 DFlash-2 配置 A/B（Muse，2×B65 TP2，kv int4，1M ctx，n=3）**：house 口径 adaptive K=15 77.85 tok/s / 接受率 12.8% · 固定 K=15 94.80 / 15.6% · `--dflash-k 11` 78.14 / 15.1%；上游口径（coding 512 tok，T=1.0/P=.95/top_k=64）adaptive K=15 87.15 / 14.0% · 固定 K=15 84.69 / 13.3%——关自适应无普适收益，保持 adaptive K=15。
- **2026-12-19 接受率复核**：`spec_accept_rate = accepted / drafted`（K=15 每步最多 15 个草稿 token），12–17% ≈ 每步接受 2.1 个草稿 token，非「投机失败率高」；同一配置下随机 seed 可让接受率在 18–35% 间波动，不能以接受率否定 decode 实测。
- **2026-12-17 同口径逐格（双卡）**：intel-arc-inference-server v1.9.1 vs xenithium v0.1.0：code 262.5 vs 254.6（+3.1%）· reasoning 401.8 vs 436.1（-7.9%）· 27k 摘要 250.9 vs 274.1（-8.5%）· 91k 摘要 213.9 vs 247.7（-13.6%）；冷输入 8719 vs 6819 / 8858 vs 6444。
- **2026-12-16 xenithium v0.2.0 基线**：客户端 392 tok/s（服务端 330），TTFT 32.3 ms，1M ctx，int8-v4 KV，步长 10.6 ms，接受 3.34 tok/step，278W / 1.16 tok/J；此轮口径为 concurrency=1 / natural length / 32 reqs / thinking off，与 12-10 起的 tierA 口径不同，只能看量级。

## 已知限制

1. 横评表除注明外全部为 **Tier A** 且多数 `spec_parity unmeasured`；按标准 §9 只能自用参考，不能当对外结论。
2. 跨轮次口径不完全一致：2026-12-10 起为 tierA 4 格同口径；12-16、12-07、12-05 为各自套件（表中已标注），跨轮次只能比量级。
3. 并发维度基本空白：几乎全部为 C1，仅 12-05 一行记录过 16 流总吞吐 931 tok/s。
4. 质量评测、视觉输入、Tier B/C 完整矩阵（n=5、18 格）尚未跑过。
5. `fixtures/corpus` 为冻结的模板生成技术文本（4 个文件，各约 276 KB，去重后约一半行唯一），用于长 prompt 填充；它不是外部真实语料，这一点与标准 §3.3「多样化自然文本」有差距，已在台账中如实记录。
6. 2026-12-17 之后的多轮结果已按台账格式补入 `LEDGER.md` 的 WIN-006~019（按日期升序）；其中仅 3 个 run 的 raw 数据随仓库发布，其余标注 `archived (not in repo)`。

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
