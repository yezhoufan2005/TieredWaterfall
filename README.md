# TieredWaterfall

水利数据自动分类分级演示系统。先用表及字段元数据识别业务术语，再给出业务分类和安全级别建议，保留证据供人工复核。

## 本机运行

在仓库根目录执行 `docker compose up -d --build --wait`，访问 http://127.0.0.1:8080/ 。若端口占用，将 `TW_PORT=18080` 放在命令前，并访问对应端口。首次构建需要网络。`docker compose down` 停止应用并保留数据库卷。

初次打开自动创建 12 条样例。根地址恢复最近一个任务；带 `?task=编号` 的链接打开指定任务。每次导入新建任务，复核记录保存在 SQLite，刷新后仍可查看。

**判定范围**：内置样例使用演示目录。普通上传使用本机安装的标准和业务术语规则；未安装时仅提供少量已核对的标准参考，界面显示“仅内置参考”。同名候选和最低参考都需要复核。未配置模型服务时不调用外部模型，结果不用于正式定级。

有授权原件时，在仓库根目录执行 `uv run --locked --group catalog python -m scripts.build_catalog`，然后启动或重启开发后端。导入新清单，确认右上角显示“本地标准库”。旧任务保留原来的目录。详见[本地目录构建与容器挂载](docs/data-and-rules.md#本地目录构建)。如需使用从人工结果归纳的业务倾向，再执行 `uv run --locked python -m scripts.derive_tendencies`，导入时勾选“启用业务倾向”，见 [ADR 0008](docs/adr/0008-business-tendencies.md)。实验结果的留存方式见[实验记录](docs/experiments/README.md)。

支持 UTF-8 CSV（1 MB）和 XLS、XLSX（5 MB，第一张工作表，表头在第一或第二行），每次最多 2,000 条记录。四列为表名、表描述、字段名、字段描述，描述值可空。Excel 发送到本机 API 预览，CSV 在浏览器预览，均只用这四列和来源行号创建任务。请只导入获准使用的材料。全量结果可导出 XLSX 或 CSV，筛选结果可导出 CSV。

## 开发与测试

使用 Python 3.13、uv、Node.js 24 和 pnpm 11.15.1。

### 本地热更新（推荐）

日常校验用一条命令同时启动后端热重载和前端 Vite HMR，不重建镜像：

```sh
uv sync --locked
pnpm --dir frontend install --frozen-lockfile
uv run --locked python -m scripts.dev
```

打开 http://127.0.0.1:5173/ 。修改 `backend/` 后后端自动重载，修改 `frontend/` 后页面热更新；数据库默认在 `.local/tasks.sqlite3`，与 Compose 的数据库卷相互独立。端口占用时可设置 `TW_API_PORT=18000 TW_WEB_PORT=15173` 或使用 `--api-port` / `--web-port`。按 `Ctrl-C` 同时停止前后端。

如更习惯容器，可用 `docker compose -f compose.yaml -f compose.dev.yaml up --build --wait`，后端挂载 `backend/` 开启重载，前端 Vite 开发服务器挂载 `frontend/` 监听 5173 端口；首次仍需构建基础镜像。

API 文档在 http://127.0.0.1:8000/docs 。后端接口改变时运行 `pnpm --dir frontend exec openapi-typescript http://127.0.0.1:8000/openapi.json -o src/schema.d.ts` 并检查生成差异，禁止手改生成文件。

本地检查：`pnpm --dir frontend lint`、`pnpm --dir frontend test`、`pnpm --dir frontend build`。构建包含 TypeScript 严格类型检查。

模型建议需要在仓库根目录建 `.env`（参照 [.env.example](.env.example)，已被 Git 忽略），填写 `TW_MODEL_BASE_URL`、`TW_MODEL_API_KEY`、`TW_MODEL_NAME`，重启后端。可选本地视觉模型通过 `TW_VISION_*` 配置，只处理图片并生成待核对描述，严格模式不调用。工作台“模型建议”可批量生成、设置外发模式和 token 预算、批量采纳审查通过的建议，详见 [ADR 0004](docs/adr/0004-model-assist.md)。未配置时其余功能照常使用。已生成的建议和调用记录保存在本机库，断网时仍可在详情中回看。已复核字段可批准为项目规则，对之后新建的任务生效，见 [ADR 0009](docs/adr/0009-project-rules-and-replay.md)。

工作台右上角“演示引导”用合成样例逐步讲解判定流程，适合答辩演示；底栏键盘图标或按 `?` 查看核对快捷键。

使用本机 Chrome 执行 `pnpm --dir frontend e2e`，默认连接 8080 端口，可通过 `TW_BASE_URL` 指定独立测试实例。测试会新建合成任务，避免指向日常数据库。CI 启动隔离的 Compose 服务并验证契约、复核持久化和下载。

## 开发入口

- [路线图与当前任务](docs/roadmap.md)
- [使用说明](docs/user-guide.md)
- [系统架构](docs/architecture.md)
- [答辩演示脚本](docs/demo.md)
- [发布制品与离线演练](docs/release.md)
- [协作与开发约定](CLAUDE.md)
- [提交与 Squash 合入规范](CONTRIBUTING.md)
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
uv run --locked python -m scripts.regress_full
```

前三项质量检查无需原始材料。后两项需要在本机 `materials/` 放置授权的原始工作簿，只读输入并输出聚合统计。`regress_full` 用临时库跑通 1,272 行建任务、重启恢复和导出，发现结果缺状态或计数不一致时以非零状态退出；加 `--baseline <上次输出>` 可列出各计数的变化。`python -m scripts.evaluate_model` 用开发集评估模型建议，会调用已配置的模型服务并消耗 token，方法和结果见[评估协议](docs/evaluation.md#模型建议开发集评估-v4)。原始材料及 `.local/` 下的派生数据不入库。通过 GitHub Actions 的检查和可运行版本发布分别在相应阶段接入，请见路线图。
