"""HTTP 接口：导入预览、任务、人工复核、项目扩展规则、模型建议与采纳、导出

只做请求校验和调用编排，判定在 catalog 与 domain，持久化在 store，模型调用在 runner。
任务创建时绑定当前目录快照，之后的判定和复核都使用该快照
"""

import io
import json
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from struct import error as StructError
from typing import Annotated, Any, Literal
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile, ZipInfo

from fastapi import FastAPI, HTTPException, Query, Response, UploadFile
from fastapi.staticfiles import StaticFiles
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from starlette.exceptions import HTTPException as StarletteHTTPException
from xlrd import XLRDError
from xlrd.compdoc import CompDocError

from .assist import STRICT_RULES, Skip, allowed_paths
from .assist import preview as outbound
from .catalog import CATALOG, REFERENCES
from .documents import (
    MAX_DOCUMENT_BYTES,
    SUFFIX_KIND,
    OcrEngine,
    ParseJob,
    VisionEngine,
    parse_document,
)
from .domain import (
    CELL_TEXT,
    Candidate,
    Catalog,
    Metadata,
    ProjectRule,
    RecordRow,
    Required,
    ReviewRequest,
    Tendencies,
    term_key,
    with_project_rules,
    with_tendencies,
)
from .llm import ModelConfig, ServiceError, load_config
from .report_assist import (
    PROMPT_VERSION as REPORT_PROMPT_VERSION,
)
from .report_assist import (
    REPORT_STRICT_RULES,
    ReportAdoptRequest,
    ReportCallRecord,
    ReportModelState,
    adopt_candidate,
    report_evidence,
    suggest_report,
)
from .report_parse import ParseQueue
from .report_templates import REPORT_TEMPLATES, find_template
from .reporting import (
    Report,
    ReportMetadata,
    ReportMetadataRequest,
    ReportReviewRequest,
    ReportRule,
    ReportRuleDisableRequest,
    ReportRuleRequest,
    ReportSummary,
    ReportTemplate,
    RuleDiffState,
    RuleImpact,
    RuleImpactReport,
    RulePreview,
    conclude,
    diff_report_rules,
    report_fingerprint,
    rule_conflicts,
    rule_matches_report,
)
from .runner import Runner, budget_left, current, start_of_day
from .store import CallRecord, Conflict, RunState, Store, Task, TaskSummary
from .suggestions import PROMPT_VERSION, ModelSettings
from .vision import load_vision, vision_for
from .workbooks import (
    MAX_BYTES,
    MAX_ROWS,
    Preview,
    export_excel,
    export_report_excel,
    preview_excel,
)


class TaskRequest(BaseModel):
    name: Required
    fields: list[Metadata] = Field(min_length=1, max_length=MAX_ROWS)
    demo: bool = Field(default=False, strict=True)
    # 业务倾向由人工结果推导，带主观性，默认不启用，见 ADR 0008
    tendencies: bool = Field(default=False, strict=True)


class ReportRequest(BaseModel):
    """创建报告任务。可直接给字段清单，或引用已有字段任务"""

    model_config = ConfigDict(extra="forbid")
    name: Required
    metadata: ReportMetadata
    fields: list[Metadata] | None = Field(default=None, min_length=1, max_length=MAX_ROWS)
    taskId: int | None = Field(default=None, gt=0)
    templateId: str | None = Field(default=None, max_length=64)
    demo: bool = Field(default=False, strict=True)
    tendencies: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def one_source(self) -> "ReportRequest":
        if (self.fields is None) == (self.taskId is None):
            raise ValueError("fields 与 taskId 需且只能提供一个")
        return self


class TendencyStatus(BaseModel):
    available: bool
    version: str = ""
    fields: int = 0
    terms: int = 0
    grades: int = 0
    # 未加载的原因，如未推导或与当前目录版本不符
    issue: str = ""


class ModelStatus(BaseModel):
    configured: bool
    model: str
    host: str
    # 完整服务地址与代理供页面编辑，不含密钥
    baseUrl: str = ""
    proxy: str = ""
    promptVersion: str
    settings: ModelSettings
    usedToday: int
    # 单日起算时刻，按本机时区的自然日
    dayStart: str
    strictRules: list[str]


class ModelConfigRequest(BaseModel):
    """模型服务配置。保存到本机库并对后续调用生效；密钥不回显，留空表示沿用已保存密钥"""

    model_config = ConfigDict(extra="forbid")
    baseUrl: Required
    model: Required
    apiKey: str = Field(default="", max_length=500)
    proxy: str = Field(default="", max_length=500)


class Features(BaseModel):
    """前端功能开关。只控制入口和展示，不改变已有数据、规则结论和导出格式"""

    batchProcessing: bool
    evaluationCenter: bool
    reportBatchCreate: bool
    advancedAnalytics: bool
    darkMode: bool
    commandPalette: bool
    demoMode: bool


def env_file_values(path: Path = Path(".env")) -> dict[str, str]:
    """读取仓库根目录 .env 的键值，供环境变量未设置时回退"""
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and not key.lstrip().startswith("#"):
            values[key.strip()] = value.strip()
    return values


