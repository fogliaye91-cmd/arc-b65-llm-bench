# 测试台账 — append-only，禁止改写历史条目

> 翻案 = 新增条目并链接旧条目。原因写 `unexplained` 是合法且诚实的。
> 证据列中的路径均为脱敏标签：本仓库未收录的早期 raw 数据标注为 `archived (not in repo)`。

## DNR-nnn 已封死路线

| ID | 臂 | 结果 | 原因 | 适用范围 | 重启条件 | 证据 | 日期 |
|---|---|---|---|---|---|---|---|
| DNR-001 | bench 输出文件名不带模型 slug | 首跑覆盖了另一模型的 speed/quality/parity raw 文件，逐轮数据不可恢复 | 文件名冲突 | 一切多模型共用输出目录的场景 | 无（已修：文件名强制带 slug） | `results/{qwen4,flashnext}/`（archived，not in repo） | 2026-12-07 |
| DNR-002 | 用 systemd override 传 `Environment=EXTRA_ARGS=--drafter 0` 关 drafter | 引擎参数对齐错乱，服务启动异常 | systemd 按空格拆值且未加引号；且绕开了正牌开关 | 所有推理服务的 drafter 开关 | 无（正牌开关是 `DRAFTER=0`，见 WIN-001） | session log + engine start script（path omitted） | 2026-12-07 |
| DNR-003 | 128 token 上限的 prose 探针 | 校验词未出现即被截断，假阴性 | 脚手架输出上限过小 | 直接对服务跑的 canary 脚本 | 无（按标准 §5.1 用 12 题 fixture 重写，见 `fixtures/sanity-12.json`） | `results/qwen4/canary.json`（archived，not in repo） | 2026-12-07 |

## WIN-nnn 已确立路线

