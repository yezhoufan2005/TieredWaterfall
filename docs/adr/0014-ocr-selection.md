# ADR 0014：本机 OCR 候选评估与默认解析边界

- 状态：已确认
- 日期：2026-12-29

## 背景

M7.1 已在 `documents.py` 建立 `OcrEngine` 可选回调，图片和扫描 PDF 无文本页可以接入 OCR，但还需要确认默认采用哪条本地 OCR 路线。M7.2 按 [ADR 0013](0013-multimodal-ocr-and-evaluation.md) 的边界，在本机公开报告样本上比较 Tesseract、PaddleOCR、Docling 和 MinerU，只记录聚合结构、耗时和资源；样本正文、图片和解析结果留在本机 `.local/`，不进入 Git 或 CI。

## 测试方法

- 样本：本机 `materials/reports/` 的 4 份公开报告，分别取第 1 页（3 份 PDF 以 `pdftoppm` 渲染为 150 DPI PNG，汛情简报使用原 JPG），共 4 张页面图像
- 环境：Apple M2、macOS 27.0.1 arm64，独立 Python 3.12 虚拟环境，模型首次下载后本地运行
- 候选版本：
  - Tesseract 5.5.6 + `tessdata_fast` `chi_sim`/`osd` + pytesseract 0.3.13
  - PaddleOCR 3.8.0 + PaddlePaddle 3.3.1，`PP-OCRv6_medium_det`/`PP-OCRv6_medium_rec`
  - Docling 2.159.2：默认 `rapidocr` 后端在当前 PyTorch 环境加载旧权重失败；改用 `tesserocr` 2.13.0（Tesseract 中文）跑通，另测试 `ocrmac` 1.0.1 输出中文乱码
  - MinerU 4.5.6 `flash` 档本地服务
- 指标：非空白字符数、行数、标题行数、Markdown 表格行数、总耗时、进程峰值 RSS；没有人工真值，不计算准确率

## 结果

4 份样本第 1 页聚合结果：

| 工具 | 4 页总耗时 | 峰值内存 | 识别字符 | 行数 | 标题 | 表格行 | 观察与许可证 |
|---|---:|---:|---:|---:|---:|---:|---|
| Tesseract + chi_sim | 2.19 s | 150 MB | 839 | 66 | 2 | 0 | 最快、内存最低，中文文本可作初筛；无表格结构；Apache 2.0 |
| PaddleOCR 3.8.0 | 108.76 s（含初始化 2.5 s） | 6.09 GB | 894 | 72 | 1 | 0 | 文本与置信度较好，但 CPU 内存和耗时为四者最高；Apache 2.0 |
| Docling + tesserocr | 47.70 s（四次调用累计） | 1.67 GB | 599 | 38 | 4 | 0 | 保留版面标题，中文 OCR 质量一般；`ocrmac` 乱码，默认 `rapidocr` 失败；MIT |
| MinerU 4.5.6 flash | 162.85 s（四次调用累计） | 客户端 66 MB；本地服务常驻约 0.3 GB | 1329 | 74 | 4 | 0 | 文本和标题覆盖最多，但最慢且需要常驻服务；MinerU Open Source License（Apache 2.0 加附加条款） |

补充表格样本（陕西公报第 4 页）观测：

- Docling `tesserocr` 产出 8 行 Markdown 表格、2 个标题，单页耗时 20.35 s、峰值 1.67 GB
- MinerU `flash` 产出 8 行 Markdown 表格、2 个标题，输出结构可用
- Tesseract 单页 2.26 s、峰值 164 MB，识别 1440 字/107 行，但没有表格结构
- PaddleOCR 单页 93.33 s，识别 1528 字/169 行，平均置信度 0.991，但没有表格结构

说明：上述计数只反映结构化输出规模，不代表 OCR 准确率；第 1 页样本没有表格，表格能力只在补充页观察，尚未做单元格准确率评估。MinerU 安装包许可证字段为 `LicenseRef-MinerU-Open-Source-License`，LICENSE 正文为 Apache 2.0 加商业门槛和在线服务署名等附加条款，与方案的 AGPL 判断需以实际发布版本为准。

## 决策

- **默认可选 OCR 采用 Tesseract 5.5.6 + chi_sim**：通过现有 `OcrEngine` 回调接入，只在用户明确启用时运行；不进入默认依赖、主镜像、CI 或离线发布制品。Tesseract 速度、内存和许可最适合作为最小离线后备，先提供文本证据，不承担复杂表格结构
- **PaddleOCR 保留为可选高精度 profile**：中文文字和置信度有优势，但 4 页 109 s、峰值约 6 GB，不适合默认演示；后续如需更高中文识别质量，再评估轻量模型和 GPU/离线部署
- **Docling 保留为可选版面/表格 profile**：版面标题和表格结构值得继续评估，但当前样本上 `tesserocr` 中文文本少于 Tesseract，`ocrmac` 乱码，默认 `rapidocr` 在当前环境无法加载；不作为默认依赖，后续单独验证表格准确率和模型下载
- **MinerU 只在独立 profile/容器中评估**：结构覆盖最好但耗时最高、依赖最重且许可证有附加条款；不默认打包，若后续采用需先复核许可证义务
- 所有 OCR 结果继续只作为章节、表格、页码和来源证据，不直接判定级别；低文本量、识别失败、引擎不可用和未配置 OCR 都保留明确“需人工补录”或“解析失败”状态，人工核对后再进入复核或模型候选
- 严格外发模式不发送原图、扫描页图像或 OCR 自由文本；OCR 引擎、页码、问题和解析方式继续保留在 `ReportDocument`

## 影响

- 默认依赖、Docker 镜像、CI 和 `uv.lock` 不变；Tesseract 作为可选系统依赖，由部署者按需安装并核验 `chi_sim`/`osd` 语言包
- `scripts/evaluate_reports.py` 的公开结构评估继续运行文本层解析；OCR 指标只保留在本机 `.local/ocr-poc/`
- M7.3 的人工核对子集与评估扩展继续进行；后续 M7.5 长文档后台解析和 M7.6 视觉模型候选抽取沿用本ADR的本地可选边界
- 本机样本比较方法、原始输出和聚合结果只留在 `.local/ocr-poc/`，不提交样本正文或图片
