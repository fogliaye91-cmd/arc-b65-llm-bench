# Testing Standard v1.0 — 推理基准出数纪律

> 生效：2026-12-07。由三份社区方法论合成：cookbook（证据链纪律）、Strata（冻结 fixture + 结果契约）、basalt（硬件探针 + 接受率披露）。
> 本标准是本站所有速度/质量数字的**出数门槛**：低于对应 tier 要求的数字不得引用、不得对比、不得发报告。

---

## 0. 三家各取什么（出处声明）

| 来源 | 取走的东西 | 不取的东西 |
|---|---|---|
| **cookbook** | 五列口径分列、三方位精度披露、spec_parity 作为 JSON 必填字段、防作弊四条、同 session A/B 对照、失败证据不可删、R1-R8 发表门思想 | vLLM 计数器依赖、126 条大矩阵 harness |
| **Strata** | 冻结 fixture + 哈希校验、12 项 sanity（指令/检索/工具调用）、seed 纪律、cached_tokens 超限即作废、结果契约（status: complete/partial/nonconforming）、「无隐形重试」 | 1800s 超时等社区分发细节、固定协议 ID 机制 |
| **basalt** | run-id = 配置身份哈希、drafter 接受率按 fixture 分列披露、硬件探针字段（PCIe 链路、H2D 带宽、RAM 带宽）、一个 setup 一条记录不许重复 | NVFP4/Blackwell 专属内容 |

---

## 1. 测量前必须钉死的身份字段（缺一不出数）

每次出数前，先落 `identity.json`：

```json
{
  "run_id": "<UTC日期>-<模型slug>-<短哈希>",
  "hardware": {"gpu_model": "<gpu_model>", "gpu_count": 2, "vram_each_gb": 32,
               "bandwidth_gbs": "<实读值>", "pcie": "<协商链路>", "topology": "TP2"},
  "engine": {"name": "<engine_name>", "version_or_commit": "<必填>", "build_date": "<必填>"},
  "model": {"family": "<模型家族>", "source_revision": "<上游 revision>",
            "quant_repo": "<权重来源，可脱敏为 omitted>",
            "file_sha256": ["<每文件>"],
            "arch": "<config.json 实读架构名>"},
  "quant_disclosure": {"weights": "W4A16", "activations": "a8", "kv": "int8-v4"},
  "drafter": {"name": "DFlash2", "tree": 7, "wide": 7, "mtp_depth": 3, "on": true},
  "runtime": {"context_tokens": 1048576, "kv_pool_tokens": 3392320, "slots": 16,
              "sampling": "model-card 默认（速度）/ greedy temp=0（parity、质量）"},
  "protocol": {"version": "xenithium-standard-v1", "tier": "A|B|C", "date_utc": ""}
}
```

**硬规则：**
- 任何身份字段变了 = 新 run_id，旧数字不得与新数字混排（「新结果世代」规则）
- **架构/硬件参数必须实读**：GPU 规格查厂商官方规格页，模型架构读 config.json。**禁止从速度数字反推硬件结论**
- 速度采样用 model-card 默认参数；greedy temp=0 只用于 parity 和质量判定，**greedy 速度不得当公开发布速度**
- 本仓库的固定工作站身份模板见 `profiles/dual-arc-pro-b65.json`

---

## 2. 环境门（开测前检查，全过才开跑）

1. 无其他推理进程（`pgrep -f 'xenithium|xe-serve|strata|vllm|llama'` 只许目标服务）
2. 服务端口无外部连接（`ss -tn state established`）
3. 引擎日志确认 drafter 状态与 identity.json 一致（`drafter graphs N`，N>0 = on）
4. KV 池容量 > 最大 prompt + 最大输出（不然砍格子，不许硬测）
5. 服务健康（`/v1/models` 200）
6. 环境探针（Tier B/C 必做，Tier A 可选）：PCIe 协商链路、显存余量、主机 RAM 带宽，存 `doctor.json`。**读数物理不合理时记存疑项，不许引用也不许删除**

---

## 3. 工作负载矩阵

### 3.1 完整矩阵（Tier B/C）

**冷输入格**（g1 输出，量 prefill）：
p512 · p2048 · p4096 · p8192 · p131071（全上下文）

**decode 格**（量 sustained decode，`ignore_eos`/锁输出长度）：
- p512 × g32/g128/g256/g512
- p8192 × g32/g128/g256/g512
- p131071 × g128（全上下文 decode，必测）

