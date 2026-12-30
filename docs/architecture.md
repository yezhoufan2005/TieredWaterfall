# 系统架构

本文说明代码边界、数据流转、判定与存储结构、模型接入和验证方式。业务口径见[数据与规则](data-and-rules.md)、[评估协议](evaluation.md)和 [ADR](adr/)；操作步骤见[使用说明](user-guide.md)。

## 总体结构

单仓库、模块化后端和一个 Web 客户端，面向单人本机演示与离线答辩。前端和后端同源通过 API 通信，数据保存在本机 SQLite，原始材料和标准目录不进入镜像与 Git。

```mermaid
flowchart LR
  subgraph 浏览器
    UI[React 工作台<br/>导入预览 · 字段清单 · 详情 · 复核 · 模型面板 · 标准检索 · 演示引导 · 报告工作台]
  end
  subgraph 后端[FastAPI 后端]
    API[api.py<br/>HTTP 接口与请求校验]
    DOM[domain.py<br/>术语 · 候选 · 状态 · 复核重算]
    CAT[catalog.py<br/>内置参考 · 字段定位 · 规则匹配]
    STORE[store.py<br/>SQLite · 目录快照 · 乐观并发]
    RUN[runner.py<br/>后台批量 · 预算 · 取消]
    ASSIST[assist.py<br/>证据组装 · 模型建议与审查]
    REP[reporting.py<br/>报告级聚合 · 场景规则 · 证据链 · 导出模型]
    DOC[documents.py<br/>报告原文与结构化清单解析]
    RASSIST[report_assist.py<br/>报告证据组装 · 候选抽取与校验]
    VISION[vision.py<br/>可选本地视觉模型适配]
    LLM[llm.py<br/>OpenAI 兼容客户端]
    WB[workbooks.py<br/>Excel/CSV 解析与导出]
  end
  DB[(SQLite<br/>任务 · 记录 · 快照<br/>设置 · 运行 · 调用 · 规则<br/>报告 · 报告原文 · 报告建议)]
  CATFILE[本地目录文件<br/>.local/catalog.json]
  MODELSVC[模型服务<br/>DeepSeek-V4.1-Flash]

  UI -->|OpenAPI 类型客户端| API
  API --> DOM
  API --> STORE
  API --> RUN
  API --> WB
  API --> CAT
  API --> REP
  API --> DOC
  API --> RASSIST
  API --> VISION
  STORE --> DOM
  STORE --> CAT
  STORE --> REP
  STORE --> DOC
  STORE --> DB
  RUN --> ASSIST
  ASSIST --> DOM
  ASSIST --> LLM
  RASSIST --> ASSIST
  RASSIST --> REP
  REP --> DOC
  LLM --> MODELSVC
  API -.启动时读取.-> CATFILE
```

- 前端：React 19、TypeScript 严格模式、Vite 7、Ant Design 6、lucide-react 图标、openapi-fetch 客户端、PapaParse 解析 CSV。页面只通过 `src/api.ts` 调用生成的类型客户端。
- 后端：FastAPI、Pydantic 2、SQLAlchemy 2、Alembic、openpyxl/xlrd 处理工作簿。
- 存储：SQLite 默认 `.local/tasks.sqlite3`，容器内挂载 `/data` 卷。
- 离线边界：领域逻辑不依赖 HTTP、存储或模型 SDK；文件、存储和模型通过窄接口接入。
- 报告级规则位于 [reporting.py](../backend/app/reporting.py)，以字段级结果为输入，只做确定性聚合、场景修正和证据生成，不重复判定字段；报告结论按字段任务实时推导，字段或上下文变化后原报告复核失效。报告创建时冻结报告级项目规则快照，之后新增或停用规则不影响已建报告；`GET /api/reports/{id}/rule-diff` 只读比较冻结快照与当前活跃规则并按当前规则预评估，`POST /api/report-rules/preview` 只读评估候选规则对同演示/真实分区现有报告的命中与冲突，均不修改快照、复核历史或版本号；R6 多条规则冲突细分为“提级冲突”“转复核冲突”，说明规则标为“说明规则”。报告类型模板位于 [report_templates.py](../backend/app/report_templates.py)，只提供元数据、上下文、章节和表格缺失项提示，随报告冻结快照和版本，不替代规则、不自动补齐。报告原文解析位于 [documents.py](../backend/app/documents.py)，解析结果保留页码、章节、表格和来源位置，不保存原文件；后台解析队列位于 [report_parse.py](../backend/app/report_parse.py)，支持排队/解析中/已完成/失败/已中断状态、并发限制、超时和重试，服务重启时未完成任务标记为已中断；报告模型辅助位于 [report_assist.py](../backend/app/report_assist.py)，只从已解析内容抽取候选并校验引用，人工采纳后才写入元数据并由规则重新推导；可选本地视觉模型适配位于 [vision.py](../backend/app/vision.py)，仅对图片生成 `origin=视觉` 的待核对描述，严格模式在解析和外发阶段都跳过视觉内容