def load_features() -> Features:
    """环境变量优先，其次读取 .env；空值、0、false、off、no 均视为关闭"""
    defaults = {
        "TW_FEATURE_BATCH_PROCESSING": ("batchProcessing", True),
        "TW_FEATURE_EVALUATION_CENTER": ("evaluationCenter", True),
        "TW_FEATURE_REPORT_BATCH_CREATE": ("reportBatchCreate", False),
        "TW_FEATURE_ADVANCED_ANALYTICS": ("advancedAnalytics", False),
        "TW_FEATURE_DARK_MODE": ("darkMode", False),
        "TW_FEATURE_COMMAND_PALETTE": ("commandPalette", False),
        "TW_FEATURE_DEMO_MODE": ("demoMode", True),
    }
    file_values = env_file_values()
    values = {}
    for name, (field, default) in defaults.items():
        raw = os.environ.get(name)
        if raw is None:
            raw = file_values.get(name)
        values[field] = (
            default if raw is None else raw.strip().lower() not in {"", "0", "false", "off", "no"}
        )
    return Features(**values)


def safe_filename(raw: str | None) -> str:
    """上传文件名只保留路径末段并去掉控制字符，避免写入工作表时触发非法字符错误"""
    name = Path(raw or "未命名").name[:256]
    cleaned = "".join(ch for ch in name if ch >= " " and ch not in "\x7f\ufffe\uffff")
    return cleaned.strip() or "未命名"


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rows: list[int] | None = Field(default=None, max_length=MAX_ROWS)
    retry: bool = False


class AdoptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=0)
    reason: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=500, pattern=CELL_TEXT),
    ]


class BatchAdopt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rows: list[int] = Field(min_length=1, max_length=MAX_ROWS)
    reason: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=500, pattern=CELL_TEXT),
    ]


Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500, pattern=CELL_TEXT)
]


class ApproveRequest(BaseModel):
    """从已复核字段批准项目规则。批准人和依据必须由人填写，模型建议不能自行入库"""

    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=0)
    scope: Text
    reason: Text
    approver: Required


class DisableRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    by: Required
    reason: Text


class BatchResult(BaseModel):
    adopted: list[RecordRow]
    skipped: dict[int, str]


class BatchReviewRequest(BaseModel):
    """批量复核统一选定分类路径和级别，仅对候选唯一且一致的行生效"""

    model_config = ConfigDict(extra="forbid")
    rows: list[int] = Field(min_length=1, max_length=MAX_ROWS)
    path: Text
    grade: int = Field(ge=1, le=5, strict=True)
    reason: Text


class BatchReviewResult(BaseModel):
    reviewed: list[RecordRow]
    skipped: dict[int, str]


class BatchReportExport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[int] = Field(min_length=1, max_length=100)


class EvaluationBenchmark(BaseModel):
    cases: int = 0
    metrics: dict[str, dict[str, Any]] = Field(default_factory=dict)
    ablations: dict[str, dict[str, dict[str, Any]]] = Field(default_factory=dict)


class EvaluationTemplates(BaseModel):
    metrics: dict[str, dict[str, Any]] = Field(default_factory=dict)


class EvaluationManual(BaseModel):
    available: bool = False
    summary: dict[str, Any] = Field(default_factory=dict)


class EvaluationPublic(BaseModel):
    available: bool = False
    summary: dict[str, Any] = Field(default_factory=dict)


class EvaluationRun(BaseModel):
    time: str
    benchmark: EvaluationBenchmark | None = None
    templates: EvaluationTemplates | None = None
    manual: EvaluationManual | None = None
    public: EvaluationPublic | None = None


class EvaluationState(BaseModel):
    available: bool
    latest: EvaluationRun | None = None
    runs: list[EvaluationRun] = Field(default_factory=list)


def load_evaluation(folder: Path, limit: int = 5) -> EvaluationState:
    """读取本地评估脚本摘要，只保留指标和运行时间，不暴露原始材料与案例明细"""
    if not folder.is_dir():
        return EvaluationState(available=False)
    runs: list[EvaluationRun] = []
    for path in folder.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or not isinstance(data.get("benchmark"), dict):
            continue
        benchmark = data["benchmark"]
        metrics = benchmark.get("metrics")
        ablations = benchmark.get("ablations")
        if not isinstance(metrics, dict):
            continue
        try:
            runs.append(
                EvaluationRun(
                    time=str(data.get("time", "")),
                    benchmark=EvaluationBenchmark(
                        cases=int(benchmark.get("cases", 0)),
                        metrics={
                            key: metric
                            for key, metric in metrics.items()
                            if isinstance(metric, dict)
                        },
                        ablations={
                            name: {
                                key: metric
                                for key, metric in (value.get("metrics", value)).items()
                                if isinstance(metric, dict)
                            }
                            for name, value in (ablations or {}).items()
                            if isinstance(value, dict)
                        },
                    ),
                    templates=(
                        EvaluationTemplates(metrics=data["templates"].get("metrics") or {})
                        if isinstance(data.get("templates"), dict)
                        else None
                    ),
                    manual=(
                        EvaluationManual(
                            available=bool(data["manual"].get("available", False)),
                            summary=data["manual"].get("summary") or {},
                        )
                        if isinstance(data.get("manual"), dict)
                        else None
                    ),
                    public=(
                        EvaluationPublic(
                            available=bool(data["public"].get("available", False)),
                            summary=data["public"].get("summary") or {},
                        )
                        if isinstance(data.get("public"), dict)
                        else None
                    ),
                )
            )
        except (TypeError, ValueError):
            continue
    runs.sort(key=lambda item: item.time, reverse=True)
    return EvaluationState(
        available=bool(runs),
        latest=runs[0] if runs else None,
        runs=runs[:limit],
    )


