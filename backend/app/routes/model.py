"""模型辅助路由：服务配置、字段级批次运行与单条采纳、外发预览与调用记录"""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from ..assist import STRICT_RULES, Skip
from ..assist import preview as outbound
from ..domain import Candidate, RecordRow, Required, ReviewRequest
from ..llm import ModelConfig
from ..runner import budget_left, current, start_of_day
from ..store import CallRecord, Conflict, RunState, Task
from ..suggestions import PROMPT_VERSION, ModelSettings
from ..workbooks import MAX_ROWS
from .common import store, task_or_404
from .tasks import Text

router = APIRouter()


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


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rows: list[int] | None = Field(default=None, max_length=MAX_ROWS)
    retry: bool = False


class AdoptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=0)
    reason: Text


class BatchAdopt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rows: list[int] = Field(min_length=1, max_length=MAX_ROWS)
    reason: Text


class BatchResult(BaseModel):
    adopted: list[RecordRow]
    skipped: dict[int, str]


@router.get("/api/model")
def model_status(request: Request) -> ModelStatus:
    config = request.app.state.runner.config
    day = start_of_day()
    return ModelStatus(
        configured=config is not None,
        model=config.model if config else "",
        host=config.host if config else "",
        baseUrl=config.base_url if config else "",
        proxy=config.proxy if config else "",
        promptVersion=PROMPT_VERSION,
        settings=store(request).model_settings(),
        usedToday=store(request).usage(since=day),
        dayStart=day.isoformat(),
        strictRules=list(STRICT_RULES),
    )


@router.put("/api/model/settings")
def save_settings(request: Request, settings: ModelSettings) -> ModelSettings:
    return store(request).save_settings(settings)


@router.put("/api/model/config")
def save_model_config(request: Request, body: ModelConfigRequest) -> ModelStatus:
    """保存模型服务地址、模型名与密钥，立即对后续模型调用生效"""
    base_url = body.baseUrl.rstrip("/")
    if not base_url.startswith(("http://", "https://")):
        raise HTTPException(422, "服务地址需以 http:// 或 https:// 开头")
    existing = request.app.state.runner.config
    api_key = body.apiKey.strip() or (existing.api_key if existing else "")
    if not api_key:
        raise HTTPException(422, "请填写 API Key")
    config = ModelConfig(
        base_url=base_url,
        api_key=api_key,
        model=body.model,
        proxy=body.proxy.strip(),
    )
    store(request).save_model_config(
        {
            "baseUrl": config.base_url,
            "apiKey": config.api_key,
            "model": config.model,
            "proxy": config.proxy,
        }
    )
    request.app.state.runner.config = config
    return model_status(request)


@router.get("/api/tasks/{task_id}/model")
def run_status(request: Request, task_id: int) -> RunState | None:
    return store(request).latest_run(task_id)


@router.get("/api/tasks/{task_id}/model/usage")
def task_usage(request: Request, task_id: int) -> dict[str, int | None]:
    left, _ = budget_left(store(request), store(request).model_settings(), task_id)
    return {"used": store(request).usage(task_id=task_id), "left": left}


@router.post("/api/tasks/{task_id}/model", status_code=202)
def start_run(request: Request, task_id: int, body: RunRequest) -> RunState:
    try:
        return request.app.state.runner.start(task_id, body.rows, body.retry)
    except LookupError as exc:
        raise HTTPException(404, "任务不存在") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.delete("/api/tasks/{task_id}/model", status_code=204)
def cancel_run(request: Request, task_id: int) -> None:
    request.app.state.runner.cancel(task_id)


@router.get("/api/tasks/{task_id}/rows/{row_id}/calls")
def call_records(request: Request, task_id: int, row_id: int) -> list[CallRecord]:
    """该字段已存的模型调用记录，含实际发送内容和原始返回，供断网时回查"""
    return store(request).calls_for(task_id, row_id)


@router.get("/api/tasks/{task_id}/rows/{row_id}/outbound")
def outbound_preview(request: Request, task_id: int, row_id: int) -> dict[str, str]:
    task = task_or_404(request, task_id)
    row = next((r for r in task.rows if r.id == row_id), None)
    if row is None:
        raise HTTPException(404, "未找到该字段")
    try:
        return outbound(row, task.catalog, store(request).model_settings())
    except Skip as exc:
        raise HTTPException(409, str(exc)) from exc


def adopt_one(request: Request, task: Task, row_id: int, version: int, reason: str) -> RecordRow:
    row = next((r for r in task.rows if r.id == row_id), None)
    suggestion = task.suggestions.get(row_id)
    if row is None:
        raise LookupError
    if not current(suggestion, row) or len(row.history) != version:
        raise Conflict
    label = f"{suggestion.model} · {suggestion.promptVersion}"
    if suggestion.stage == "术语":
        change = ReviewRequest(version=version, term=suggestion.term.term, reason=reason)
        return store(request).review_record(task.id, row_id, change, adopted=label)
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
    return store(request).review_record(task.id, row_id, change, candidate, label)


@router.post("/api/tasks/{task_id}/rows/{row_id}/adopt")
def adopt(request: Request, task_id: int, row_id: int, body: AdoptRequest) -> RecordRow:
    try:
        return adopt_one(request, task_or_404(request, task_id), row_id, body.version, body.reason)
    except Conflict as exc:
        raise HTTPException(409, "记录或建议已更新，请刷新后重新核对") from exc
    except LookupError as exc:
        raise HTTPException(404, "未找到该字段") from exc


@router.post("/api/tasks/{task_id}/adopt")
def adopt_batch(request: Request, task_id: int, body: BatchAdopt) -> BatchResult:
    """批量采纳只接受模型审查为“通过”的有效建议，其余逐行说明原因"""
    task = task_or_404(request, task_id)
    rows = {r.id: r for r in task.rows}
    adopted, skipped = [], {}
    for row_id in dict.fromkeys(body.rows):
        row, suggestion = rows.get(row_id), task.suggestions.get(row_id)
        if row is None:
            skipped[row_id] = "未找到该字段"
        elif not current(suggestion, row):
            skipped[row_id] = "没有有效建议"
        elif suggestion.assessment is None or suggestion.assessment.status != "通过":
            skipped[row_id] = "模型审查未通过或未审查"
        else:
            try:
                adopted.append(adopt_one(request, task, row_id, len(row.history), body.reason))
            except Conflict:
                skipped[row_id] = "记录已更新"
    return BatchResult(adopted=adopted, skipped=skipped)
