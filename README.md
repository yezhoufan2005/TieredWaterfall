# TieredWaterfall

水利数据自动分类分级演示系统。先用表及字段元数据识别业务术语，再给出业务分类和安全级别建议，保留证据供人工复核；在字段级之上支持报告级分类分级、原文解析和模型候选。面向单人本机运行与离线演示，所有数据留在本机。

## 快速启动

**Docker Compose（推荐）**：在仓库根目录执行 `docker compose up -d --build --wait`，访问 http://127.0.0.1:8080/ 。端口占用时在命令前加 `TW_PORT=18080` 并访问对应端口；`docker compose down` 停止并保留数据卷。首次构建需要网络。

**本地热更新**：使用 Python 3.13、uv、Node.js 24 和 pnpm 11.15.1，在仓库根目录执行：

```sh
uv sync --locked
pnpm --dir frontend install --frozen-lockfile
uv run --locked python -m scripts.dev
```

打开 http://127.0.0.1:5173/ ，修改 `backend/` 后自动重载，修改 `frontend/` 后热更新；数据库默认在 `.local/tasks.sqlite3`，与容器卷相互独立。端口占用时设置 `TW_API_PORT`、`TW_WEB_PORT` 或传 `--api-port`、`--web-port`。按 `Ctrl-C` 同时停止前后端。API 文档在 http://127.0.0.1:8000/docs 。

首次打开首页为空态，点击“使用样例开始”会创建 12 条合成样例字段任务并进入字段演示引导。每次导入新建任务，复核记录保存在 SQLite，刷新后仍可查看。

## 功能与页面

左侧主导航包含五项：工作台、字段任务、报告任务、标准与规则、模型与评估。页面路径和旧链接重定向如下：

| 路径 | 页面 |
|---|---|
| `/` | 工作台首页：概览指标、待处理事项、快捷入口、首次使用清单 |
| `/fields`、`/fields/:id` | 字段任务列表与字段分类分级工作台（筛选、复核、批量操作、导出、演示引导） |
| `/reports`、`/reports/:id` | 报告任务列表与报告工作台（元数据、上下文、规则、解析任务、模型辅助、复核与导出） |
| `/rules/catalog`、`/rules/report-rules`、`/rules/diff` | 标准与规则中心：规则目录、报告规则与影响预评估、版本与差异 |
| `/model/service`、`/model/evaluation` | 模型与评估中心：模型服务配置、本地评估摘要 |

旧链接 `?task=编号`、`?view=reports&report=编号`、`/history`、`/demo` 会重定向到对应页面。

**导入范围**：支持 UTF-8 CSV（1 MB）和 XLS、XLSX（5 MB，第一张工作表，表头在第一或第二行），每次最多 2,000 条记录。四列为表名、表描述、字段名、字段描述，描述值可空。导出支持 XLSX 与 CSV，字段工作台可导出所选。请只导入获准使用的材料。

**判定口径**：内置样例使用演示目录；普通上传使用本机安装的标准目录与业务术语规则，未安装时仅提供少量已核对的标准参考。字段工作台标题栏显示当前任务使用的目录版本。同名候选、多条规则和仅标准参考都需要复核；未配置模型服务时不调用外部模型，模型输出只是建议，须人工采纳。业务倾向默认不启用，导入时勾选才并入任务快照。详见[数据与规则](docs/data-and-rules.md)与 [ADR](docs/adr/)。

**演示引导**：字段任务和报告任务在使用样例时自动显示演示引导，可随时重开；独立的演示模式页和投屏模式已因与引导重复而移除。

## 本地标准目录

有授权原件时，在仓库根目录执行：

```sh
uv run --locked python -m scripts.build_catalog
```

随后启动或重启后端，导入新清单后字段工作台标题栏应显示新的目录版本，旧任务保留原来的目录快照。如需从人工结果归纳业务倾向，执行 `uv run --locked python -m scripts.derive_tendencies` 并在导入时勾选“启用业务倾向”，见 [ADR 0008](docs/adr/0008-business-tendencies.md)。详见[本地目录构建与容器挂载](docs/data-and-rules.md#本地目录构建)。

## 配置

在仓库根目录复制 [.env.example](.env.example) 为 `.env`（已被 Git 忽略），按需填写：

- 模型服务：`TW_MODEL_BASE_URL`、`TW_MODEL_API_KEY`、`TW_MODEL_NAME`，可选 `TW_MODEL_PROXY`；也可在“模型与评估”页面保存本机模型配置
- 本地视觉模型（可选）：`TW_VISION_BASE_URL`、`TW_VISION_API_KEY`、`TW_VISION_NAME`、`TW_VISION_PROXY`，只处理图片并生成待核对描述，严格模式跳过
- 运行时路径：`TW_DATABASE`、`TW_CATALOG`、`TW_TENDENCIES`、`TW_STATIC`、`TW_EVALUATION_DIR`
- 功能开关：`TW_FEATURE_*`，默认值见[产品需求文档](docs/prd.md#93-功能开关与扩展性)

未配置模型时其余功能照常使用。已生成的建议和调用记录保存在本机库，断网时仍可回看。已复核字段可批准为项目规则，对之后新建的任务生效，见 [ADR 0009](docs/adr/0009-project-rules-and-replay.md)。模型说明见 [ADR 0004](docs/adr/0004-model-assist.md)。

## 检查与测试

后端（需 Python 3.13 与 uv）：

```sh
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest
```

前端（需 Node.js 24 与 pnpm）：

```sh
pnpm --dir frontend lint
pnpm --dir frontend test
pnpm --dir frontend build
```

端到端：`TW_BASE_URL=http://127.0.0.1:5173 pnpm --dir frontend e2e` 使用本机 Chrome 验证，默认连接 8080 端口；指向独立测试实例，避免污染日常数据库。CI 使用合成数据并启动隔离的 Compose 服务。

后端接口改变时运行 `pnpm --dir frontend exec openapi-typescript http://127.0.0.1:8000/openapi.json -o src/schema.d.ts` 并检查生成差异，禁止手改生成文件。

需要本机 `materials/` 授权原件的脚本另见[数据与规则](docs/data-and-rules.md)与[评估协议](docs/evaluation.md)：`scripts.audit_materials`、`scripts.regress_full`、`scripts.evaluate_model`、`scripts.evaluate_reports` 等。原始材料及 `.local/` 下的派生数据不入库。

## 文档入口

- [路线图与当前任务](docs/roadmap.md)
- [产品需求文档](docs/prd.md)
- [使用说明](docs/user-guide.md)
- [系统架构](docs/architecture.md)
- [答辩演示脚本](docs/demo.md)
- [数据与规则](docs/data-and-rules.md)
- [评估协议](docs/evaluation.md)
- [报告级拓展](docs/report-extension.md)
- [发布制品与离线演练](docs/release.md)
- [决策记录](docs/adr/)
- [实验记录](docs/experiments/README.md)
- [协作与开发约定](CLAUDE.md)
- [提交与 Squash 合入规范](CONTRIBUTING.md)

## 数据边界

原始材料、标准全文、派生目录、业务倾向和生成结果只留本机 `.local/` 与 `materials/`，不进入 Git、CI、镜像、日志或公开 Release。密钥不回显、不进入导出。CI 只使用合成测试数据。
