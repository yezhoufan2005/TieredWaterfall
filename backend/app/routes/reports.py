"""报告任务路由：创建、复核、元数据、文档解析、模型候选与导出"""

import io
import threading
from pathlib import Path
from typing import Literal
from zipfile import ZipFile, ZipInfo

from fastapi import APIRouter, HTTPException, Query, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..assist import Skip, allowed_paths
from ..documents import (
    MAX_DOCUMENT_BYTES,
    SUFFIX_KIND,
    ParseJob,
    safe_filename,
)
from ..domain import Metadata, Required
from ..llm import ServiceError
from ..report_assist import (
    PROMPT_VERSION as REPORT_PROMPT_VERSION,
)
from ..report_assist import (
    REPORT_STRICT_RULES,
    ReportAdoptRequest,
    ReportCallRecord,
    ReportModelState,
    adopt_candidate,
    report_evidence,
    suggest_report,
)
from ..report_parse import parse_with_timeout
from ..report_templates import REPORT_TEMPLATES, find_template
from ..reporting import (
    Report,
    ReportMetadata,
    ReportMetadataRequest,
    ReportReviewRequest,
    ReportSummary,
    ReportTemplate,
    RuleDiffState,
    RulePreview,
    conclude,
    diff_report_rules,
    report_fingerprint,
)
from ..runner import start_of_day
from ..store import Conflict
from ..vision import vision_for
from ..workbooks import MAX_ROWS, export_report_excel
from .common import report_or_404, store, task_for_report
from .tasks import TaskRequest, create_task_impl

router = APIRouter()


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


class BatchReportExport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[int] = Field(min_length=1, max_length=100)


def report_rule_diff_state(request: Request, report_id: int) -> RuleDiffState:
    report = report_or_404(request, report_id)
    task = task_for_report(request, report)
    current_rules, revision = store(request).active_report_rules(report.demo)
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


def report_budget_left(request: Request, report_id: int) -> tuple[int | None, str]:
    settings = store(request).model_settings()
    if not settings.budgetEnabled:
        return None, ""
    daily = settings.dailyTokens - store(request).usage(since=start_of_day())
    report = settings.taskTokens - store(request).usage(report_id=report_id)
    if daily <= report:
        return daily, "单日预算已用尽"
    return report, "单报告预算已用尽"


def report_model_state(request: Request, report_id: int) -> ReportModelState:
    report = report_or_404(request, report_id)
    task = task_for_report(request, report)
    suggestion = store(request).report_suggestion(report_id)
    fingerprint = report_fingerprint(report.metadata, task.rows, report.documents)
    valid = bool(
        suggestion
        and not suggestion.error
        and suggestion.basisVersion == report.version
        and suggestion.fingerprint == fingerprint
    )
    config = request.app.state.runner.config
    settings = store(request).model_settings()
    left, _ = report_budget_left(request, report_id)
    return ReportModelState(
        configured=config is not None,
        model=config.model if config else "",
        host=config.host if config else "",
        promptVersion=REPORT_PROMPT_VERSION,
        settings=settings,
        usedToday=store(request).usage(since=start_of_day()),
        reportUsed=store(request).usage(report_id=report_id),
        budgetLeft=left,
        valid=valid,
        suggestion=suggestion,
        strictRules=list(REPORT_STRICT_RULES),
    )


def report_excel(request: Request, report_id: int, part: str = "all") -> bytes:
    report = report_or_404(request, report_id)
    task = task_for_report(request, report)
    return export_report_excel(
        report, task.rows, report_rule_diff_state(request, report_id), part=part
    )


@router.post("/api/reports", status_code=201)
def create_report(request: Request, body: ReportRequest) -> Report:
    # 先校验模板与分区，避免字段任务已落库后报告创建失败留下孤儿任务
    if (
        body.templateId is not None
        and find_template(body.templateId, body.metadata.reportType) is None
    ):
        raise HTTPException(422, "报告类型模板不存在")
    if body.fields is not None:
        task = create_task_impl(
            request,
            TaskRequest(
                name=f"{body.name} · 字段",
                fields=body.fields,
                demo=body.demo,
                tendencies=body.tendencies,
            ),
        )
    else:
        if body.tendencies:
            raise HTTPException(422, "引用已有字段任务时不能另开业务倾向")
        task = store(request).get_task(body.taskId)
        if task is None:
            raise HTTPException(404, "字段任务不存在")
    try:
        return store(request).create_report(
            body.name, body.metadata, task.id, body.demo, body.templateId
        )
    except LookupError as exc:
        raise HTTPException(404, "字段任务不存在") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/api/report-templates")
