# data/

`data/summary.json` 是所有图表与 README 最佳成绩表的**单一真相来源**（single source of truth）。

日常新增成绩的流程：

1. 先更新 `data/summary.json`；
2. 再运行 `python3 harness/build_site.py` 重新生成站点数据。

**不要手改** `docs/assets/data.js` 或 `docs/assets/prompts.js` —— 它们由 `harness/build_site.py` 从 `data/summary.json` 生成，手改会在下次构建时被覆盖。
