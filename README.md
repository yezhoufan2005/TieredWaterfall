# TieredWaterfall

水利数据自动分类分级演示系统。先用表及字段元数据识别业务术语，再给出业务分类和安全级别建议，保留证据供人工复核。

## M0 工作台原型

使用 Node.js 24 和 pnpm 11.15.1，在仓库根目录运行：

```sh
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend dev --host 127.0.0.1
```

打开终端显示的本地地址。首屏载入 12 个演示字段。选择“灌区名称”查看不同级别的候选，输入复核依据并确认。再将术语改为未收录的名称，检查旧级别是否清空、复核历史是否保留。

本原型使用固定演示映射，不是完整判定服务。支持 UTF-8 CSV（最多 1 MB、2,000 行），表头为表名、表描述、字段名、字段描述，可下载模板。其他列不参与判断。文件不上传；刷新或重新导入会清空当前修改，请先导出 CSV。Excel、持久化和模型集成见路线图。

本地检查：`pnpm --dir frontend lint`、`pnpm --dir frontend test`、`pnpm --dir frontend build`。构建包含 TypeScript 严格类型检查。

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
