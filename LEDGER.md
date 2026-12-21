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

## 存疑项（不封死，待核实）

| ID | 事项 | 状态 |
|---|---|---|
| OPEN-001 | `lspci` 报两卡 LnkCap 2.5GT/s x1，物理不可能（608 GB/s 的卡 35B 权重数十秒装完）；疑为内部虚拟端口读数 | 待用内核日志/实测带宽核实；核实前任何报告不得引用该读数 |

> 说明：2026-12-17 之后的轮次（xe-serve v0.16.1–v0.18.0、xenithium v0.2.0 等）尚未按本台账格式入账，其数字见 README 横评主表，状态一律为 Tier A 自用参考、parity unmeasured。
