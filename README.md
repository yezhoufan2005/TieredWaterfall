# TieredWaterfall

水利数据自动分类分级演示系统。先用表及字段元数据识别业务术语，再给出业务分类和安全级别建议，保留证据供人工复核。

项目处于 M0，尚无可启动的 Web 应用。当前可运行材料审计，复核现有规则库与历史评估基线。

## 开发入口

- [路线图与当前任务](docs/roadmap.md)
- [协作与开发约定](CLAUDE.md)
- [决策记录](docs/adr/)
- [材料检查说明](docs/data-and-rules.md)

## 本地检查

需要 Python 3.13 与 uv。在仓库根目录运行：

```sh
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest
uv run --locked python -m scripts.audit_materials
```

前三项质量检查无需原始材料。最后一项需要在本机 `materials/` 放置授权的原始工作簿，只读文件并输出聚合统计。原始材料及 `.local/` 下的派生数据不入库。通过 GitHub Actions 的检查和可运行版本发布分别在相应阶段接入，请见路线图。