## 两阶段判定与状态

领域判定集中在 [backend/app/domain.py](../backend/app/domain.py) 的 `decide` 与 [backend/app/catalog.py](../backend/app/catalog.py) 的 `classify`。

```mermaid
flowchart TD
  IN[输入四列元数据<br/>表名 · 表描述 · 字段名 · 字段描述] --> ID{按表标识和字段标识<br/>定位 SL 323 标准字段}
  ID -->|本表定义| TERM[确认业务术语]
  ID -->|本表未定义，附录 B 有该字段标识| EQ[等价映射取首次定义]
  ID -->|无法定位| UNK[待确认<br/>术语未确认]
  EQ --> TERM
  EQ -->|附录 B 无此标识| UNK
  TERM --> NORM[规范化术语<br/>NFKC · 去空白 · 统一连接号]
  NORM --> RULES[匹配规则库]
  RULES -->|唯一非参考候选| MATCHED[已匹配]
  RULES -->|多个候选| REVIEW[待复核 · 多条规则]
  RULES -->|仅字段名同名召回| REVIEW2[待复核 · 同名候选]
  RULES -->|无条目| DERIVED{标准派生字段规则<br/>或项目规则 / 业务倾向}
  DERIVED -->|唯一命中| MATCHED
  DERIVED -->|无| REF{表级业务环节参考}
  REF -->|有| REVIEW3[待复核 · 仅标准参考]
  REF -->|无| REVIEW4[待复核 · 无适用规则]
```

- **业务术语**：SL 323 本表定义优先；本表未定义时按附录 B 字段索引取首次定义做等价映射；所在表不在标准目录时同样按字段索引映射。映射只确认术语，不改变第二阶段规则匹配。
- **状态**：待确认、待复核、已匹配、已复核。待复核原因由候选推导：无候选为“无适用规则”，仅同名召回为“同名候选”，全部为参考时为“仅标准参考”，其余为“多条规则”。
- **业务倾向**：从开发集人工结果按阈值聚合，默认不启用；启用时按目录版本校验，只在不与标准冲突时作为候选来源，排在规则库和标准派生规则之后。
- **项目扩展规则**：人工批准后存入本机扩展库，建任务时并入目录快照，优先级高于规则库，原候选仍列出备查；已建任务不受之后批准或停用影响。
- **模型建议**：不改变系统判定；只有人工采纳才写入复核历史，采纳记录带模型和提示版本。

状态与复核历史随行保存，修改术语会清空旧分类并重算；每行复核使用版本号做乐观并发控制，版本不符返回 409。

## 目录与证据

本地目录由 `scripts/build_catalog.py` 离线构建，不依赖网络、人工标签或模型：

1. 从 SL 323 可搜索版抽取 77 张表、712 个字段，按发布版扫描件逐项核对（名称、类型、单位、页码）。
2. 读取业务术语表（合并去重表 20,071 行、16,855 个规范化术语），统一一级类名和层级写法，低于 SL/T 864 表 A.1 最低参考的规则提级，扩展路径保留。
3. 合并 SL/T 864 表 A.1 的 172 条最低参考、定级要素、重要性情形，以及表级业务环节参考、标准派生字段规则和附录 B 字段索引。
4. 输出 `.local/catalog.json` 及带原件哈希、逐表异常、提级记录和扩展路径的快照；版本号由内容和输入哈希生成。

构建规则、差异处理和来源见[数据与规则](data-and-rules.md)，相关决定见 ADR 0002、0003、0005、0006、0007、0008、0010。