class SPAStaticFiles(StaticFiles):
    """前端使用路径路由，构建产物中不存在的页面路径回落到 index.html"""

    async def get_response(self, path: str, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            # 带扩展名的资源缺失仍返回 404，避免把脚本或图片错误地返回成 HTML
            if exc.status_code == 404 and "." not in path.rsplit("/", 1)[-1]:
                return await super().get_response("index.html", scope)
            raise


def load_tendencies(path: Path | None, catalog: Catalog) -> tuple[Tendencies | None, str]:
    if path is None or not path.is_file():
        return None, "未推导业务倾向"
    tendencies = Tendencies.model_validate_json(path.read_bytes())
    if tendencies.baseCatalog != catalog.version:
        return None, f"业务倾向基于目录 {tendencies.baseCatalog}，与当前目录不符，需重新推导"
    return tendencies, ""


def create_app(
    database: Path,
    catalog_path: Path | None = None,
    model: bool = True,
    tendencies_path: Path | None = None,
    ocr: OcrEngine | None = None,
    vision: VisionEngine | None = None,
    parse_timeout: int = 120,
    parse_workers: int = 2,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.catalog = (
            Catalog.model_validate_json(catalog_path.read_bytes()) if catalog_path else REFERENCES
        )
        app.state.tendencies, app.state.tendency_issue = load_tendencies(
            tendencies_path, app.state.catalog
        )
        app.state.store = Store(database)
        saved = app.state.store.model_config()
        stored_config = (
            ModelConfig(
                base_url=saved["baseUrl"],
                api_key=saved["apiKey"],
                model=saved["model"],
                proxy=saved.get("proxy", ""),
            )
            if saved
            else None
        )
        app.state.runner = Runner(
            app.state.store, stored_config or (load_config() if model else None)
        )
        vision_engine = vision if vision is not None else (load_vision() if model else None)
        app.state.vision = vision_engine
        app.state.parse_queue = ParseQueue(
            app.state.store,
            ocr,
            vision=vision_engine,
            max_workers=parse_workers,
            timeout_seconds=parse_timeout,
        )
        try:
            yield
        finally:
            app.state.parse_queue.shutdown()
            app.state.store.engine.dispose()

    app = FastAPI(title="TieredWaterfall", lifespan=lifespan)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/features")
    def features() -> Features:
        return load_features()

    @app.get("/api/catalog")
    def catalog() -> Catalog:
        """当前内置或本地标准目录，供标准与规则中心和首页展示使用"""
        return app.state.catalog

    @app.get("/api/evaluation")
    def evaluation() -> EvaluationState:
        """本地评估脚本输出的摘要，供模型与评估中心和首页展示使用"""
        folder = Path(os.environ.get("TW_EVALUATION_DIR", ".local/evaluation/reports"))
        return load_evaluation(folder)

    @app.post("/api/preview")
    def preview(file: UploadFile) -> Preview:
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in {".xls", ".xlsx"}:
            raise HTTPException(415, "仅支持 XLS 和 XLSX")
        content = file.file.read(MAX_BYTES + 1)
        if len(content) > MAX_BYTES:
            raise HTTPException(413, "文件超过 5 MB")
        try:
            return preview_excel(content, suffix)
        except (
            InvalidFileException,
            XLRDError,
            CompDocError,
            BadZipFile,
            KeyError,
            IndexError,
            StructError,
            ParseError,
            OSError,
            RuntimeError,
        ) as exc:
            raise HTTPException(422, "工作簿损坏、加密或格式不正确") from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/tendencies")
    def tendency_status() -> TendencyStatus:
        tendencies = app.state.tendencies
        if tendencies is None:
            return TendencyStatus(available=False, issue=app.state.tendency_issue)
        return TendencyStatus(
            available=True,
            version=tendencies.version,
            fields=len(tendencies.fields),
            terms=len(tendencies.terms),
            grades=len(tendencies.grades),
        )

    @app.post("/api/tasks", status_code=201)
    def create_task(request: TaskRequest) -> Task:
        catalog = CATALOG if request.demo else app.state.catalog
        if request.tendencies:
            if request.demo or app.state.tendencies is None:
                raise HTTPException(422, app.state.tendency_issue or "演示样例不使用业务倾向")
            catalog = with_tendencies(catalog, app.state.tendencies)
        # 生效的项目规则并入快照，之后批准或停用不影响已建任务
        catalog = with_project_rules(catalog, *app.state.store.active_rules(request.demo))
        try:
            return app.state.store.create(request.name, request.fields, catalog)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/tasks")
    def list_tasks(limit: Annotated[int, Query(ge=1, le=100)] = 20) -> list[TaskSummary]:
        return app.state.store.list(limit)

    @app.get("/api/tasks/latest")
    def latest() -> Task | None:
        return app.state.store.get()

    @app.get("/api/tasks/{task_id}")
    def get_task(task_id: int) -> Task:
        task = app.state.store.get(task_id)
        if task is None:
            raise HTTPException(404, "任务不存在")
        return task

    @app.delete("/api/tasks/{task_id}", status_code=204)
    def delete_task(task_id: int) -> None:
        if app.state.runner.is_active(task_id):
            raise HTTPException(409, "该字段任务有模型批次运行中，请先停止")
        try:
            app.state.store.delete(task_id)
        except LookupError as exc:
            raise HTTPException(404, "任务不存在") from exc
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/reports", status_code=201)
    def create_report(request: ReportRequest) -> Report:
        # 先校验模板与分区，避免字段任务已落库后报告创建失败留下孤儿任务
        if (
            request.templateId is not None
            and find_template(request.templateId, request.metadata.reportType) is None
        ):
            raise HTTPException(422, "报告类型模板不存在")
        if request.fields is not None:
            task = create_task(
                TaskRequest(
                    name=f"{request.name} · 字段",
                    fields=request.fields,
                    demo=request.demo,
                    tendencies=request.tendencies,
                )
            )
            task_id = task.id
        else:
            task = app.state.store.get(request.taskId)
            if task is None:
                raise HTTPException(404, "字段任务不存在")
            if (task.catalog.base == CATALOG.version) != request.demo:
                raise HTTPException(422, "字段任务与报告任务的目录分区不一致")
            task_id = task.id
        try:
            return app.state.store.create_report(
                request.name, request.metadata, task_id, request.demo, request.templateId
            )
        except LookupError as exc:
            raise HTTPException(404, "字段任务不存在") from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/report-templates")
    def list_report_templates() -> list[ReportTemplate]:
        return list(REPORT_TEMPLATES)

    @app.get("/api/reports")
    def list_reports(limit: Annotated[int, Query(ge=1, le=100)] = 20) -> list[ReportSummary]:
        return app.state.store.list_reports(limit)

    @app.get("/api/reports/{report_id}")
    def get_report(report_id: int) -> Report:
        report = app.state.store.get_report(report_id)
        if report is None:
            raise HTTPException(404, "报告不存在")
        return report

    @app.delete("/api/reports/{report_id}", status_code=204)
    def delete_report(report_id: int) -> None:
        try:
            app.state.store.delete_report(report_id)
        except LookupError as exc:
            raise HTTPException(404, "报告不存在") from exc

    def report_rule_diff_state(report_id: int) -> RuleDiffState:
        report = get_report(report_id)
        task = app.state.store.get(report.taskId)
        if task is None:
            raise HTTPException(404, "字段任务不存在")
        current_rules, revision = app.state.store.active_report_rules(report.demo)
        diff = diff_report_rules(
            report.rules,
            current_rules,
            report.rulesVersion,
            f"report-v1+r{revision}",
        )
        preview_conclusion = conclude(
            report.metadata, task.rows, task.id, current_rules, report.documents
        )
        preview = RulePreview(
            grade=preview_conclusion.grade,
            status=preview_conclusion.status,
            path=preview_conclusion.path,
            changedGrade=preview_conclusion.grade != report.conclusion.grade,
            changedStatus=preview_conclusion.status != report.conclusion.status,
        )
        return RuleDiffState(diff=diff, preview=preview)

    @app.get("/api/reports/{report_id}/rule-diff")
    def report_rule_diff(report_id: int) -> RuleDiffState:
        """比较报告冻结规则快照与当前生效规则，并预评估差异影响，不修改报告"""
        return report_rule_diff_state(report_id)

    @app.post("/api/reports/{report_id}/reviews")
    def review_report(report_id: int, request: ReportReviewRequest) -> Report:
        report = get_report(report_id)
        if report.version != request.version:
            raise HTTPException(409, "报告已更新，请刷新后重新核对")
        if request.decision == "调整":
            task = app.state.store.get(report.taskId)
            if task is None:
                raise HTTPException(404, "字段任务不存在")
            limit = allowed_paths(task.catalog).get(request.path)
            if limit is None:
                raise HTTPException(422, "分类路径不在当前目录的可选范围内")
            if request.grade is None or request.grade < limit.minimum:
                raise HTTPException(422, f"级别低于该路径的最低 {limit.minimum} 级")
        try:
            return app.state.store.review_report(report_id, request)
        except Conflict as exc:
            raise HTTPException(409, "报告已更新，请刷新后重新核对") from exc
        except LookupError as exc:
            raise HTTPException(404, "报告不存在") from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.put("/api/reports/{report_id}/metadata")
    def update_report_metadata(report_id: int, request: ReportMetadataRequest) -> Report:
        """修改报告上下文或场景画像，便于观察报告级结论变化"""
        try:
            return app.state.store.update_report_metadata(
                report_id, request.version, request.metadata
            )
        except Conflict as exc:
            raise HTTPException(409, "报告已更新，请刷新后重新核对") from exc
        except LookupError as exc:
            raise HTTPException(404, "报告不存在") from exc

    @app.post("/api/reports/{report_id}/documents", status_code=201)
    def upload_report_document(
        report_id: int,
        file: UploadFile,
        response: Response,
        background: bool = Query(default=False),
    ) -> Report:
        """上传报告原文或结构化清单，解析后保留页码、章节、表格和来源位置

        background=true 时只排队并返回 202，由后台任务解析，避免长 PDF/OCR 阻塞请求
        """
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in SUFFIX_KIND:
            raise HTTPException(415, "仅支持 PDF、DOCX、HTML、JSON、CSV、XLSX 和 PNG/JPG 图片")
        content = file.file.read(MAX_DOCUMENT_BYTES + 1)
        if len(content) > MAX_DOCUMENT_BYTES:
            raise HTTPException(413, "文件超过 200 MB")
        if not content:
            raise HTTPException(422, "文件为空")
        filename = safe_filename(file.filename)
        if background:
            try:
                job = app.state.store.create_parse_job(
                    report_id, filename, SUFFIX_KIND[suffix], parse_timeout
                )
            except LookupError as exc:
                raise HTTPException(404, "报告不存在") from exc
            app.state.parse_queue.submit(job, content)
            response.status_code = 202
            return get_report(report_id)
        if app.state.store.get_report(report_id) is None:
            raise HTTPException(404, "报告不存在")
        document = parse_document(
            filename,
            content,
            ocr,
            vision_for(app.state.store, report_id, app.state.vision),
        )
        try:
            return app.state.store.add_report_document(report_id, document)
        except LookupError as exc:
            raise HTTPException(404, "报告不存在") from exc

    @app.get("/api/reports/{report_id}/parse-jobs")
    def list_parse_jobs(report_id: int) -> list[ParseJob]:
        report = app.state.store.get_report(report_id)
        if report is None:
            raise HTTPException(404, "报告不存在")
        return report.parseJobs

    @app.post("/api/reports/{report_id}/parse-jobs/{job_id}/retry")
    def retry_parse_job(report_id: int, job_id: int, file: UploadFile | None = None) -> Report:
        """重试失败或已中断的解析任务；未保留原文件时可同时重新上传"""
        job = app.state.store.get_parse_job(job_id)
        if job is None or job.reportId != report_id:
            raise HTTPException(404, "解析任务不存在")
        content: bytes | None = None
        filename: str | None = None
        kind = None
        if file is not None:
            suffix = Path(file.filename or "").suffix.lower()
            if suffix not in SUFFIX_KIND:
                raise HTTPException(415, "仅支持 PDF、DOCX、HTML、JSON、CSV、XLSX 和 PNG/JPG 图片")
            content = file.file.read(MAX_DOCUMENT_BYTES + 1)
            if len(content) > MAX_DOCUMENT_BYTES:
                raise HTTPException(413, "文件超过 200 MB")
            if not content:
                raise HTTPException(422, "文件为空")
            filename = safe_filename(file.filename)
            kind = SUFFIX_KIND[suffix]
        try:
            app.state.parse_queue.retry(job_id, content, filename, kind)
        except LookupError as exc:
            raise HTTPException(404, "解析任务不存在") from exc
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from exc
        return get_report(report_id)

    def report_budget_left(report_id: int) -> tuple[int | None, str]:
        settings = app.state.store.model_settings()
        if not settings.budgetEnabled:
            return None, ""
        store = app.state.store
        daily = settings.dailyTokens - store.usage(since=start_of_day())
        report = settings.taskTokens - store.usage(report_id=report_id)
        if daily <= report:
            return daily, "单日预算已用尽"
        return report, "单报告预算已用尽"

    def report_model_state(report_id: int) -> ReportModelState:
        report = get_report(report_id)
        task = app.state.store.get(report.taskId)
        if task is None:
            raise HTTPException(404, "字段任务不存在")
        suggestion = app.state.store.report_suggestion(report_id)
        fingerprint = report_fingerprint(report.metadata, task.rows, report.documents)
        valid = bool(
            suggestion
            and not suggestion.error
            and suggestion.basisVersion == report.version
            and suggestion.fingerprint == fingerprint
        )
        config = app.state.runner.config
        settings = app.state.store.model_settings()
        left, _ = report_budget_left(report_id)
        return ReportModelState(
            configured=config is not None,
            model=config.model if config else "",
            host=config.host if config else "",
            promptVersion=REPORT_PROMPT_VERSION,
            settings=settings,
            usedToday=app.state.store.usage(since=start_of_day()),
            reportUsed=app.state.store.usage(report_id=report_id),
            budgetLeft=left,
            valid=valid,
            suggestion=suggestion,
            strictRules=list(REPORT_STRICT_RULES),
        )

    @app.get("/api/reports/{report_id}/model")
    def report_model(report_id: int) -> ReportModelState:
        return report_model_state(report_id)

    @app.post("/api/reports/{report_id}/model")
    def generate_report_model(report_id: int) -> ReportModelState:
        """从已解析报告章节和表格抽取候选，保存调用记录和建议，不修改报告级别"""
        report = get_report(report_id)
        task = app.state.store.get(report.taskId)
        if task is None:
            raise HTTPException(404, "字段任务不存在")
        config = app.state.runner.config
        if config is None:
            raise HTTPException(409, "未配置模型服务，请在本机 .env 中设置 TW_MODEL_* 三项")
        settings = app.state.store.model_settings()
        left, reason = report_budget_left(report_id)
        if left is not None and left <= 0:
            raise HTTPException(409, reason)
        client = app.state.runner.client(config)
        calls: list[dict] = []

        def call(system: str, user: str, thinking_disabled: bool = False):
            reply = client.complete(system, user, thinking_disabled=thinking_disabled)
            calls.append(
                {
                    "system": system,
                    "user": user,
                    "reply": reply.content,
                    "model": reply.model,
                    "latencyMs": reply.latency_ms,
                    "promptTokens": reply.prompt_tokens,
                    "completionTokens": reply.completion_tokens,
                    "cachedPromptTokens": reply.cached_prompt_tokens,
                }
            )
            return reply

        try:
            result = suggest_report(report, task.rows, settings, call)
        except Skip as exc:
            raise HTTPException(409, str(exc)) from exc
        except ServiceError as exc:
            raise HTTPException(503, str(exc)) from exc
        finally:
            for record in calls:
                app.state.store.log_report_call(
                    report_id,
                    record["promptTokens"] + record["completionTokens"],
                    record,
                )
        app.state.store.save_report_suggestion(report_id, result)
        return report_model_state(report_id)

    @app.get("/api/reports/{report_id}/model/outbound")
    def report_outbound_preview(report_id: int) -> dict[str, str]:
        report = get_report(report_id)
        task = app.state.store.get(report.taskId)
        if task is None:
            raise HTTPException(404, "字段任务不存在")
        try:
            return report_evidence(report, task.rows, app.state.store.model_settings())
        except Skip as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.get("/api/reports/{report_id}/model/calls")
    def report_model_calls(report_id: int) -> list[ReportCallRecord]:
        get_report(report_id)
        return app.state.store.report_calls(report_id)

    @app.post("/api/reports/{report_id}/model/adopt")
    def adopt_report_candidate(report_id: int, request: ReportAdoptRequest) -> Report:
        """人工采纳一条模型候选，写入报告上下文或场景画像并重新推导报告结论"""
        report = get_report(report_id)
        if report.version != request.version:
            raise HTTPException(409, "报告已更新，请刷新后重新核对")
        task = app.state.store.get(report.taskId)
        suggestion = app.state.store.report_suggestion(report_id)
        if task is None or suggestion is None or suggestion.error:
            raise HTTPException(409, "没有可采纳的报告模型建议")
        fingerprint = report_fingerprint(report.metadata, task.rows, report.documents)
        if suggestion.basisVersion != report.version or suggestion.fingerprint != fingerprint:
            raise HTTPException(409, "报告字段或上下文已更新，模型建议已失效")
        if request.candidateIndex >= len(suggestion.candidates):
            raise HTTPException(404, "候选不存在")
        candidate = suggestion.candidates[request.candidateIndex]
        try:
            metadata = adopt_candidate(
                report.metadata, candidate, suggestion, request.reason.strip()
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        try:
            return app.state.store.update_report_metadata(report_id, request.version, metadata)
        except Conflict as exc:
            raise HTTPException(409, "报告已更新，请刷新后重新核对") from exc
        except LookupError as exc:
            raise HTTPException(404, "报告不存在") from exc

    def report_excel(report_id: int, part: str = "all") -> bytes:
        report = get_report(report_id)
        task = app.state.store.get(report.taskId)
        if task is None:
            raise HTTPException(404, "字段任务不存在")
        return export_report_excel(report, task.rows, report_rule_diff_state(report_id), part=part)

    @app.get("/api/reports/{report_id}/export", response_class=Response)
    def export_report(
        report_id: int,
        part: Literal["all", "conclusion", "fields"] = "all",
    ) -> Response:
        """导出报告 XLSX；part 选择完整工作簿、仅报告结论或仅字段依据"""
        suffix = {
            "all": f"report-{report_id}.xlsx",
            "conclusion": f"report-{report_id}-conclusion.xlsx",
            "fields": f"report-{report_id}-fields.xlsx",
        }[part]
        return Response(
            report_excel(report_id, part),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{suffix}"'},
        )

    @app.post("/api/reports/export", response_class=Response)
    def export_reports(request: BatchReportExport) -> Response:
        """多选报告批量导出，打包为 ZIP；包含不存在的报告时不生成部分文件"""
        ids = list(dict.fromkeys(request.ids))
        missing = [report_id for report_id in ids if app.state.store.get_report(report_id) is None]
        if missing:
            raise HTTPException(
                404, "报告不存在：" + "、".join(str(report_id) for report_id in missing)
            )
        buffer = io.BytesIO()
        with ZipFile(buffer, "w") as archive:
            for report_id in ids:
                archive.writestr(ZipInfo(f"report-{report_id}.xlsx"), report_excel(report_id))
        return Response(
            buffer.getvalue(),
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="reports.zip"'},
        )

    @app.get("/api/report-rules")
    def list_report_rules(demo: bool = False) -> list[ReportRule]:
        return app.state.store.report_rules(demo)

    @app.post("/api/report-rules/preview")
    def preview_report_rule(request: ReportRuleRequest) -> RuleImpact:
        """按现有报告上下文预评估新规则的潜在命中，不写入规则或报告"""
        rule = ReportRule(
            id=0,
            name=request.name,
            factor=request.factor,
            match=request.match,
            effect=request.effect,
            reason=request.reason,
            standard=request.standard,
            approver=request.approver,
            approvedAt=datetime.now(UTC),
            origin=request.origin,
            demo=request.demo,
        )
        matched: list[RuleImpactReport] = []
        for summary in app.state.store.list_reports(100000):
            if summary.demo != request.demo:
                continue
            report = app.state.store.get_report(summary.id)
            task = app.state.store.get(report.taskId) if report is not None else None
            if (
                report is not None
                and task is not None
                and rule_matches_report(rule, report, task.rows)
            ):
                matched.append(
                    RuleImpactReport(
                        id=report.id,
                        name=report.name,
                        status=report.conclusion.status,
                        grade=report.conclusion.grade,
                        path=report.conclusion.path,
                        demo=report.demo,
                    )
                )
        existing, _ = app.state.store.active_report_rules(request.demo)
        return RuleImpact(
            factor=request.factor,
            match=request.match,
            effect=request.effect,
            demo=request.demo,
            matchedReports=matched,
            matchedCount=len(matched),
            conflicts=rule_conflicts(rule, existing),
        )

    @app.post("/api/report-rules", status_code=201)
    def approve_report_rule(request: ReportRuleRequest) -> ReportRule:
        """人工批准报告级项目规则，只影响之后新建的报告任务"""
        try:
            return app.state.store.add_report_rule(request)
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/report-rules/{rule_id}/disable")
    def disable_report_rule(rule_id: int, request: ReportRuleDisableRequest) -> ReportRule:
        try:
            return app.state.store.disable_report_rule(rule_id, request)
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(404, "报告级项目规则不存在") from exc

    @app.post("/api/tasks/{task_id}/rows/{row_id}/reviews")
    def review(task_id: int, row_id: int, change: ReviewRequest) -> RecordRow:
        try:
            return app.state.store.review(task_id, row_id, change)
        except Conflict as exc:
            raise HTTPException(409, "记录已更新，请刷新后重新核对") from exc
        except LookupError as exc:
            raise HTTPException(404, "未找到该字段") from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/tasks/{task_id}/reviews/batch")
    def review_batch(task_id: int, request: BatchReviewRequest) -> BatchReviewResult:
        """批量复核逐行校验，仅记录明确一致的行，其余给出原因不默认处理"""
        task = get_task(task_id)
        allowed = allowed_paths(task.catalog)
        limit = allowed.get(request.path)
        if limit is None:
            raise HTTPException(422, "分类路径不在当前目录的可选范围内")
        if request.grade < limit.minimum:
            raise HTTPException(422, f"级别低于该路径的最低 {limit.minimum} 级")
        rows = {r.id: r for r in task.rows}
        reviewed, skipped = [], {}
        for row_id in dict.fromkeys(request.rows):
            row = rows.get(row_id)
            if row is None:
                skipped[row_id] = "未找到该字段"
            elif row.status == "已复核":
                skipped[row_id] = "已复核"
            elif not row.term:
                skipped[row_id] = "术语未确认"
            elif row.relatedTerm:
                skipped[row_id] = "存在同名候选需逐条核对"
            elif len(row.candidates) > 1:
                skipped[row_id] = "存在多条规则需逐条核对"
            elif not row.candidates:
                skipped[row_id] = "无匹配候选"
            else:
                candidate = row.candidates[0]
                if candidate.path != request.path or candidate.grade != request.grade:
                    skipped[row_id] = "候选与所选分类不一致"
                elif candidate.reference:
                    skipped[row_id] = "仅标准参考需逐条核对"
                else:
                    change = ReviewRequest(
                        version=len(row.history),
                        term=row.term,
                        reason=request.reason,
                        choice=0,
                    )
                    try:
                        updated = app.state.store.review(task.id, row_id, change)
                    except Conflict:
                        skipped[row_id] = "记录已更新"
                    except (LookupError, ValueError):
                        skipped[row_id] = "无法复核"
                    else:
                        rows[row_id] = updated
                        reviewed.append(updated)
        return BatchReviewResult(reviewed=reviewed, skipped=skipped)

    @app.get("/api/rules")
    def list_rules(demo: bool = False) -> list[ProjectRule]:
        return app.state.store.rules(demo)

    @app.post("/api/tasks/{task_id}/rows/{row_id}/rules", status_code=201)
    def approve_rule(task_id: int, row_id: int, request: ApproveRequest) -> ProjectRule:
        """把字段的人工复核结论批准为项目规则，对新任务中确认为同一术语的字段生效"""
        task = get_task(task_id)
        row = next((r for r in task.rows if r.id == row_id), None)
        if row is None:
            raise HTTPException(404, "未找到该字段")
        if len(row.history) != request.version:
            raise HTTPException(409, "记录已更新，请刷新后重新核对")
        last = row.history[-1] if row.history else None
        if row.status != "已复核" or last is None or last.choice is None:
            raise HTTPException(422, "只有经人工复核确定分类分级的字段可以批准为规则")
        choice = last.choice
        # 以标准为真源：路径须在目录可选范围内，级别不低于 SL/T 864 最低参考
        limit = allowed_paths(task.catalog).get(choice.path)
        if limit is None:
            raise HTTPException(422, "分类路径不在当前目录的可选范围内")
        if choice.grade < limit.minimum:
            raise HTTPException(422, f"级别低于该路径的最低 {limit.minimum} 级")
        existing = task.catalog.rules.get(term_key(row.term), [])
        if [(c.path, c.grade) for c in existing] == [(choice.path, choice.grade)]:
            raise HTTPException(422, "规则库已有相同的唯一规则，无需扩展")
        origin = f"任务 #{task.id} · {row.table}.{row.code} · 第 {len(row.history)} 次复核"
        if last.adopted:
            origin += f" · 采纳模型建议 {last.adopted}"
        try:
            return app.state.store.add_rule(
                {
                    "term": row.term,
                    "path": choice.path,
                    "grade": choice.grade,
                    "demo": task.catalog.base == CATALOG.version,
                    "scope": request.scope,
                    "reason": request.reason,
                    "approver": request.approver,
                    "origin": origin,
                }
            )
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/rules/{rule_id}/disable")
    def disable_rule(rule_id: int, request: DisableRequest) -> ProjectRule:
        try:
            return app.state.store.disable_rule(rule_id, request.by, request.reason)
        except LookupError as exc:
            raise HTTPException(404, "规则不存在") from exc
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.get("/api/model")
    def model_status() -> ModelStatus:
        config = app.state.runner.config
        store = app.state.store
        day = start_of_day()
        return ModelStatus(
            configured=config is not None,
            model=config.model if config else "",
            host=config.host if config else "",
            baseUrl=config.base_url if config else "",
            proxy=config.proxy if config else "",
            promptVersion=PROMPT_VERSION,
            settings=store.model_settings(),
            usedToday=store.usage(since=day),
            dayStart=day.isoformat(),
            strictRules=list(STRICT_RULES),
        )

    @app.put("/api/model/settings")
    def save_settings(settings: ModelSettings) -> ModelSettings:
        return app.state.store.save_settings(settings)

    @app.put("/api/model/config")
    def save_model_config(request: ModelConfigRequest) -> ModelStatus:
        """保存模型服务地址、模型名与密钥，立即对后续模型调用生效"""
        base_url = request.baseUrl.rstrip("/")
        if not base_url.startswith(("http://", "https://")):
            raise HTTPException(422, "服务地址需以 http:// 或 https:// 开头")
        existing = app.state.runner.config
        api_key = request.apiKey.strip() or (existing.api_key if existing else "")
        if not api_key:
            raise HTTPException(422, "请填写 API Key")
        config = ModelConfig(
            base_url=base_url,
            api_key=api_key,
            model=request.model,
            proxy=request.proxy.strip(),
        )
        app.state.store.save_model_config(
            {
                "baseUrl": config.base_url,
                "apiKey": config.api_key,
                "model": config.model,
                "proxy": config.proxy,
            }
        )
        app.state.runner.config = config
        return model_status()

    @app.get("/api/tasks/{task_id}/model")
    def run_status(task_id: int) -> RunState | None:
        return app.state.store.latest_run(task_id)

    @app.get("/api/tasks/{task_id}/model/usage")
    def task_usage(task_id: int) -> dict[str, int | None]:
        store = app.state.store
        left, _ = budget_left(store, store.model_settings(), task_id)
        return {"used": store.usage(task_id=task_id), "left": left}

    @app.post("/api/tasks/{task_id}/model", status_code=202)
    def start_run(task_id: int, request: RunRequest) -> RunState:
        try:
            return app.state.runner.start(task_id, request.rows, request.retry)
        except LookupError as exc:
            raise HTTPException(404, "任务不存在") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.delete("/api/tasks/{task_id}/model", status_code=204)
    def cancel_run(task_id: int) -> None:
        app.state.runner.cancel(task_id)

    @app.get("/api/tasks/{task_id}/rows/{row_id}/calls")
    def call_records(task_id: int, row_id: int) -> list[CallRecord]:
        """该字段已存的模型调用记录，含实际发送内容和原始返回，供断网时回查"""
        return app.state.store.calls_for(task_id, row_id)

    @app.get("/api/tasks/{task_id}/rows/{row_id}/outbound")
    def outbound_preview(task_id: int, row_id: int) -> dict[str, str]:
        task = get_task(task_id)
        row = next((r for r in task.rows if r.id == row_id), None)
        if row is None:
            raise HTTPException(404, "未找到该字段")
        try:
            return outbound(row, task.catalog, app.state.store.model_settings())
        except Skip as exc:
            raise HTTPException(409, str(exc)) from exc

    def adopt_one(task: Task, row_id: int, version: int, reason: str) -> RecordRow:
        row = next((r for r in task.rows if r.id == row_id), None)
        suggestion = task.suggestions.get(row_id)
        if row is None:
            raise LookupError
        if not current(suggestion, row) or len(row.history) != version:
            raise Conflict
        label = f"{suggestion.model} · {suggestion.promptVersion}"
        if suggestion.stage == "术语":
            change = ReviewRequest(version=version, term=suggestion.term.term, reason=reason)
            return app.state.store.review(task.id, row_id, change, adopted=label)
        proposal = suggestion.proposal
        candidate = (
            row.candidates[suggestion.candidate]
            if suggestion.candidate is not None
            else Candidate(
                path=proposal.path,
                grade=proposal.grade,
                source=f"模型建议 · {label} · 引用 {', '.join(proposal.evidence_ids)}",
            )
        )
        change = ReviewRequest(version=version, term=row.term, reason=reason)
        return app.state.store.review(task.id, row_id, change, candidate, label)

    @app.post("/api/tasks/{task_id}/rows/{row_id}/adopt")
    def adopt(task_id: int, row_id: int, request: AdoptRequest) -> RecordRow:
        try:
            return adopt_one(get_task(task_id), row_id, request.version, request.reason)
        except Conflict as exc:
            raise HTTPException(409, "记录或建议已更新，请刷新后重新核对") from exc
        except LookupError as exc:
            raise HTTPException(404, "未找到该字段") from exc

    @app.post("/api/tasks/{task_id}/adopt")
    def adopt_batch(task_id: int, request: BatchAdopt) -> BatchResult:
        """批量采纳只接受模型审查为“通过”的有效建议，其余逐行说明原因"""
        task = get_task(task_id)
        rows = {r.id: r for r in task.rows}
        adopted, skipped = [], {}
        for row_id in dict.fromkeys(request.rows):
            row, suggestion = rows.get(row_id), task.suggestions.get(row_id)
            if row is None:
                skipped[row_id] = "未找到该字段"
            elif not current(suggestion, row):
                skipped[row_id] = "没有有效建议"
            elif suggestion.assessment is None or suggestion.assessment.status != "通过":
                skipped[row_id] = "模型审查未通过或未审查"
            else:
                try:
                    adopted.append(adopt_one(task, row_id, len(row.history), request.reason))
                except Conflict:
                    skipped[row_id] = "记录已更新"
        return BatchResult(adopted=adopted, skipped=skipped)

    @app.get("/api/tasks/{task_id}/export", response_class=Response)
    def export(
        task_id: int, rows: str | None = Query(default=None, pattern=r"^\d+(,\d+)*$")
    ) -> Response:
        """导出字段核对结果 XLSX；rows 为来源序号列表时只导出所选字段"""
        task = get_task(task_id)
        selected = task.rows
        suffix = f"review-{task.id}.xlsx"
        if rows is not None:
            wanted = {int(value) for value in rows.split(",")}
            selected = [row for row in task.rows if row.id in wanted]
            if not selected:
                raise HTTPException(404, "所选字段不存在")
            suffix = f"review-{task.id}-selected-{len(selected)}.xlsx"
        return Response(
            export_excel(selected, task.catalog.version),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{suffix}"'},
        )

    if static := os.getenv("TW_STATIC"):
        app.mount("/", SPAStaticFiles(directory=static, html=True))
    return app


catalog_path = Path(".local/catalog.json")
if configured := os.getenv("TW_CATALOG"):
    catalog_path = Path(configured)
app = create_app(
    Path(os.environ.get("TW_DATABASE", ".local/tasks.sqlite3")),
    catalog_path if configured or catalog_path.is_file() else None,
    tendencies_path=Path(os.environ.get("TW_TENDENCIES", ".local/tendencies.json")),
)
