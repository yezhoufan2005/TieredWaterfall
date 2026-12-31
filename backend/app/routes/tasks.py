"""字段任务路由：创建、列表、删除、人工复核与导出"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from ..assist import allowed_paths
from ..catalog import CATALOG
from ..domain import (
    CELL_TEXT,
    Metadata,
    RecordRow,
    Required,
    ReviewRequest,
    with_project_rules,
    with_tendencies,
)
from ..store import Conflict, Task, TaskSummary
from ..workbooks import MAX_ROWS, export_excel
from .common import store, task_or_404

router = APIRouter()

Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500, pattern=CELL_TEXT)
]


class TaskRequest(BaseModel):
    name: Required
    fields: list[Metadata] = Field(min_length=1, max_length=MAX_ROWS)
    demo: bool = Field(default=False, strict=True)
    # 业务倾向由人工结果推导，带主观性，默认不启用，见 ADR 0008
    tendencies: bool = Field(default=False, strict=True)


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


def create_task_impl(request: Request, body: TaskRequest) -> Task:
    """按请求绑定目录快照并建任务；报告创建时复用同一入口"""
    state = request.app.state
    catalog = CATALOG if body.demo else state.catalog
    if body.tendencies:
        if body.demo or state.tendencies is None:
            raise HTTPException(422, state.tendency_issue or "演示样例不使用业务倾向")
        catalog = with_tendencies(catalog, state.tendencies)
    # 生效的项目规则并入快照，之后批准或停用不影响已建任务
    catalog = with_project_rules(catalog, *state.store.active_rules(body.demo))
    try:
        return state.store.create_task(body.name, body.fields, catalog)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/api/tasks", status_code=201)
def create_task(request: Request, body: TaskRequest) -> Task:
    return create_task_impl(request, body)


@router.get("/api/tasks")
def list_tasks(
    request: Request, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> list[TaskSummary]:
    return store(request).list_tasks(limit)


@router.get("/api/tasks/{task_id}")
def get_task(request: Request, task_id: int) -> Task:
    return task_or_404(request, task_id)


@router.delete("/api/tasks/{task_id}", status_code=204)
def delete_task(request: Request, task_id: int) -> None:
    if request.app.state.runner.is_active(task_id):
        raise HTTPException(409, "该字段任务有模型批次运行中，请先停止")
    try:
        store(request).delete_task(task_id)
    except LookupError as exc:
        raise HTTPException(404, "任务不存在") from exc
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/api/tasks/{task_id}/rows/{row_id}/reviews")
def review(request: Request, task_id: int, row_id: int, change: ReviewRequest) -> RecordRow:
    try:
        return store(request).review_record(task_id, row_id, change)
    except Conflict as exc:
        raise HTTPException(409, "记录已更新，请刷新后重新核对") from exc
    except LookupError as exc:
        raise HTTPException(404, "未找到该字段") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/api/tasks/{task_id}/reviews/batch")
def review_batch(request: Request, task_id: int, body: BatchReviewRequest) -> BatchReviewResult:
    """批量复核逐行校验，仅记录明确一致的行，其余给出原因不默认处理"""
    task = task_or_404(request, task_id)
    allowed = allowed_paths(task.catalog)
    limit = allowed.get(body.path)
    if limit is None:
        raise HTTPException(422, "分类路径不在当前目录的可选范围内")
    if body.grade < limit.minimum:
        raise HTTPException(422, f"级别低于该路径的最低 {limit.minimum} 级")
    rows = {r.id: r for r in task.rows}
    reviewed, skipped = [], {}
    for row_id in dict.fromkeys(body.rows):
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
            if candidate.path != body.path or candidate.grade != body.grade:
                skipped[row_id] = "候选与所选分类不一致"
            elif candidate.reference:
                skipped[row_id] = "仅标准参考需逐条核对"
            else:
                change = ReviewRequest(
                    version=len(row.history),
                    term=row.term,
                    reason=body.reason,
                    choice=0,
                )
                try:
                    updated = store(request).review_record(task.id, row_id, change)
                except Conflict:
                    skipped[row_id] = "记录已更新"
                except (LookupError, ValueError):
                    skipped[row_id] = "无法复核"
                else:
                    rows[row_id] = updated
                    reviewed.append(updated)
    return BatchReviewResult(reviewed=reviewed, skipped=skipped)


@router.get("/api/tasks/{task_id}/export", response_class=Response)
def export(
    request: Request,
    task_id: int,
    rows: str | None = Query(default=None, pattern=r"^\d+(,\d+)*$"),
) -> Response:
    """导出字段核对结果 XLSX；rows 为来源序号列表时只导出所选字段"""
    task = task_or_404(request, task_id)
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
