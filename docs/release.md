# 发布制品与离线演练

M5 的交付方式是版本标签触发的自动构建和归档，见 [ADR 0011](adr/0011-release-artifacts.md)。制品只含代码、前端构建产物和运行时依赖，不含原始材料、目录快照、业务倾向、数据库或模型凭据。真实材料由本机只读挂载。

## 触发与制品

维护者在 `main` 打形如 `v1.0.0` 的版本标签并推送后，[发布工作流](../.github/workflows/release.yml)执行：

1. 校验标签格式和标签提交是否在 `main` 上。
2. 重复后端 Ruff、格式、pytest 和前端 lint、Vitest、构建检查，发布不跳过检查。
3. 构建镜像 `tiered-waterfall:<标签>`，导出为 `tiered-waterfall-<标签>-image.tar.gz`，生成 `SHA256SUMS`。
4. 以 `--network none` 启动镜像，在容器内确认不含 `materials/`、`.local/`、`.env`，没有模型配置变量，无法访问外网，合成样例可建任务、可导出，重启后仍可读取。
5. 创建 GitHub Release，上传压缩包和校验文件。发布说明只写聚合信息，不写材料明细。

标签推送和 Release 属于对外发布，打标签前先确认当前 `main` 的提交、材料检查记录和发布目的地。制品不包含任何受限内容，可直接交给评审人。

## 下载与本地启动

```sh
shasum -a 256 -c SHA256SUMS   # Linux 用 sha256sum -c
docker load -i tiered-waterfall-v1.0.0-image.tar.gz
docker run -d --name tw-demo -p 127.0.0.1:8080:8000 -v tw-demo-data:/data tiered-waterfall:v1.0.0
```

打开 http://127.0.0.1:8080/ ，首次打开首页为空态，点击“使用样例开始”会创建 12 条合成样例字段任务并进入演示引导。停止使用 `docker rm -f tw-demo`，删除数据卷用 `docker volume rm tw-demo-data`。

## 授权本机复核真实材料

规则库、标准目录和业务倾向只在有授权原件的机器上生成，不随制品发布。在仓库根目录按 [数据与规则](data-and-rules.md#本地目录构建)构建后，重新用本地镜像启动并只读挂载当前目录：

```sh
docker run -d --name tw-local -p 127.0.0.1:8080:8000 \
  -v "$PWD/.local/catalog.json:/app/.local/catalog.json:ro" \
  -v tw-local-data:/data tiered-waterfall:v1.0.0
```

字段工作台标题栏显示当前目录版本（如 `sl323-v4-<摘要>`）。目录内容只在本机和容器内，不在制品和 Release 中。模型服务配置通过本机 `.env`、环境变量或页面保存的本机库配置提供，制品默认不开启模型调用。

## 联网与断网两次演练

两次演练都从加载归档制品后的干净环境开始，使用独立卷，避免污染日常数据库：

```sh
# 联网演练：拉取归档、启动、校验镜像内容、合成流程与端到端用例
shasum -a 256 -c SHA256SUMS
docker load -i tiered-waterfall-v1.0.0-image.tar.gz
docker volume create tw-drill-online
docker run -d --name tw-drill-online -p 127.0.0.1:18098:8000 -v tw-drill-online:/data tiered-waterfall:v1.0.0
docker exec -i tw-drill-online /app/.venv/bin/python - --image-check < scripts/release_smoke.py
TW_BASE_URL=http://127.0.0.1:18098 pnpm --dir frontend e2e

# 断网演练：使用无外网路由的内部网络，确认服务只依赖本机资源
docker network create --internal tw-drill-offline
docker volume create tw-drill-offline
docker run -d --name tw-offline --network tw-drill-offline -v tw-drill-offline:/data \
  tiered-waterfall:v1.0.0
docker exec -i tw-offline /app/.venv/bin/python - --image-check --expect-offline < scripts/release_smoke.py
```

断网演练不使用端口映射，因为内部网络下端口转发不可达。冒烟脚本在容器内访问 `http://127.0.0.1:8000`，同时确认 `https://example.com` 不可达；除字段样例、导出和重新读取外，还会创建合成报告、上传结构化清单并检查报告导出与模型辅助状态。前端构建不引用外部字体、脚本或接口，联网演练中在浏览器开发者工具的网络面板确认除当前页面地址外没有其他请求来源、控制台无报错即可。人工复核在断网时同样保存在本机数据库卷，可用 `/api/tasks/{id}/rows/{row}/reviews` 后重新读取任务复查。

演练结束清理：`docker rm -f tw-drill-online tw-offline; docker volume rm tw-drill-online tw-drill-offline; docker network rm tw-drill-offline`。

## 本机演练记录

2026-12-27 在开发机（macOS、Docker 29.10.1、Chrome）用同一 `Dockerfile` 本地构建 `tiered-waterfall:draft`，按上述步骤演练：

- 导出归档 73 MB，`shasum -a 256 -c SHA256SUMS` 通过；删除本地镜像后 `docker load` 成功恢复。
- 联网演练：干净卷容器端口 18098，`release_smoke.py --image-check` 通过（2 行合成样例均为待复核、导出有效、重新读取一致）；`pnpm e2e` 5 项通过、1 项按设置跳过；演示引导页面只请求 `http://127.0.0.1:18098`，控制台 0 条错误。
- 断网演练：`--network none` 容器内 `--expect-offline` 通过，确认外网不可达且合成流程正常；`--internal` 网络容器同样通过，宿主机无法直接访问该网络容器端口（预期行为）。
- 未验证：GitHub 托管运行器上的真实标签触发流程，需打标签发布后确认。

### v1.0.0 发布记录（2026-12-27）

推送标签 `v1.0.0`（提交 `49c76b3`）后，发布工作流全部步骤成功：后端 Ruff、格式、pytest 与前端 lint、Vitest、构建通过；镜像归档、断网校验与 Release 发布完成。GitHub Release `v1.0.0` 含 `tiered-waterfall-v1.0.0-image.tar.gz`（77,374,237 字节）和 `SHA256SUMS`，Release API 返回的归档摘要与 `SHA256SUMS` 中的 `0d3d685c5067a297c86a2cc7d692ff1dabd12d33efdf631a81c6610c9b8c3bce` 一致。本机因当前网络到 GitHub 下载很慢，只通过 API 核对了摘要，未重新下载归档做第二次加载演练；制品的加载和断网冒烟已在工作流内完成。

### v1.1.0 发布记录（2026-12-31）

推送标签 `v1.1.0`（提交 `d5113b4`）后，发布工作流全部步骤成功：后端 Ruff、格式、pytest 与前端 lint、Vitest、构建通过；API 契约与生成类型同步校验通过；镜像归档、断网校验与 Release 发布完成。GitHub Release `v1.1.0` 含 `tiered-waterfall-v1.1.0-image.tar.gz`（100,403,358 字节，SHA-256 `44790f75f8d30258d2c8ae546cb2179780539a81e685fef5a77baf309caf1b6b`）和 `SHA256SUMS`，Release API 返回的归档摘要与校验文件一致。本版相对 v1.0.0 含产品化前端专题、报告级分类分级（M6）、拓展能力（M7.1–M7.8）、后端路由拆分与发布前全面审查修复（PR #55–#57）；发布前本机验证后端 pytest 162 项、前端 lint/Vitest 7 项/构建、隔离实例 Playwright 14 项通过、1 项按设置跳过（perf）。
