# arc-b65-llm-bench

**Language:** **English** | [简体中文](README.zh-CN.md)

Local LLM inference benchmark records on a dual Intel Arc Pro B65 workstation: testing standard, ledger, frozen fixtures and a reproducible harness.

📊 **Live dashboard** (1×B65 / 2×B65 filters, 7 color palettes, version trend charts): [https://fogliaye91-cmd.github.io/arc-b65-llm-bench/](https://fogliaye91-cmd.github.io/arc-b65-llm-bench/)

## Hardware

| Item | Value |
|---|---|
| GPU | 2× Intel Arc Pro B65, 32.5 GB VRAM per card (~30.3 GiB usable) |
| Memory bandwidth | 608 GB/s (Intel ARK; note: B60 is 456 GB/s) |
| Host | AMD EPYC 7302 16-Core / 123.5 GiB RAM |
| Default topology | TP2 (two-card tensor parallel) |

## Current Best per Model (as of 2027-01-02)

One row per model: the highest `decode_tps` among dual-card (`gpu_count == 2`) entries in [`data/summary.json`](data/summary.json), the single source of truth. All figures are Tier A self-reference, C1 single request, client monotonic clock, post-first tokSOut.

| Model | Quantization | Engine & Version | Decode (tok/s) | Prefill (tok/s) | Date |
|---|---|---|---:|---:|---|
| **qwen4-35b-a3b** | W4A16 (AutoRound int4 g128, KV int8-v4) | Arco `51f56e7` (TP2, DBlaze-V4, 16 slots, W4A8+XMX QSA, oneDNN) | **489.20** | 10764.24 `@18.9K` | 2027-01-02 |
| **qwen4-35b-uncensored** | W4A16 | xenithium-server `v0.1.0` | **480.8** | 6823 `@18.9K` | 2026-12-10 |
| **qwen4-35b-a3b-exl3-4.17** | EXL3 4.17bpw | xe-serve `v0.15.0-opt` | 264.5 | — | 2026-12-16 |
| **qwen38-flash-next** | int3 experts + int4 g64 (KV bf16) | intel-arc-inference-server `v1.13.0` (TP2, DFlash2, vision) | 249.19 | 3828.76 `@19.0K` | 2026-12-23 |
| **muse-glimmer-1.5-30b** | W4-g32 + QAT g256 (KV int4) | B-Line `v1.5.1` (TP2, DBlaze-P7) | 229.6 | 3175 `@18.4K` | 2026-12-24 |
| **nemochonk-nano-95b-a7b** | MXFP4 experts + Q8_0 dense (KV int4) | B-Line `v1.4.4` (TP2, DBlaze-2 V2, zero-flag default) | 179.4 | — | 2026-12-22 |
| **nemochonk-mistral** | MXFP4 experts + FP8 dense (KV FP8) | xe-serve `v0.19.0` (TP2, mtp-k 3) | 136.88 | 4754 `@18.8K` | 2026-12-23 |
| **hy4.1-flash (DERISKED)** | IQ2_XXS gu / IQ2_S+IQ2_XXS dn + DERISKED 50-tensor overlay (KV int4) | B-Line `v1.5.10` (TP2, DBlaze-V3 cut=0.05, GPU vision, 4 slots) | 130.28 | 1405.52 `@18.6K` | 2026-12-27 |
| **nemochonk-mistral (agent)** | MXFP4 experts + FP8 dense (KV FP8) | xe-serve `v0.16.1` | 95.6 | — | 2026-12-19 |
| **hy4.1-flash** | IQ2_XXS gu / IQ2_S+IQ2_XXS dn (KV int4) | B-Line `v1.5.10` (TP2, DBlaze-V3 cut=0.05, GPU vision, 4 slots) | 134.73 | 1405.73 `@18.6K` | 2026-12-27 |
| **deepseek-v4.1-flash-1214** | EXL3 2.25bpw (Engram FP8) | xe-serve `v0.16.0` | 33.94 | 1373 `@89.8K` | 2026-12-17 |

Notes: `Prefill` shows tok/s `@` prompt tokens; `—` = not measured. `nemochonk-mistral (agent)` is a simulated serial agent workload, not a standard Tier A cell. Latest Arco `51f56e7` Tier A suite (2027-01-02, 5 models, `parity unmeasured`): `qwen4-35b-a3b` sets the new overall #1 decode at **489.20** tok/s (`code` 275.36, `19K` prefill 10764.24, `92K` prefill 10598.28, sanity `12/12`); `qwen38-flash-next` reaches 223.46 tok/s (`code` 122.08, `19K` prefill **4571.82**, `92K` prefill **4523.87**, sanity `12/12`); `muse-glimmer-1.5-30b` reaches 183.12 tok/s (`code` 138.28, `18K` prefill **3620.36**, `88K` prefill 2720.5, sanity `9/12`); `nemochonk-nano-95b-a7b` reaches 109.48 tok/s default-sampling (`19K` prefill **5307.19** on 100% BF16 KV, `91K` prefill 4602.5, greedy `t=0` no-think `qs-256` ref 171.34, sanity `12/12`); `deepseek-v4.1-flash-1214` (vendored `xe-serve` `v0.20.1`) reaches 32.27 tok/s (`code` 32.74, `90K` decode 29.54, `19K` prefill 882.53, `90K` prefill 934.62, sanity `11/12`). Best 1×B65 references: qwen4-35b-a3b 369.3 (xenithium-server `v0.2.0`), qwen4-35b-uncensored 349.1 (xenithium `v0.2.0`), qwen4-35b-a3b-exl3-4.17 214.01 (xe-serve `v0.19.0`), muse-glimmer-1.5-30b 113.85 (xe-serve `v0.19.0`).

For the full 71-entry history and interactive filtering, open the [Live Dashboard](https://fogliaye91-cmd.github.io/arc-b65-llm-bench/) or read [`data/summary.json`](data/summary.json).

## Repository Layout

```
arc-b65-llm-bench/
├── data/
│   ├── summary.json       # single source of truth (71 entries, updated_at 2027-01-02)
│   └── README.md          # update workflow for summary.json
├── docs/
│   ├── index.html         # GitHub Pages dashboard entry
│   ├── assets/            # generated data.js / prompts.js (do not edit by hand)
│   └── notes/             # LEDGER, TESTING-STANDARD, LESSONS-LEARNED, ROUND-NOTES
├── fixtures/              # frozen sanity-12 / parity-20 / corpus, protected by SHA256SUMS
├── harness/               # run_bench.py, compile_report.py, build_site.py, validate_repo.py
├── profiles/              # hardware identity templates
├── prompts/               # diorama-100.json (102 prompts, only source)
└── results/               # raw results, one directory per run_id
```

**Key docs:** [Ledger](docs/notes/LEDGER.md) · [Testing standard](docs/notes/TESTING-STANDARD.md) · [Lessons learned](docs/notes/LESSONS-LEARNED.md) · [Round notes](docs/notes/ROUND-NOTES.md) · [data/summary.json](data/summary.json) · [data/README.md](data/README.md) · [results/](results/) · [fixtures/](fixtures/) ([SHA256SUMS](fixtures/SHA256SUMS)) · [harness/](harness/)

## Reproduce & Maintain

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

Daily maintenance after recording a new run:

```bash
# 1) update data/summary.json
python3 harness/build_site.py          # 2) regenerate docs/assets/{data,prompts}.js
python3 harness/build_site.py --check  # 3) verify generated files are up to date
python3 harness/validate_repo.py       # 4) run full local/CI validation suite
```

`python3 harness/validate_repo.py` runs the exact check suite enforced by GitHub Actions CI on every push and pull request (compiling `harness/*.py`, parsing and validating JSON files, verifying `fixtures/SHA256SUMS`, and running `harness/build_site.py --check`).

The harness depends only on the Python 3 standard library; no endpoints, keys or local paths are built in. `--tier B` runs the full 18-cell matrix and takes longer.

## Appendix: Diorama prompt library

[`prompts/diorama-100.json`](prompts/diorama-100.json) is the single source of the 102 diorama-scene prompts (No. 00 + 0A + 01–100) for same-prompt cross-model image/modeling tests. Browse and export them from the "Diorama Prompts" tab in the dashboard.

- Difficulty by length and paragraph count: **Easy** ≤350 chars and ≤5 paragraphs; **Hard** ≥1200 chars or ≥20 paragraphs; the rest **Medium** (Easy 40 / Medium 37 / Hard 25).
- Model-brand fields and wording were removed; only source and author info is kept. No. `00` "pelican riding a bicycle" and `0A` "Spartan pelican long ride" are original.
- Page data is embedded in [`docs/assets/prompts.js`](docs/assets/prompts.js) (`PROMPT_DATA`), identical to the JSON, for static GitHub Pages deployment.

## Known limitations

1. Unless noted, rows are **Tier A** and mostly `spec_parity unmeasured`; per standard §9 they are self-reference only, not external conclusions.
2. Protocols differ across rounds (Tier A 4-cell from 2026-12-10; earlier rounds use their own suites) — compare magnitudes only.
3. Concurrency is largely unmeasured: almost all rows are C1; only a 12-05 row records a 16-stream aggregate (931 tok/s).
4. Quality evaluation, vision input and the full Tier B/C matrix (n=5, 18 cells) have not been run yet.
5. `fixtures/corpus` is frozen template-generated text (4 files, ~276 KB each, about half the lines unique after dedup) used to fill long prompts; it is not real external corpus. **Tier B TODO**: replace with real open-source text slices to avoid inflated speculative-decoding acceptance.
6. Since 2026-12-17 rounds are recorded in [`LEDGER.md`](docs/notes/LEDGER.md) (WIN-006 onward); 14 run directories ship raw data in `results/` as of 2026-12-27, the rest are marked `archived (not in repo)`.

## License

[Apache License 2.0](LICENSE). When citing data or conclusions from this project, please include the repository URL and the corresponding run_id / WIN number.