def list_report_templates() -> list[ReportTemplate]:
    return list(REPORT_TEMPLATES)


@router.get("/api/reports")
def list_reports(
    request: Request, limit: int = Query(ge=1, le=100, default=20)
) -> list[ReportSummary]:
    return store(request).list_reports(limit)


@router.get("/api/reports/{report_id}")
def get_report(request: Request, report_id: int) -> Report:
    return report_or_404(request, report_id)


@router.delete("/api/reports/{report_id}", status_code=204)
def delete_report(request: Request, report_id: int) -> None:
    try:
        store(request).delete_report(report_id)
    except LookupError as exc:
        raise HTTPException(404, "报告不存在") from exc


@router.get("/api/reports/{report_id}/rule-diff")
def report_rule_diff(request: Request, report_id: int) -> RuleDiffState:
    """比较报告冻结规则快照与当前生效规则，并预评估差异影响，不修改报告"""
    return report_rule_diff_state(request, report_id)


@router.post("/api/reports/{report_id}/reviews")
def review_report(request: Request, report_id: int, body: ReportReviewRequest) -> Report:
    report = report_or_404(request, report_id)
    if report.version != body.version:
        raise HTTPException(409, "报告已更新，请刷新后重新核对")
    if body.decision == "调整":
        task = task_for_report(request, report)
        limit = allowed_paths(task.catalog).get(body.path)
        if limit is None:
            raise HTTPException(422, "分类路径不在当前目录的可选范围内")
        if body.grade is None or body.grade < limit.minimum:
            raise HTTPException(422, f"级别低于该路径的最低 {limit.minimum} 级")
    try:
        return store(request).review_report(report_id, body)
    except Conflict as exc:
        raise HTTPException(409, "报告已更新，请刷新后重新核对") from exc
    except LookupError as exc:
        raise HTTPException(404, "报告不存在") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.put("/api/reports/{report_id}/metadata")
def update_report_metadata(request: Request, report_id: int, body: ReportMetadataRequest) -> Report:
    """修改报告上下文或场景画像，便于观察报告级结论变化"""
    try:
        return store(request).update_report_metadata(report_id, body.version, body.metadata)
    except Conflict as exc:
        raise HTTPException(409, "报告已更新，请刷新后重新核对") from exc
    except LookupError as exc:
        raise HTTPException(404, "报告不存在") from exc


