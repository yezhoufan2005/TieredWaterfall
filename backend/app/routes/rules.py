"""规则路由：字段级项目规则与报告级项目规则的批准、停用与影响预评估"""

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from ..assist import allowed_paths
from ..catalog import CATALOG
from ..domain import ProjectRule, Required, term_key
from ..reporting import (
    ReportRule,
    ReportRuleDisableRequest,
    ReportRuleRequest,
    RuleImpact,
    RuleImpactReport,
    rule_conflicts,
    rule_matches_report,
)
from ..store import Conflict
from .common import store, task_or_404
from .tasks import Text

router = APIRouter()


class ApproveRequest(BaseModel):
    """从已复核字段批准项目规则。批准人和依据必须由人填写，模型建议不能自行入库"""

    model_config = ConfigDict(extra="forbid")
    version: int = 0
    scope: Text
    reason: Text
    approver: Required


class DisableRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    by: Required
    reason: Text


@router.get("/api/report-rules")
def list_report_rules(request: Request, demo: bool = False) -> list[ReportRule]:
    return store(request).report_rules(demo)


@router.post("/api/report-rules/preview")
def preview_report_rule(request: Request, body: ReportRuleRequest) -> RuleImpact:
    """按现有报告上下文预评估新规则的潜在命中，不写入规则或报告"""
    rule = ReportRule(
        id=0,
        name=body.name,
        factor=body.factor,
        match=body.match,
        effect=body.effect,
        reason=body.reason,
        standard=body.standard,
        approver=body.approver,
        approvedAt=datetime.now(UTC),
        origin=body.origin,
        demo=body.demo,
    )
    matched: list[RuleImpactReport] = []
    for summary in store(request).list_reports(100000):
        if summary.demo != body.demo:
            continue
        report = store(request).get_report(summary.id)
        task = store(request).get_task(report.taskId) if report is not None else None
        if report is not None and task is not None and rule_matches_report(rule, report, task.rows):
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
    existing, _ = store(request).active_report_rules(body.demo)
    return RuleImpact(
        factor=body.factor,
        match=body.match,
        effect=body.effect,
        demo=body.demo,
        matchedReports=matched,
        matchedCount=len(matched),
        conflicts=rule_conflicts(rule, existing),
    )


@router.post("/api/report-rules", status_code=201)
def approve_report_rule(request: Request, body: ReportRuleRequest) -> ReportRule:
    """人工批准报告级项目规则，只影响之后新建的报告任务"""
    try:
        return store(request).add_report_rule(body)
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/api/report-rules/{rule_id}/disable")
def disable_report_rule(
    request: Request, rule_id: int, body: ReportRuleDisableRequest
) -> ReportRule:
    try:
        return store(request).disable_report_rule(rule_id, body)
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, "报告级项目规则不存在") from exc


@router.get("/api/rules")
def list_rules(request: Request, demo: bool = False) -> list[ProjectRule]:
    return store(request).rules(demo)


@router.post("/api/tasks/{task_id}/rows/{row_id}/rules", status_code=201)
def approve_rule(request: Request, task_id: int, row_id: int, body: ApproveRequest) -> ProjectRule:
    """把字段的人工复核结论批准为项目规则，对新任务中确认为同一术语的字段生效"""
    task = task_or_404(request, task_id)
    row = next((r for r in task.rows if r.id == row_id), None)
    if row is None:
        raise HTTPException(404, "未找到该字段")
    if len(row.history) != body.version:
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
        return store(request).add_rule(
            {
                "term": row.term,
                "path": choice.path,
                "grade": choice.grade,
                "demo": task.catalog.base == CATALOG.version,
                "scope": body.scope,
                "reason": body.reason,
                "approver": body.approver,
                "origin": origin,
            }
        )
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/api/rules/{rule_id}/disable")
def disable_rule(request: Request, rule_id: int, body: DisableRequest) -> ProjectRule:
    try:
        return store(request).disable_rule(rule_id, body.by, body.reason)
    except LookupError as exc:
        raise HTTPException(404, "规则不存在") from exc
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
