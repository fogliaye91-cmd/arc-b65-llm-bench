# 分轮备注（脱敏）

> 与 `README.md` 的横评主表配套：逐轮口径变化、配置 A/B、接受率复核等补充说明。数字以 `results/` 与 `LEDGER.md` 为准。

- **2026-12-20 xe-serve v0.18.0（2×B65，n=3）**：Muse Glimmer 95.23 tok/s（v0.17.0 为 92.95，+2.5%；接受率 19.02% vs 15.09%，target_layer_ids 修复生效）；NemoChonk code 格 95.1（v0.17.0 为 105.9，接受率 39.09% vs 47.56%，属采样波动范围），普通短 prompt 格 90.38（v0.17.0 为 83.91，+7.7%）；prefill 4079@13617 / 3289@64505。
- **2026-12-20 xe-serve v0.17.0（2×B65，n=3）**：Muse 92.95 tok/s（rc.1 同配置 77.85，+19.4%；接受率 15.09%）；NemoChonk code 格 105.9（接受率 47.56%）、普通短 prompt 格 83.91；DeepSeek-V4.1-Flash 27.33 tok/s（greedy，DSpark=5，接受率 61.97%），prefill 1173@13402 / 1498@63480。
- **2026-12-19 agent 任务测速（NemoChonk，xe-serve v0.16.1，2×B65）**：模拟 agent 环境，两个真实前端编码任务。任务 1：38 轮 / 68 次工具调用（失败 7）/ 平均 prompt 141,443 tok / 输出中位 1,011 tok/步 / decode 中位 88.7 tok/s；任务 2：58 轮 / 68 次工具调用（失败 10）/ 平均 prompt 119,968 tok / decode 中位 102.5 tok/s；两任务前缀缓存命中 97.7% / 98.3%。
- **2026-12-19 DFlash-2 配置 A/B（Muse，2×B65 TP2，kv int4，1M ctx，n=3）**：house 口径 adaptive K=15 77.85 tok/s / 接受率 12.8% · 固定 K=15 94.80 / 15.6% · `--dflash-k 11` 78.14 / 15.1%；上游口径（coding 512 tok，T=1.0/P=.95/top_k=64）adaptive K=15 87.15 / 14.0% · 固定 K=15 84.69 / 13.3%——关自适应无普适收益，保持 adaptive K=15。
- **2026-12-19 接受率复核**：`spec_accept_rate = accepted / drafted`（K=15 每步最多 15 个草稿 token），12–17% ≈ 每步接受 2.1 个草稿 token，非「投机失败率高」；同一配置下随机 seed 可让接受率在 18–35% 间波动，不能以接受率否定 decode 实测。
- **2026-12-17 同口径逐格（双卡）**：intel-arc-inference-server v1.9.1 vs xenithium v0.1.0：code 262.5 vs 254.6（+3.1%）· reasoning 401.8 vs 436.1（-7.9%）· 27k 摘要 250.9 vs 274.1（-8.5%）· 91k 摘要 213.9 vs 247.7（-13.6%）；冷输入 8719 vs 6819 / 8858 vs 6444。
- **2026-12-16 xenithium v0.2.0 基线**：客户端 392 tok/s（服务端 330），TTFT 32.3 ms，1M ctx，int8-v4 KV，步长 10.6 ms，接受 3.34 tok/step，278W / 1.16 tok/J；此轮口径为 concurrency=1 / natural length / 32 reqs / thinking off，与 12-10 起的 tierA 口径不同，只能看量级。