@router.post("/api/reports/{report_id}/documents", status_code=201)
def upload_report_document(
    request: Request,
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
            job = store(request).create_parse_job(
                report_id, filename, SUFFIX_KIND[suffix], request.app.state.parse_timeout
            )
        except LookupError as exc:
            raise HTTPException(404, "报告不存在") from exc
        request.app.state.parse_queue.submit(job, content)
        response.status_code = 202
        return report_or_404(request, report_id)
    report_or_404(request, report_id)
    document = parse_with_timeout(
        filename,
        content,
        SUFFIX_KIND[suffix],
        request.app.state.ocr,
        vision_for(store(request), report_id, request.app.state.vision),
        request.app.state.parse_timeout,
    )
    try:
        return store(request).add_report_document(report_id, document)[0]
    except LookupError as exc:
        raise HTTPException(404, "报告不存在") from exc


@router.get("/api/reports/{report_id}/parse-jobs")
def list_parse_jobs(request: Request, report_id: int) -> list[ParseJob]:
    return report_or_404(request, report_id).parseJobs


@router.post("/api/reports/{report_id}/parse-jobs/{job_id}/retry")
def retry_parse_job(
    request: Request, report_id: int, job_id: int, file: UploadFile | None = None
) -> Report:
    """重试失败或已中断的解析任务；未保留原文件时可同时重新上传"""
    job = store(request).get_parse_job(job_id)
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
        request.app.state.parse_queue.retry(job_id, content, filename, kind)
    except LookupError as exc:
        raise HTTPException(404, "解析任务不存在") from exc
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    return report_or_404(request, report_id)


@router.get("/api/reports/{report_id}/model")
def report_model(request: Request, report_id: int) -> ReportModelState:
    return report_model_state(request, report_id)


# 同一报告的模型生成互斥，避免重复点击并发调用并相互覆盖建议
_report_model_locks: dict[int, threading.Lock] = {}
_report_model_locks_guard = threading.Lock()


def _report_model_lock(report_id: int) -> threading.Lock:
    with _report_model_locks_guard:
        return _report_model_locks.setdefault(report_id, threading.Lock())


@router.post("/api/reports/{report_id}/model")
def generate_report_model(request: Request, report_id: int) -> ReportModelState:
    """从已解析报告章节和表格抽取候选，保存调用记录和建议，不修改报告级别"""
    lock = _report_model_lock(report_id)
    if not lock.acquire(blocking=False):
        raise HTTPException(409, "该报告正在生成模型建议，请稍候")
    try:
        return _generate_report_model(request, report_id)
    finally:
        lock.release()


def _generate_report_model(request: Request, report_id: int) -> ReportModelState:
    report = report_or_404(request, report_id)
    task = task_for_report(request, report)
    config = request.app.state.runner.config
    if config is None:
        raise HTTPException(409, "未配置模型服务，请在本机 .env 中设置 TW_MODEL_* 三项")
    settings = store(request).model_settings()
    left, reason = report_budget_left(request, report_id)
    if left is not None and left <= 0:
        raise HTTPException(409, reason)
    client = request.app.state.runner.client(config)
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
            store(request).log_report_call(
                report_id,
                record["promptTokens"] + record["completionTokens"],
                record,
            )
    store(request).save_report_suggestion(report_id, result)
    return report_model_state(request, report_id)


@router.get("/api/reports/{report_id}/model/outbound")
def report_outbound_preview(request: Request, report_id: int) -> dict[str, str]:
    report = report_or_404(request, report_id)
    task = task_for_report(request, report)
    try:
        return report_evidence(report, task.rows, store(request).model_settings())
    except Skip as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/api/reports/{report_id}/model/calls")
def report_model_calls(request: Request, report_id: int) -> list[ReportCallRecord]:
    report_or_404(request, report_id)
    return store(request).report_calls(report_id)


@router.post("/api/reports/{report_id}/model/adopt")
def adopt_report_candidate(request: Request, report_id: int, body: ReportAdoptRequest) -> Report:
    """人工采纳一条模型候选，写入报告上下文或场景画像并重新推导报告结论"""
    report = report_or_404(request, report_id)
    if report.version != body.version:
        raise HTTPException(409, "报告已更新，请刷新后重新核对")
    task = task_for_report(request, report)
    suggestion = store(request).report_suggestion(report_id)
    if suggestion is None or suggestion.error:
        raise HTTPException(409, "没有可采纳的报告模型建议")
    fingerprint = report_fingerprint(report.metadata, task.rows, report.documents)
    if suggestion.basisVersion != report.version or suggestion.fingerprint != fingerprint:
        raise HTTPException(409, "报告字段或上下文已更新，模型建议已失效")
    if body.candidateIndex >= len(suggestion.candidates):
        raise HTTPException(404, "候选不存在")
    candidate = suggestion.candidates[body.candidateIndex]
    try:
        metadata = adopt_candidate(report.metadata, candidate, suggestion, body.reason.strip())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        return store(request).update_report_metadata(report_id, body.version, metadata)
    except Conflict as exc:
        raise HTTPException(409, "报告已更新，请刷新后重新核对") from exc
    except LookupError as exc:
        raise HTTPException(404, "报告不存在") from exc


@router.get("/api/reports/{report_id}/export", response_class=Response)
def export_report(
    request: Request,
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
        report_excel(request, report_id, part),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{suffix}"'},
    )


@router.post("/api/reports/export", response_class=Response)
def export_reports(request: Request, body: BatchReportExport) -> Response:
    """多选报告批量导出，打包为 ZIP；包含不存在的报告时不生成部分文件"""
    ids = list(dict.fromkeys(body.ids))
    missing = [report_id for report_id in ids if store(request).get_report(report_id) is None]
    if missing:
        raise HTTPException(
            404, "报告不存在：" + "、".join(str(report_id) for report_id in missing)
        )
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        for report_id in ids:
            archive.writestr(ZipInfo(f"report-{report_id}.xlsx"), report_excel(request, report_id))
    return Response(
        buffer.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="reports.zip"'},
    )