## 存储模型

Alembic 迁移位于 [backend/migrations/versions/](../backend/migrations/versions/)，启动时自动执行。

| 表 | 内容 | 迁移 |
|---|---|---|
| `tasks` | 任务编号、名称、目录快照摘要、创建时间 | 0001、0002 |
| `records` | 任务内每行记录：来源行号、版本号、字段元数据、术语、候选、状态、复核历史 | 0001 |
| `catalogs` | 按内容摘要去重的目录快照，任务仅引用摘要 | 0002 |
| `settings` | 模型外发模式、预算、并发等设置 | 0003 |
| `model_runs` | 批量运行状态、进度、token、外发模式、模型 | 0003 |
| `model_calls` | 每次模型调用的提示、返回、耗时和 token，只留本机 | 0003 |
| `suggestions` | 按任务和来源行号保存的建议与审查结果 | 0003 |
| `project_rules` | 人工批准的项目扩展规则，含停用记录，不删除 | 0004 |
| `reports` | 报告任务：名称、元数据、关联字段任务、规则快照、复核历史与版本号 | 0005 |
| `report_rules` | 人工批准的报告级项目规则，按演示/真实隔离，停用不删除 | 0006 |
| `report_documents` | 报告原文解析结果：文件名、格式、状态、章节（含文本/OCR/视觉来源）、表格与来源位置；不保存原文件 | 0007 |
| `report_parse_jobs` | 后台解析任务状态、尝试次数、结果文档引用和可重试标记；原文件只在内存保留 | 0009 |
| `report_suggestions` | 报告级模型建议：基于版本、指纹、候选、外发模式、token 与错误 | 0008 |
| `report_model_calls` | 报告级模型调用记录：文本模型和视觉模型的发送摘要、返回、模型、耗时和 token；不保存图片内容 | 0008 |

目录快照在任务创建时冻结，之后重建目录只影响新任务。模型建议与行的复核次数和术语绑定，行变更后旧建议失效。导入文件不落盘，导出在内存生成。

## HTTP 接口

接口契约由 FastAPI 生成，前端运行 `pnpm --dir frontend exec openapi-typescript http://127.0.0.1:8000/openapi.json -o src/schema.d.ts` 更新类型，禁止手改生成文件。

| 分组 | 接口 |
|---|---|
| 健康与预览 | `GET /api/health`、`GET /api/features`、`GET /api/catalog`、`GET /api/evaluation`、`POST /api/preview`、`GET /api/tendencies` |
| 任务与记录 | `POST /api/tasks`、`GET /api/tasks`、`GET /api/tasks/latest`、`GET /api/tasks/{id}`、`DELETE /api/tasks/{id}` |
| 复核与术语 | `POST /api/tasks/{id}/rows/{row}/reviews`、`POST /api/tasks/{id}/reviews/batch` |
| 项目规则 | `GET /api/rules`、`POST /api/tasks/{id}/rows/{row}/rules`、`POST /api/rules/{rule}/disable` |
| 模型建议 | `GET /api/model`、`PUT /api/model/settings`、`PUT /api/model/config`、`GET/POST/DELETE /api/tasks/{id}/model`、`GET /api/tasks/{id}/model/usage`、`POST /api/tasks/{id}/rows/{row}/adopt`、`POST /api/tasks/{id}/adopt`、`GET /api/tasks/{id}/rows/{row}/calls`、`GET /api/tasks/{id}/rows/{row}/outbound` |
| 导出 | `GET /api/tasks/{id}/export` |
| 报告级 | `POST /api/reports`、`GET /api/reports`、`GET /api/reports/{id}`、`DELETE /api/reports/{id}`、`PUT /api/reports/{id}/metadata`、`POST /api/reports/{id}/reviews`、`GET /api/reports/{id}/export`、`POST /api/reports/export` |
| 报告级项目规则 | `GET /api/report-rules`、`POST /api/report-rules`、`POST /api/report-rules/{id}/disable`、`POST /api/report-rules/preview`（影响预评估，不写入） |
| 规则版本差异 | `GET /api/reports/{id}/rule-diff`（冻结快照与当前活跃规则差异及预评估，不修改报告） |
| 报告模板 | `GET /api/report-templates`（模板目录）；`POST /api/reports` 可传 `templateId` 冻结模板快照 |
| 报告文档 | `POST /api/reports/{id}/documents`（PDF、DOCX、HTML、JSON、CSV、XLSX、PNG/JPG；OCR 为可选回调；`background=true` 返回 202 排队）；`GET /api/reports/{id}/parse-jobs`；`POST /api/reports/{id}/parse-jobs/{job_id}/retry` |
| 报告模型辅助 | `GET/POST /api/reports/{id}/model`、`GET /api/reports/{id}/model/outbound`、`GET /api/reports/{id}/model/calls`、`POST /api/reports/{id}/model/adopt` |