**每格协议**：预热 1 次同形状请求丢弃 → 实测 n=5 → 中位数。g 格必须锁满输出长度；早停样本只作排除证据保留，**绝不与完整样本混进同一个中位数**。

### 3.2 快测矩阵（Tier A，日常决策用）

4 格：`p0_code_g1024` · `p0_reasoning_g1024` · `p27000_summarize_g512` · `p131071_summarize_g512`
预热 1 + n=3 中位数。**Tier A 数字标「自用参考」，不得用于对外对比结论。**

> 注：本文早期草稿把第三格写作 `p8192_summarize_g512`，实际 harness 与历史数据用的是 `p27000_summarize_g512`；2026-12-21 起以本表为准（`p8192_summarize_g512` 仅在 Tier B 中使用）。

### 3.3 prompt 纪律

- prompt 内容用多样化自然文本/代码，每个实测请求开头放唯一熵段（保证缓存冷）
- 禁止重复合成文本当 headline 数字（虚高 drafter 接受率、扭曲长上下文计时）；NIAH 类格子单独标注为「检索/容量探针」
- prompt 长度以 tokenizer 实测为准（`apply_chat_template` 后的 usage），**不做字符估算**；目标长度与实际偏差 >2% 的格子如实标注实际 token 数
- 工具/JSON 类固定题目冻结成本地 fixture 文件，带 SHA-256（见 `fixtures/`），改动即换协议版本号

---

## 4. 计时口径（五列永远分列，禁止合并）

客户端单调钟 + 流式捕获首 token：

| 列 | 定义 |
|---|---|
| `ttft_s` | 发送 → 首 SSE 输出 token |
| `cold_input_rate` | 实际 prompt tokens ÷ TTFT（**含调度，非引擎原生 pp，禁止标 engine-native**） |
| `post_first_rate` | (completion−1) ÷ (end − first_token) = **tokSOut，主指标** |
| `tpot_s` | post_first_rate 的倒数 |
| `e2e_s` | 发送 → 完成 |

- headline 数字只用 post_first_rate，且输出 ≥128 token；**短爆发（<32 token）只当冒烟，永不进性能结论**
- 与任何外部数据对比前，先声明双方口径（client vs engine-native、TTFT 扣不扣、thinking 开关、采样参数），口径不一致的对比标「定位参考」而非「同口径对赛」
- 引擎侧能提供 `timings` 时，engine 计时和 client 计时**两列都存**，分开引用

---

## 5. 质量 + spec_parity（速度的合法性）

### 5.1 sanity 12 项（每次换引擎/换量化必跑，来自 Strata）
- I1-I4 指令跟随（JSON 构造、排序、逐字输出）
- R1-R4 长上下文检索（4K/16K，10%/50%/90% 位置埋键值对）
- T1-T4 工具调用（固定 mock schema，验结构化调用不验散文）
- 判分：精确比对 + 严格 JSON 解析（拒重复键、拒多余散文），无 LLM judge，无 partial credit。**分母恒 12，跳过也算分母**
- 冻结题目：`fixtures/sanity-12.json`（带 `SHA256SUMS`）

### 5.2 exact-answer 质量题库（Tier B/C 必跑，Tier A 快速版 10 题）
算术/逻辑/JSON/Python 各若干，字符串级判分为主、语义级判分单独列（**两个口径都报，不许只报好看的**——曾因严格判分对合法输出产生 json 假阴性，故必须双报）

### 5.3 spec_parity（凡带 drafter 的路线必做，JSON 必填字段，不是脚注）
```json
"spec_parity": {"status": "lossless|lossy|unmeasured", "items": 100, "identity": "100/100",
                "check": "drafter-on vs DRAFTER=0, greedy temp=0", "evidence": "<两份 parity json 路径>"}
```
- Tier A 最少 20 题；Tier B ≥50 题；Tier C ≥100 题且逐题 diff（列一致 ID、不一致 ID、逐字失败输出）
- 关 drafter 只用引擎正牌开关（如 `DRAFTER=0` 环境变量），重启后用日志 + 速度探针**双重实证**
- 测过一次 lossy 的路线保持 lossy 标签，直到在新栈上重测翻案
- `unmeasured` 的速度只是速度观察，**不是该模型的答案速度**

---

## 6. 防作弊四条（全 adopt）

1. **先冻结 harness 再改代码**：prompt 文件 SHA-256、输出预算、采样、计时脚本在跑候选臂之前钉死，基线臂同等待遇；禁止靠放松测试约束产生加速
2. **工作负载代表性**：headline 速度用非重复自然文本；重复文本格子单独标注
3. **三方位精度披露**：权重/激活/KV 精度贴在每个速度数字旁边；降 KV 精度必须附质量 delta
4. **禁止美化分子分母**：五列分列、sustained ≥128、prefill 不与 decode 合并、多并发吞吐不冒充单用户延迟

