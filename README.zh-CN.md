# arc-b65-llm-bench

**语言 / Language:** [English](README.md) | **简体中文**

双路 Intel Arc Pro B65 工作站上的本地 LLM 推理基准测试记录：测试规范、台账、冻结题库与可复现 harness。

📊 **在线交互式看板**（1×B65 / 2×B65 筛选、7 色配色、版本趋势图）：[https://fogliaye91-cmd.github.io/arc-b65-llm-bench/](https://fogliaye91-cmd.github.io/arc-b65-llm-bench/)

## 硬件

| 项 | 值 |
|---|---|
| GPU | 2× Intel Arc Pro B65，32.5 GB 显存/卡（可用约 30.3 GiB） |
| 显存带宽 | 608 GB/s（Intel ARK；注意 B60 是 456 GB/s） |
| 主机 | AMD EPYC 7302 16-Core / 123.5 GiB RAM |
| 默认拓扑 | TP2（双卡张量并行） |

## 各模型当前最佳成绩（截至 2027-01-02）

每个模型一行：取 [`data/summary.json`](data/summary.json)（单一真相来源）中双卡（`gpu_count == 2`）条目里 `decode_tps` 最高的一条。所有数字均为 Tier A 自用参考、C1 单请求、客户端单调钟、post-first tokSOut。

| 模型 | 量化 | 引擎 / 版本 | Decode (tok/s) | Prefill (tok/s) | 日期 |
|---|---|---|---:|---:|---|
| **qwen4-35b-a3b** | W4A16 (AutoRound int4 g128, KV int8-v4) | Arco `51f56e7` (TP2, DBlaze-V4, 16 slots, W4A8+XMX QSA, oneDNN) | **489.20** | 10764.24 `@18.9K` | 2027-01-02 |
| **qwen4-35b-uncensored** | W4A16 | xenithium-server `v0.1.0` | **480.8** | 6823 `@18.9K` | 2026-12-10 |
| **qwen4-35b-a3b-exl3-4.17** | EXL3 4.17bpw | xe-serve `v0.15.0-opt` | 264.5 | — | 2026-12-16 |
| **qwen38-flash-next** | int3 专家 + int4 g64（KV bf16） | intel-arc-inference-server `v1.13.0`（TP2，DFlash2，视觉） | 249.19 | 3828.76 `@19.0K` | 2026-12-23 |
| **muse-glimmer-1.5-30b** | W4-g32 + QAT g256（KV int4） | B-Line `v1.5.1`（TP2，DBlaze-P7） | 229.6 | 3175 `@18.4K` | 2026-12-24 |
| **nemochonk-nano-95b-a7b** | MXFP4 专家 + Q8_0 dense（KV int4） | B-Line `v1.4.4`（TP2，DBlaze-2 V2 零参数默认） | 179.4 | — | 2026-12-22 |
| **nemochonk-mistral** | MXFP4 专家 + FP8 dense（KV FP8） | xe-serve `v0.19.0`（TP2，mtp-k 3） | 136.88 | 4754 `@18.8K` | 2026-12-23 |
| **hy4.1-flash (DERISKED)** | IQ2_XXS gu / IQ2_S+IQ2_XXS dn + DERISKED 50-tensor overlay（KV int4） | B-Line `v1.5.10`（TP2，DBlaze-V3 cut=0.05，GPU 视觉，4 slots） | 130.28 | 1405.52 `@18.6K` | 2026-12-27 |
| **nemochonk-mistral (agent)** | MXFP4 专家 + FP8 dense（KV FP8） | xe-serve `v0.16.1` | 95.6 | — | 2026-12-19 |
| **hy4.1-flash** | IQ2_XXS gu / IQ2_S+IQ2_XXS dn（KV int4） | B-Line `v1.5.10`（TP2，DBlaze-V3 cut=0.05，GPU 视觉，4 slots） | 134.73 | 1405.73 `@18.6K` | 2026-12-27 |
| **deepseek-v4.1-flash-1214** | EXL3 2.25bpw（Engram FP8） | xe-serve `v0.16.0` | 33.94 | 1373 `@89.8K` | 2026-12-17 |

说明：`Prefill` 为 tok/s `@` prompt token 数；`—` 表示未测。`nemochonk-mistral (agent)` 为模拟串行 agent 负载，不是标准 Tier A 测格。最新 Arco `51f56e7` 5 模型 Tier A 汇总（2027-01-02，`parity unmeasured`）：`qwen4-35b-a3b` 创全局 decode 新高 **489.20** tok/s（code 275.36，19K prefill 10764.24，92K prefill 10598.28，sanity `12/12`）；`qwen38-flash-next` 223.46 tok/s（code 122.08，19K prefill **4571.82**，92K prefill **4523.87**，sanity `12/12`）；`muse-glimmer-1.5-30b` 183.12 tok/s（code 138.28，18K prefill **3620.36**，88K prefill 2720.5，sanity `9/12`）；`nemochonk-nano-95b-a7b` 默认采样 109.48 tok/s（100% BF16 KV 19K prefill **5307.19**，91K prefill 4602.5，greedy `t=0` no-think `qs-256` 参考 171.34，sanity `12/12`）；`deepseek-v4.1-flash-1214`（内置 `xe-serve` `v0.20.1`）32.27 tok/s（code 32.74，90K decode 29.54，19K prefill 882.53，90K prefill 934.62，sanity `11/12`）。单卡 1×B65 最佳参考：qwen4-35b-a3b 369.3（xenithium-server `v0.2.0`）、qwen4-35b-uncensored 349.1（xenithium `v0.2.0`）、qwen4-35b-a3b-exl3-4.17 214.01（xe-serve `v0.19.0`）、muse-glimmer-1.5-30b 113.85（xe-serve `v0.19.0`）。

完整 71 条历史对比与交互筛选请看 [Live Dashboard](https://fogliaye91-cmd.github.io/arc-b65-llm-bench/) 或 [`data/summary.json`](data/summary.json)。

## 目录结构

```
arc-b65-llm-bench/
├── data/
│   ├── summary.json       # 单一真相来源（71 条，updated_at 2027-01-02）
│   └── README.md          # summary.json 更新流程
├── docs/
│   ├── index.html         # GitHub Pages 看板入口
│   ├── assets/            # 自动生成的 data.js / prompts.js（不要手改）
│   └── notes/             # LEDGER、TESTING-STANDARD、LESSONS-LEARNED、ROUND-NOTES
├── fixtures/              # 冻结 sanity-12 / parity-20 / 语料，受 SHA256SUMS 保护
├── harness/               # run_bench.py、compile_report.py、build_site.py
├── profiles/              # 硬件身份模板
├── prompts/               # diorama-100.json（102 条，唯一数据源）
└── results/               # 原始结果，按 run_id 分目录
```

**核心文档：** [台账](docs/notes/LEDGER.md) · [测试规范](docs/notes/TESTING-STANDARD.md) · [避坑指南](docs/notes/LESSONS-LEARNED.md) · [分轮备注](docs/notes/ROUND-NOTES.md) · [data/summary.json](data/summary.json) · [data/README.md](data/README.md) · [results/](results/) · [fixtures/](fixtures/)（[SHA256SUMS](fixtures/SHA256SUMS)）· [harness/](harness/)

## 复现与维护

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

记录新成绩后的日常维护流程：

```bash
# 1) 更新 data/summary.json
python3 harness/build_site.py          # 2) 重新生成 docs/assets/{data,prompts}.js
python3 harness/build_site.py --check  # 3) 校验生成文件是否最新
```

harness 只依赖 Python 3 标准库；不内置任何端点、密钥或本机路径。`--tier B` 跑 18 格完整矩阵，耗时较长。

## 附录：Diorama 微缩场景题库

[`prompts/diorama-100.json`](prompts/diorama-100.json) 是 102 条微缩场景提示词（00 号 + 0A 号 + 01–100）的唯一数据源，用于同题跨模型出图/建模测试。在线看板切到「微缩场景题库」页即可浏览与导出。

- 分级规则（按长度与段落数）：**简单** ≤350 字且 ≤5 段；**困难** ≥1200 字或 ≥20 段；其余为**普通**（简单 40 / 普通 37 / 困难 25）。
- 原始来源中的模型品牌字段与品牌字样已剔除，仅保留出处与作者信息；`00` 号「鹈鹕骑单车」与 `0A` 号「斯巴达鹈鹕千里走单骑」为原创题。
- 页面数据内嵌于 [`docs/assets/prompts.js`](docs/assets/prompts.js)（`PROMPT_DATA`），与 JSON 内容一致，便于 GitHub Pages 静态部署。

## 已知局限

1. 除非注明，表中均为 **Tier A** 且多数 `spec_parity unmeasured`；按标准 §9 只能自用参考，不能当作对外结论。
2. 跨轮次口径不完全一致（2026-12-10 起为 Tier A 4 格，更早轮次为各自套件），只能比量级。
3. 并发维度基本空白：几乎全部为 C1，仅 12-05 一行记录过 16 流总吞吐 931 tok/s。
4. 质量评测、视觉输入、Tier B/C 完整矩阵（n=5、18 格）尚未跑过。
5. `fixtures/corpus` 为冻结的模板生成技术文本（4 个文件，各约 276 KB，去重后约一半行唯一），用于长 prompt 填充，不是真实外部语料。**Tier B 待办**：替换为真实开源文本切片，避免 speculative decoding 接受率虚高。
6. 2026-12-17 之后的多轮结果已按台账格式记入 [`LEDGER.md`](docs/notes/LEDGER.md)（WIN-006 起）；截至 2026-12-27 有 14 个 run 目录的原始数据随仓库发布，其余标注 `archived (not in repo)`。

## License

[Apache License 2.0](LICENSE)。引用本项目数据或结论时请注明仓库地址与对应 run_id / WIN 编号。