`GET /` 在设置静态目录时提供前端构建产物，非 `/api` 路径回落静态资源。

## 模型接入

模型调用链位于 [assist.py](../backend/app/assist.py)、[runner.py](../backend/app/runner.py) 和 [llm.py](../backend/app/llm.py)：

```mermaid
sequenceDiagram
  participant 工作台
  participant Runner
  participant Suggest as assist.suggest
  participant 模型 as 模型服务
  participant Store

  工作台->>Runner: POST /api/tasks/{id}/model
  Runner->>Store: 创建运行记录，筛选待确认/待复核行
  Runner-->>工作台: 立即返回运行状态
  loop 并发逐行
    Runner->>Runner: 检查预算开关和剩余量
    Runner->>Suggest: 组装证据（按外发模式）
    Suggest->>模型: 生成建议（提示 assist-v6）
    模型-->>Suggest: 结构化 JSON
    Suggest->>Suggest: 程序校验路径、级别和证据引用
    Suggest->>模型: 审查建议（可修订一轮）
    模型-->>Suggest: 通过 / 修订 / 人工复核
    Suggest-->>Runner: 建议与审查结果
    Runner->>Store: 写调用记录、建议、运行进度
  end
  Runner->>Store: 保存完成、取消、中断或预算用尽状态
```

- 外发模式：宽松（默认）发送输入的表描述、字段描述、同表已确认字段、标准摘录和规则术语；严格不发送输入描述和任务名称，只处理 SL 323 可定位字段，跳过人工改过术语的行。规则在 `STRICT_RULES` 中。
- 程序约束：路径必须原样出自规则库或标准参考，级别不低于最低参考，证据编号必须存在；违反时带错误重做一轮，仍不合格记为失败。缺少降级依据时取规则库同路径常用级别。
- 预算按 token 计，单日按本机自然日；开启后任一项用尽即停止发起新调用。
- 断网、鉴权失败与字段无关，整批标为“已中断”，已写库的建议保留，重新发起时跳过仍有效的行。
- 密钥从环境变量、本机 `.env` 或页面保存的本机库模型配置读取，不进入日志或导出。

外发契约、审查和采纳规则见 ADR 0004；提示版本常量在 `backend/app/suggestions.py` 的 `PROMPT_VERSION`。

## 前端结构

| 文件 | 职责 |
|---|---|
| `frontend/src/main.tsx` | 入口与路由挂载 |
| `frontend/src/app/` | 应用外壳（左侧导航、路径栏）、命令面板、功能开关、路由与旧链接重定向 |
| `frontend/src/pages/` | 页面：首页、字段任务列表、字段工作台、标准与规则、模型与评估 |
| `frontend/src/Details.tsx` | 字段详情：术语与来源、标准原表条目、分类候选与状态、复核记录、批准项目规则入口 |
| `frontend/src/Batch.tsx` | 字段工作台多选批量操作栏（批量采纳、批量复核、导出所选） |
| `frontend/src/Dialogs.tsx` | 导入预览、人工复核与术语修正、批准与停用项目规则、标准与规则检索、覆盖提示 |
| `frontend/src/Model.tsx` | 模型批量运行、设置、批量采纳、单条采纳、外发证据预览与调用记录回看 |
| `frontend/src/Guide.tsx` | 6 步合成样例演示引导，说明由当前行判定结果生成 |
| `frontend/src/reports/` | 报告工作台拆分：对话框、详情面板、报告规则、模型辅助和报告演示引导 |
| `frontend/src/evaluation.tsx` | 本地评估摘要卡片与模型评估中心摘要面板，只读展示指标摘要 |
| `frontend/src/ui.tsx`、`dialog.tsx` | 公共界面组件与对话框封装 |
| `frontend/src/search.ts` | 字段清单检索与筛选匹配 |
| `frontend/src/api.ts` | OpenAPI 类型客户端封装，类型来自 `schema.d.ts` |
| `frontend/src/csv.ts` | CSV 解析与导出 |
| `frontend/src/samples.ts` | 12 条合成样例字段与样例报告 |
| `frontend/src/style.css` | 响应式布局，覆盖投影、桌面与 390 px 窄屏 |