---

## 7. 对照实验纪律

- **一次只动一个变量**：drafter/精度/引擎/拓扑同时变 = 无法归因，此臂作废
- **同 session 对照**：A/B 臂必须同机同 session（base → candidate → base 交错更佳）；昨天 session 的数字是「背景」不是「对照」
- **基线不许静默降级**：对照基线必须以完整配置跑，不许用降级路径陪跑

---

## 8. 证据与结果契约

### 8.1 文件命名
输出文件**必须带模型 slug**：`speed-<model-slug>.json`（曾因文件名不带模型名导致多模型互相覆盖、raw 数据丢失）。run_id 可选配置哈希：同 setup 复跑覆盖旧文件并保留 notes，不同 setup 必然新文件。

### 8.2 目录布局
```text
results/<run_id>/
  identity.json          # §1 身份
  doctor.json            # 环境探针（Tier B/C）
  results.json           # 编译后 canonical 数字源（唯一数字源）
  tables.md              # 从 results.json 渲染，禁止手抄终端数字
  parity-*.json          # 两臂原始输出 + sha256
  FAILED/                # 失败、污染、早停证据——保留并标注，禁止删除
```

### 8.3 run status 三态
- `complete`：全部格子按协议跑完（含失败记录在案）
- `partial`：有跳过/中断，报告必须显眼标注，**partial 不进排名**
- `nonconforming`：身份字段缺失、缓存意外命中（cached_tokens 超过允许前缀）、prompt 超长偏差、设置被服务端静默替换 → 数字不引
- **无隐形重试**：失败的格子留下并标注；重跑 = 新 run_id

---

## 9. Tier 分级（什么数字能干什么用）

| Tier | 要求 | 允许用途 |
|---|---|---|
| **A 自用参考** | 快测 4 格、n=3、parity 20 题、身份字段齐 | 日常调参决策、内部报告 |
| **B 正式内部** | 完整矩阵、n=5、parity ≥50、质量双口径、环境探针、同 session A/B | 架构选型拍板、对外引用我方数字 |
| **C 公开/跨引擎** | B 全部 + parity ≥100 + R 门自检（引擎 commit 可溯、prompt/harness 公开、逐项 diff 可查）+ 口径声明 | 发社区、对外对赛 |

**跨引擎/跨社区对比规则**：只作「定位参考」；必须列双方卡型（实读规格）、量化三方、KV 精度、drafter 机制、计时口径、thinking 开关；缺任一项就在结论里写「不可比」。

---

## 10. 台账（防重蹈覆辙）

`LEDGER.md` 两张表，append-only：
- **DNR-nnn 已封死路线**：臂描述、结果（数字+形状或报错）、原因（或 `unexplained`）、适用范围、**重启条件**、证据、日期
- **WIN-nnn 已确立路线**：进 results 目录，带 parity 声明（含未测部分）
- **OPEN-nnn 存疑项**：待核实，核实前不得引用

规则：数字没有形状不入账；速度必须有 parity 佐证才能晋升推荐路线；原因写错比不写更糟（关门）；历史不可改写，翻案 = 新世代 + 链接旧条目。

---

## 附：本标准与工具的对应

| 标准条目 | 现有工具 | 缺口（升 Tier 需补） |
|---|---|---|
| §3.1 完整矩阵 | `harness/run_bench.py --suite speed --tier B`（18 格） | Tier B/C 尚无完整跑完的记录 |
| §5.1 sanity 12 | `harness/run_bench.py --suite sanity` + `fixtures/sanity-12.json` | 已在多轮 xe-serve 测试中跑通 12/12；历史 `canary-xen.py` 的 4 探针版本已弃用 |
| §5.2 质量题库 | `harness/run_bench.py --suite quality`（10 题，双口径） | Tier B/C 题库需扩充 |
| §5.3 spec_parity | `harness/run_bench.py --suite parity` + `fixtures/parity-prompts.json` | 题库目前 20 题，需扩到 ≥50/≥100 |
| §8.2 布局 | `results/<run_id>/` | 早期轮次 raw 未完整归档进本仓库 |
| §10 台账 | `LEDGER.md` | 已建立并回填 DNR-001~003、OPEN-001 与 WIN-001~019（2026-12-07 ~ 2026-12-20，按日期升序） |