| ID | 路线 | 数字（Tier A，自用参考） | parity | 适用范围 | 证据 | 日期 |
|---|---|---|---|---|---|---|
| WIN-001 | Qwen4-35B-A3B W4A16 + DFlash2，2×B65 TP2，`DRAFTER=0` 为正牌 drafter 开关 | code 281 / reasoning 466 / p41K 256 / p198K 225 tok/s（post-first）；prefill 7.5–8k | 20/20 lossless（Tier A 小集） | 同配置复现 | `results/qwen4/summary.json`（archived，not in repo） | 2026-12-07 |
| WIN-002 | FlashNext 125B MoE W4A16 + DFlash2，2×B65 TP2 | code 136 / reasoning 187 / p41K 106 / p198K 89 tok/s；prefill 2.8–3k | 20/20 lossless（Tier A 小集） | 同配置复现 | `results/flashnext/summary.json`（archived，not in repo） | 2026-12-07 |
| WIN-003 | xe-serve 0.15.0-rc.4 EXL3 4.17 + DFlash2 (k=7)，2×B65 TP2，PLE int8，max_seq 1M，bf16 KV | Tier A partial：code 211.5 / reasoning 299.5 post-first tok/s；p18930 prefill 9614 tok/s；p91566 decode 182.8 tok/s；sanity 12/12，quality strict 9/10 · semantic 10/10 | unmeasured（仅 drafter-on 臂，未重启关 drafter） | 同配置复现 | archived (not in repo) | 2026-12-15 |
| WIN-004 | 同 WIN-003，单卡 1×B65 TP1：官方单卡配方 kv int8 / max_seq 262144 / max-concurrent 4 / prefill-layer-slice 2 | Tier A partial：code 159.5 / reasoning 271.7 post-first tok/s；p18929 prefill 6024 tok/s；p91566 prefill 5097 tok/s、decode 153.2 tok/s；sanity 12/12，quality strict 9/10 · semantic 10/10 | unmeasured（仅 drafter-on 臂） | 同配置复现 | archived (not in repo) | 2026-12-15 |
| WIN-005 | xe-serve 0.15.0 DeepSeek-V4.1-Flash-1214 EXL3 2.25bpw + DSpark (`--dspark 5`) + FP8 Engram，2×B65 PP=2，`--moe-host-gb 88`，max_seq 131072 | Tier A partial：reasoning 27.5 / code 23.8 / p18538 22.4 / p89842 20.1 post-first tok/s；prefill 543@18538 / 797@89842 tok/s；sanity 11/12（R4 JSONDecodeError），quality strict 9/10 · semantic 9/10 | unmeasured（仅 drafter-on 臂） | 同配置复现 | archived (not in repo) | 2026-12-16 |
| WIN-006 | xenithium-server v0.2.0，Qwen4-35B-A3B W4A16（专家 int4 + dense int8），1×B65，1M ctx，int8-v4 KV | Tier A：reasoning 369.3 / code 202.6 / 27k 摘要 202.4 / 91k 摘要 196.5 post-first tok/s；prefill 4661@91567 tok/s；TTFT 38 ms（74 tok）/ 19.64 s（91567 tok） | unmeasured | 单卡 35B 配置 | archived (not in repo) | 2026-12-17 |
| WIN-007 | intel-arc-inference-server v1.9.1，Qwen4-35B-A3B W4A16，2×B65，1M ctx | Tier A：reasoning 401.8 / code 262.5 / 27k 摘要 250.9 / 91k 213.9 post-first tok/s；prefill 8858@91566 tok/s；TTFT 84 ms（76 tok）/ 10.34 s（91566 tok） | unmeasured | 双卡 35B 配置 | archived (not in repo) | 2026-12-17 |
| WIN-008 | intel-arc-inference-server v1.9.1，Qwen4-35B-A3B W4A16，1×B65，262K ctx（bf16 KV） | Tier A：reasoning 307.1 / code 232.7 / 27k 摘要 195.5 / 91k 178.2 post-first tok/s；prefill 4926@91566 tok/s；TTFT 78 ms（76 tok）/ 18.59 s（91566 tok） | unmeasured | 单卡 35B 配置 | archived (not in repo) | 2026-12-17 |
| WIN-009 | xe-serve v0.16.0，DeepSeek-V4.1-Flash-1214 EXL3 2.25bpw + DSpark K=5 + FP8 Engram，2×B65 PP2，`--moe-host-gb 80`，max_seq 131072 | Tier A：reasoning 33.94 / code 27.06 / 27k 摘要 28.21 / 91k 摘要 24.03 post-first tok/s；prefill 1373@89840 tok/s；TTFT 1.16 s（75 tok）/ 65.42 s（89840 tok）；sanity/quality 未测 | unmeasured | 双卡 763B 主机分层配置 | `results/20261217-dsv41-xeserve-v0160/` | 2026-12-17 |
| WIN-010 | xe-serve v0.16.1-opt，同上模型与拓扑（前缀缓存默认开 + engram take_slot 修复 + `DEC_SCAN=4096`） | Tier A：reasoning 24.97 / code 27.50 / 27k 摘要 23.09 / 91k 摘要 22.79 post-first tok/s；prefill 1337@89842 tok/s；注：重启时热档案已积累 ~2.5h 流量（warm-start 种入 8023/7556 专家），与前几轮不可直接横比 | unmeasured | 双卡 763B 主机分层配置 | archived (not in repo) | 2026-12-18 |
| WIN-011 | xe-serve v0.17.0-rc.1，Muse-Glimmer-1.5-30B-INT4（QAT W4A8 gs=256，KV int4 / SWA FP16），1×B65，262K ctx，DFlash-2 K=15 | Tier A：decode 67.09 post-first tok/s（n=3 中位 67.09/73.37/51.03，接受率 12.2–20.2%）；prefill 1564@13299 tok/s；TTFT 0.333 s（173 tok）/ 8.50 s（13299 tok）；262K max / 62449 实测 | unmeasured | 单卡 30B 配置 | archived (not in repo) | 2026-12-19 |
| WIN-012 | xe-serve v0.17.0-rc.1，Muse-Glimmer-1.5-30B-INT4，2×B65 TP2，1M ctx（每卡 weights 8.45GiB + kv 2.19GiB） | Tier A：decode 77.85 post-first tok/s（较单卡 +16%）；prefill 2699@13298 / 2045@62449 tok/s；TTFT 0.189 s（172 tok）/ 4.93 s（13299 tok）/ 30.54 s（62449 tok） | unmeasured | 双卡 30B 配置 | archived (not in repo) | 2026-12-19 |
| WIN-013 | xe-serve v0.16.1，NemoChonk-Nano-95B-A7B-Preview（官方 safetensors，MXFP4 专家 + FP8 dense，KV FP8），2×B65 TP2，MTP-K3，max_seq 262144 | Tier A：decode 116.44 post-first tok/s（coding reasoning 格，320 tok，接受率 57.7%）；prefill 3828@13616 / 3083@64505 tok/s；TTFT 0.153 s（43 tok）/ 3.56 s（13616 tok）/ 20.92 s（64505 tok） | unmeasured | 双卡 95B MoE 配置 | archived (not in repo) | 2026-12-19 |
| WIN-014 | xe-serve v0.16.1，NemoChonk，2×B65，模拟 agent 环境（两个真实前端编码任务） | Tier A：任务内 decode 中位 88.7–102.5 tok/s；前缀缓存命中 97.7% / 98.3%；平均 prompt 141,443 / 119,968 tok；输出中位 1,011 / 191 tok/步；任务墙钟 17.8 / 14.9 分钟 | unmeasured | agent 流量特征下的延迟参考 | archived (not in repo) | 2026-12-19 |
| WIN-015 | xe-serve v0.17.0，Muse-Glimmer-1.5-30B-INT4，2×B65 TP2，1M ctx，DFlash-2 adaptive K=15 | Tier A：decode 92.95 post-first tok/s（较 rc.1 +19.4%，接受率 15.09%）；prefill 2746@13300 / 2119@62449 tok/s | unmeasured | 双卡 30B 配置 | archived (not in repo) | 2026-12-20 |
| WIN-016 | xe-serve v0.17.0，NemoChonk，2×B65 TP2，MTP-K3 | Tier A：code 格 105.9 post-first tok/s（接受率 47.56%）· 普通短 prompt 格 83.91（server default min_p=0.005）；prefill 4109@13618 / 3331@64505 tok/s | unmeasured | 双卡 95B MoE 配置 | archived (not in repo) | 2026-12-20 |
| WIN-017 | xe-serve v0.17.0，DeepSeek-V4.1-Flash-1214 EXL3 2.25bpw + DSpark K=5，2×B65 PP2，`--moe-host-gb 80` | Tier A：decode 27.33 post-first tok/s（greedy，接受率 61.97%）；prefill 1173@13402 / 1498@63480 tok/s；同日 `--moe-host-gb 32` 为 21.2 tok/s | unmeasured | 双卡 763B 主机分层配置 | archived (not in repo) | 2026-12-20 |
| WIN-018 | xe-serve v0.18.0，Muse-Glimmer-1.5-30B-INT4，2×B65 TP2，1M ctx，DFlash-2 K=15 | Tier A：decode 95.23 post-first tok/s（接受率 19.02%，较 v0.17.0 +2.5%）；prefill 2719@13298 / 2118@62448 tok/s；TTFT 0.188 s（172 tok）/ 4.89 s（13298 tok）/ 29.49 s（62448 tok） | unmeasured | 双卡 30B 配置 | `results/20261220-muse15-xeserve-v0180/` | 2026-12-20 |
| WIN-019 | xe-serve v0.18.0，NemoChonk-Nano-95B-A7B，2×B65 TP2，MTP-K3，max_seq 262144 | Tier A：code 格 95.1 post-first tok/s（接受率 39.09%）· 普通短 prompt 格 90.38；prefill 4079@13617 / 3289@64505 tok/s；TTFT 0.140 s（38 tok）/ 3.34 s（13617 tok）/ 19.61 s（64505 tok） | unmeasured | 双卡 95B MoE 配置 | `results/20261220-nemochonk-xeserve-v0180/` | 2026-12-20 |
| WIN-020 | xe-serve v0.18.0，Muse-Glimmer-1.5-30B-INT4（INT4 QAT W4A8 gs=256，KV int4 / SWA FP16），1×B65 TP1（device 1），1M ctx，DFlash-2 K=15 | Tier A：reasoning 107.15 / code 56.1 / 27K 摘要 45.87 / 88K 摘要 16.52 post-first tok/s；prefill 1530@18357 / 937@88306 tok/s；TTFT 0.339 s（186 tok）/ 12.00 s（18357 tok）/ 94.20 s（88306 tok）；1M max / 88306 实测 | unmeasured | 单卡 30B 配置 | `results/20261221-muse15-xeserve-v0180-1card/` | 2026-12-21 |
| WIN-021 | xenithium-server v0.2.0，Qwen4-35B-Uncensored W4A16，KV int8-v4，1×B65 TP1（GPU0），1M ctx，DFlash2 | Tier A：reasoning 349.1 / code 218.94 / 27K 摘要 213.78 / 91K 摘要 217.68 post-first tok/s；prefill 5297@18929 / 4799@91565 tok/s；TTFT 0.037 s（77 tok）/ 3.57 s（18929 tok）/ 19.08 s（91565 tok）；1M max / 91565 实测 | unmeasured | 单卡 35B uncensored 配置 | `results/20261221-uncensored-xenithium-v020-1card/` | 2026-12-21 |
| WIN-022 | B-Line v1.4.2-rc1（TP2），Muse-Glimmer-1.5-30B（W4-g32 + 本地生成的 QAT g256 overlay，DBlaze-P7，int4 KV，131072 ctx，8 槽，prefix-cache 8 GiB，kv-spill ram） | HTTP 端到端（含 prefill）greedy 600 tok n=3 中位 162.7 tok/s（GSM8K 202.4 / 中文 161.9 / 代码 162.7；xhigh）；sampled T=1/p=0.95/k=64：GSM8K 170.4 / 中文 99.6；prefill 2536@168 tok/s；接受率 22–29%；TTFT / 长上下文 / 质量未测 | unmeasured | 双卡 B-Line 路线（对照上游 2×B70 约 0.70×） | archived (not in repo) | 2026-12-21 |
| WIN-023 | B-Line v1.4.2-rc1（TP2，MTP-3），NemoChonk-Nano-95B-A7B（MXFP4 专家 + Q8_0 dense，KV int8-v4，16384 ctx） | HTTP 端到端（含 prefill）greedy 76.2 tok/s（208 tok 单次）/ 85.8（74 tok 短答）；prefill 322@25 tok/s；TTFT / 长上下文未测；单次未做 n=3 | unmeasured | 双卡 B-Line 路线（对照上游 2×B70 约 0.7×） | archived (not in repo) | 2026-12-21 |
| WIN-024 | intel-arc-inference-server v1.12.0，Qwen3.8-Flash-Next int3-experts-g64-GPTQ（专家 int3 + 其余 int4 g64，KV bf16），2×B65 TP2，262K ctx，DFlash2（K≤7 自适应） | Tier A：reasoning 231.54 / code 139.27 / 27K 摘要 148.22 / 91K 摘要 137.75 post-first tok/s；prefill 3826@18961 / 4151@91596 tok/s；TTFT 0.394 s（105 tok）/ 4.96 s（18961 tok）/ 22.06 s（91596 tok）；sanity 12/12 | unmeasured | 双卡 Flash-Next int3 配置 | `results/20261222-flashnext-intelarc-v1120/` | 2026-12-22 |

## 存疑项（不封死，待核实）

| ID | 事项 | 状态 |
|---|---|---|
| OPEN-001 | `lspci` 报两卡 LnkCap 2.5GT/s x1，物理不可能（608 GB/s 的卡 35B 权重数十秒装完）；疑为内部虚拟端口读数 | 待用内核日志/实测带宽核实；核实前任何报告不得引用该读数 |

> 说明：WIN-006~019 覆盖 2026-12-17 ~ 2026-12-20，WIN-020~021 为 2026-12-21 单卡（1×B65）补充，WIN-022~023 为 2026-12-21 B-Line v1.4.2-rc1 双卡首测（HTTP 端到端口径）（按日期升序追加）。这些条目全部为 Tier A 自用参考、`parity unmeasured`，按标准 §5.3 只能作为速度观察，不是最终答案速度。