界面以投影和桌面为主（1366×768、1440×900），窄屏保障核心结果可查。筛选、搜索、页码、选中行和演示步骤写入 URL 查询参数，刷新或从历史任务返回时恢复。表格每页 100 行，列表内可横向滚动，页面整体不横向溢出。状态使用文字和颜色双重表达，字段代码使用等宽字体。

## 脚本与评估

离线脚本与运行时分离，默认只写本机 `.local/`：

| 脚本 | 职责 |
|---|---|
| `scripts/build_catalog.py` | 构建本地目录与快照 |
| `scripts/derive_tendencies.py` | 从开发集推导业务倾向 |
| `scripts/audit_materials.py` | 审查原始工作簿一致性与冲突 |
| `scripts/freeze_evaluation_split.py` | 生成并校验开发集切分清单 |
| `scripts/evaluate_model.py` | 模型建议与规则流程评估，缓存、评分、冻结记录 |
| `scripts/ablate_development.py` | 开发集逐级对照，只读缓存 |
| `scripts/diagnose_development.py` | 开发集逐行去向聚合诊断 |
| `scripts/regress_full.py` | 全量流程、恢复和导出回归 |
| `scripts/export_experiments.py` | 汇总 `docs/experiments/runs.csv` |
| `scripts/release_smoke.py` | 发布镜像内容检查与离线冒烟 |
| `scripts/evaluate_reports.py` | 报告级基准、模板、人工核对子集与公开结构评估 |
| `scripts/sync_report_subset.py` | 从本机库同步已复核的报告子集供评估 |
| `scripts/dev.py` | 本地开发一条命令启动 uvicorn 与 Vite |

评估协议要求先在开发集调参、冻结后再对内部留出集评分；留出集 v2 后只作回归对照。推断与标签读取隔离，报告和缓存留在本机，公开仓库只保留聚合结果 `runs.csv`。指标与各轮结果见[评估文档](evaluation.md)。

## 构建、运行与验证

- 镜像：`Dockerfile` 分两阶段，Node 构建前端，Python 运行后端；运行用户 UID 10001，不含原始材料、目录、数据库或 `.env`。
- 本地：`docker compose up -d --build --wait` 运行构建后的镜像；开发时用 `uv run --locked python -m scripts.dev` 一条命令启动 uvicorn 热重载和 Vite HMR，或用 `compose.dev.yaml` 在容器内热更新。
- 检查：后端 `ruff check`、`ruff format --check`、`pytest`；前端 `pnpm lint`、`pnpm test`、`pnpm build`（含类型检查）。
- 端到端：Playwright 在隔离 Compose 实例上验证导入、复核持久化、术语修正失效重算、分页与键盘、演示引导、模型设置与预览、项目规则批准与停用、导出下载；性能用例设置 `TW_PERF=1` 时运行。
- CI：`.github/workflows/ci.yml` 在每次推送和 PR 运行 PR 标题校验、后端检查、前端检查、Compose 启动、契约同步和 E2E，只使用合成数据。
- 发布：推送版本标签触发 `.github/workflows/release.yml`，复跑检查并归档离线镜像，详见[发布与离线演练](release.md)。

## 关键约束

- 领域规则不依赖 HTTP、页面、存储或模型；模型和规则替换不改变工作台接口。
- 不猜测补精度、规模、分类或级别；证据不足进入待确认或待复核。
- 保留证据及来源版本；人工标签仅用于评估或经批准的策展，不作为推断输入。
- 原始材料和派生敏感内容只留在本机，不进入 Git、CI 镜像、日志或公开 Release。
