# 实验记录

本目录保存可公开的实验聚合结果，供实验报告和论文附录引用。逐行原始数据含人工标签和受限材料的派生内容，只留在本机 `.local/`，两者通过 SHA-256 对应。

## 文件

| 位置 | 内容 | 是否进 Git |
|---|---|---|
| `docs/experiments/runs.csv` | 每次评估一行：区间、外发模式、变体、提示、目录、业务倾向版本、提交、调用次数、token、耗时及各项指标的“命中/分母” | 是 |
| `.local/evaluation/reports/*.json` | 每次评估的完整报告，含按待复核原因、分歧路径的聚合；`*-dev-ladder.json` 为开发集逐级对照 | 否 |
| `.local/evaluation/model-*.jsonl` | 模型逐行输出缓存，按行号、外发模式、提示、目录和变体区分 | 否 |
| `.local/evaluation/tendencies/` | 每版业务倾向及其逐项采纳与拒绝证据 | 否 |
| `.local/catalogs/*.json` | 每版目录快照，对旧缓存重新评分时使用 | 否 |
| `.local/evaluation/rainfall-v1.json`、`freeze-v1.json`、`freeze-v2.json`、`freeze-v3.json` | 开发集与留出集切分清单、留出集三次冻结记录 | 否 |
| `.local/evaluation/reports/manual-subset.json` | 报告级人工核对子集（`report-subset-v1`），含复核结论、最小复算输入和模型候选计数，不含正文；默认不提交 | 否 |
| `.local/evaluation/manifest.json` | 以上本机文件的 SHA-256、缓存各条件行数和已知缺口 | 否 |

`runs.csv` 只含聚合计数，不含字段明细、人工标签或模型输出。

## 生成与复现

1. 评估：`uv run --locked python -m scripts.evaluate_model [--variant ...] [--tendencies .local/tendencies.json]`。非抽样运行会自动把报告写入 `.local/evaluation/reports/`，报告记录提交和推断代码是否有未提交改动。
2. 逐级对照：`uv run --locked python -m scripts.ablate_development`，只读开发集和基线缓存，不调用模型。
3. 汇总：`uv run --locked python -m scripts.export_experiments`，重写 `runs.csv`。
4. 复现：检出报告中的提交，使用同版本目录快照和缓存，加 `--score-only` 评分，不调用模型。“代码未提交”为“是”的行不能由该提交复现，正式引用前应在提交后重跑评分。

## 作为论文附件

- 正文表格引用 `runs.csv` 的行，写明报告文件名和 SHA-256 前缀。
- 附件可提交 `runs.csv` 和各报告的聚合部分。逐行缓存、证据文件和人工标签须经指导老师和材料提供方同意后另行提交，不放入公开仓库。
- 本机原始数据只有一份，建议定期把 `.local/` 加密备份到学校或个人的离线存储。

## 已知缺口

- 2026-12-25 前的 v6 报告由当时任务输出补存，没有提交号；对应代码已合入 `6908695`（#16）。
- M3.4（目录 `sl323-v2-1388e34592a451fa`、assist-v5）的宽松与严格报告未单独保存，聚合数见[评估文档](../evaluation.md#标准派生字段规则评估-v6)。逐行缓存仍在，但当时的目录快照未留存，按原提交重建得到的版本号不同，不能按原缓存键直接重评。
- 内部留出集 v1 的报告只保留聚合数。v2 冻结后评分一次，报告自动留存；此后留出集只作回归对照。
- v6 之前的各轮没有记录推断耗时。
- 2026-12-27 合并去重规则库开发集评估因模型服务超时中断两次（107 行和 280 行时写出的报告），中断报告和在提交前生成、带有未提交标记的报告已移到 `.local/evaluation/interrupted/`，不进入 `runs.csv`；正式引用的是提交 `3719985` 后以 `--rules-only` 与 `--score-only` 重评的报告。
- 2026-12-27 同一 v4 目录另有一次干净模型基线（提交 `267504d`，300 行、0 失败、875 次调用，报告 `20261227T091415-dev-baseline.json`）和仅关闭术语审查推理的对照（`20261227T093307-dev-term-thinking-only.json`，1 行失败，未启用为默认）。同一基线两次运行的输出存在运行间波动，逐项差量见[评估文档](../evaluation.md#开发集提速对照-v7仅关闭术语审查推理2026-12-27)。
