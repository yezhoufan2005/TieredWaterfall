"""报告级分类分级：字段结果聚合、定级要素、场景规则与证据链

报告级结论以字段级判定结果为输入，不重复判定字段。基础规则遵循 SL/T 864—2026：
第 4 章 c) 就高从严、第 6.3 节定级要素、第 6.4 节衍生数据升降级、第 7 章流程。
报告级“密级”指 SL/T 864 的 1 至 5 级，不涉及国家秘密定密。
本模块只做确定性聚合，不依赖 HTTP、存储或模型接口
"""

import hashlib
import json
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .domain import CELL_TEXT, Description, Grade, RecordRow, Required

ContextKind = Literal[
    "关联部门",
    "精度",
    "规模",
    "深度",
    "覆盖度",
    "事件场景",
    "脱敏",
    "其他",
]
SharingScope = Literal["内部使用", "跨部门共享", "公开服务", "其他"]
ReleaseForm = Literal["原始明细", "汇总统计", "脱敏结果", "其他"]
ReportStatus = Literal["已匹配", "待复核", "已复核"]
AdjustmentEffect = Literal["提级", "降级候选", "转复核", "说明"]
EvidenceKind = Literal["字段", "规则", "标准", "上下文", "复核"]


class ContextItem(BaseModel):
    """报告上下文项。值由人工或后续解析层提供，必须保留来源，系统不猜测"""

    model_config = ConfigDict(extra="forbid")
    kind: ContextKind
    value: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=500, pattern=CELL_TEXT),
    ]
    source: Description = ""


class ReportMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Required
    reportType: Description = ""
    issuer: Description = ""
    issuedAt: Description = ""
    region: Description = ""
    period: Description = ""
    purpose: Description = ""
    sharingScope: SharingScope = "内部使用"
    releaseForm: ReleaseForm = "汇总统计"
    description: Description = ""
    context: list[ContextItem] = Field(default_factory=list, max_length=100)


class Evidence(BaseModel):
    kind: EvidenceKind
    ref: str
    label: str
    detail: str
    source: str = ""
    grade: Grade | None = None


class Adjustment(BaseModel):
    ruleId: str
    title: str
    effect: AdjustmentEffect
    fromGrade: int | None = None
    toGrade: int | None = None
    reason: str
    standard: str
    evidence: list[Evidence] = Field(default_factory=list)


class ReportConclusion(BaseModel):
    path: str
    paths: list[str] = Field(default_factory=list)
    grade: int | None = None
    gradeLevel: str = ""
    baselinePath: str = ""
    baselineGrade: int | None = None
    baselineLevel: str = ""
    status: ReportStatus
    mixed: bool = False
    adjustments: list[Adjustment] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)


class ReportReview(BaseModel):
    decision: Literal["确认", "调整", "转复核"]
    path: str
    grade: int | None = None
    reason: str
    reviewer: str
    time: datetime
    # 复核时字段结果的指纹；字段后续变化时报告结论需重新复核
    fieldFingerprint: str


class Report(BaseModel):
    id: int
    name: str
    metadata: ReportMetadata
    taskId: int
    catalogVersion: str
    demo: bool = False
    version: int = 0
    createdAt: datetime
    conclusion: ReportConclusion
    history: list[ReportReview] = Field(default_factory=list)


class ReportSummary(BaseModel):
    id: int
    name: str
    reportType: str = ""
    taskId: int
    catalogVersion: str
    demo: bool = False
    status: str
    grade: int | None = None
    gradeLevel: str = ""
    path: str = ""
    createdAt: datetime | None = None


def grade_level(grade: int | None) -> str:
    if grade is None:
        return ""
    if grade >= 5:
        return "核心数据"
    if grade == 4:
        return "重要数据"
    return "一般数据"


def report_fingerprint(metadata: ReportMetadata, rows: list[RecordRow]) -> str:
    """字段结果与报告上下文的指纹，任一变化都使报告复核失效"""
    data = {
        "metadata": metadata.model_dump(mode="json"),
        "rows": [
            {
                "id": row.id,
                "term": row.term,
                "status": row.status,
                "path": row.result.path if row.result else "",
                "grade": row.result.grade if row.result else None,
                "history": len(row.history),
            }
            for row in rows
        ],
    }
    text = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def _field_evidence(row: RecordRow, task_id: int) -> Evidence:
    result = row.result
    detail = f"{row.term or '术语未确认'} · {row.status}"
    if result:
        detail += f" · {result.path} · {result.grade} 级 · {result.source}"
    return Evidence(
        kind="字段",
        ref=f"task:{task_id}/row:{row.id}",
        label=f"{row.table}.{row.code}",
        detail=detail,
        source=row.termSource,
        grade=result.grade if result else None,
    )


def _context_evidence(index: int, item: ContextItem) -> Evidence:
    return Evidence(
        kind="上下文",
        ref=f"context:{index}",
        label=item.kind,
        detail=item.value,
        source=item.source or "报告上下文",
    )


def _standard_evidence(label: str, detail: str, source: str) -> Evidence:
    return Evidence(kind="标准", ref=source, label=label, detail=detail, source=source)


def _rule_evidence(rule_id: str, title: str, detail: str) -> Evidence:
    return Evidence(kind="规则", ref=rule_id, label=title, detail=detail)


def _amplify_matches(item: ContextItem) -> bool:
    value = item.value
    if item.kind == "关联部门":
        return value not in {"无", "单一部门", "本部门"}
    if item.kind == "精度":
        return any(word in value for word in ("高精度", "精确", "高分辨率", "米级", "厘米"))
    if item.kind == "规模":
        return any(word in value for word in ("大规模", "海量", "100亿", "1000TB", "千万", "亿条"))
    if item.kind == "深度":
        return any(word in value for word in ("深度关联", "多维", "融合", "挖掘"))
    if item.kind == "事件场景":
        return value != "无"
    return False


def _derived_evidence(metadata: ReportMetadata) -> Evidence:
    return Evidence(
        kind="规则",
        ref="R4",
        label="衍生数据评估",
        detail=f"发布形式为“{metadata.releaseForm}”，按 SL/T 864 第 6.4 节评估相对原始数据的级别",
        source="SL/T 864—2026 第 6.4 节",
    )


def conclude(metadata: ReportMetadata, rows: list[RecordRow], task_id: int) -> ReportConclusion:
    """按字段结果和报告上下文生成报告级结论。不修改字段结果"""
    confirmed = [r for r in rows if r.status in {"已匹配", "已复核"} and r.result is not None]
    pending = [r for r in rows if r.status in {"待确认", "待复核"}]
    gaps: list[str] = []
    if pending:
        gaps.append(f"存在 {len(pending)} 个待确认或待复核字段")
    if not confirmed:
        gaps.append("没有已确认分类分级的字段")
        return ReportConclusion(
            path="",
            paths=[],
            grade=None,
            gradeLevel="",
            baselinePath="",
            baselineGrade=None,
            baselineLevel="",
            status="待复核",
            evidence=[_field_evidence(r, task_id) for r in rows[:20]],
            gaps=gaps,
        )

    baseline_grade = max(r.result.grade for r in confirmed)
    baseline_rows = [r for r in confirmed if r.result.grade == baseline_grade]
    baseline_path = baseline_rows[0].result.path
    # 按级别从高到低列出报告内出现的全部路径，路径去重
    paths = sorted(
        {r.result.path for r in confirmed},
        key=lambda p: (-max(r.result.grade for r in confirmed if r.result.path == p), p),
    )
    mixed = len(paths) > 1
    evidence = [_field_evidence(r, task_id) for r in baseline_rows]
    adjustments: list[Adjustment] = []
    current_grade = baseline_grade
    needs_review = bool(pending)

    # R2 组合放大：命中的上下文项合并为一条提级，最多提一级，避免重复叠加
    matched = [(i, item) for i, item in enumerate(metadata.context) if _amplify_matches(item)]
    if matched:
        to_grade = min(5, baseline_grade + 1)
        if to_grade > baseline_grade:
            evidence.extend(_context_evidence(i, item) for i, item in matched)
            evidence.append(
                _standard_evidence(
                    "组合放大",
                    "定级要素达到一定条件时，应定较原级别更高级别",
                    "SL/T 864—2026 第 6.4 节 a)",
                )
            )
            evidence.append(_rule_evidence("R2", "组合放大", "报告上下文命中定级要素提级条件"))
            adjustments.append(
                Adjustment(
                    ruleId="R2",
                    title="组合放大",
                    effect="提级",
                    fromGrade=baseline_grade,
                    toGrade=to_grade,
                    reason="报告上下文命中组合放大条件：" + "；".join(i.kind for _, i in matched),
                    standard="SL/T 864—2026 第 6.4 节 a)",
                    evidence=[_context_evidence(i, item) for i, item in matched],
                )
            )
            current_grade = to_grade

    # R3 场景冲突：公开服务与较高基线级别不匹配，转人工核对共享范围或脱敏
    if metadata.sharingScope == "公开服务" and baseline_grade >= 3:
        needs_review = True
        gaps.append("公开服务与基线级别不匹配，需核对共享范围或脱敏")
        evidence.append(
            _standard_evidence(
                "场景冲突",
                "公开服务与较高安全级别不匹配",
                "SL/T 864—2026 第 6.2 节表 2、第 6.4 节 b)",
            )
        )
        adjustments.append(
            Adjustment(
                ruleId="R3",
                title="场景冲突",
                effect="转复核",
                fromGrade=baseline_grade,
                toGrade=current_grade,
                reason="公开服务与基线级别不匹配，需核对共享范围或脱敏",
                standard="SL/T 864—2026 第 6.2 节表 2、第 6.4 节 b)",
                evidence=[_rule_evidence("R3", "场景冲突", "公开服务与基线级别不匹配")],
            )
        )

    # R3 脱敏降级候选：只提出候选，不自动降级，需人工确认
    desensitized = [
        (i, item)
        for i, item in enumerate(metadata.context)
        if item.kind == "脱敏"
        or any(word in item.value for word in ("已脱敏", "去标识化", "匿名化", "删除关键字段"))
    ]
    if metadata.releaseForm == "脱敏结果" or desensitized:
        needs_review = True
        gaps.append("脱敏/去标识化衍生数据存在降级候选，需人工确认")
        evidence.extend(_context_evidence(i, item) for i, item in desensitized)
        evidence.append(
            _standard_evidence(
                "衍生数据降级候选",
                "脱敏、删除关键字段或去标识化后可评估降级",
                "SL/T 864—2026 第 6.4 节 b) 2)、3)",
            )
        )
        adjustments.append(
            Adjustment(
                ruleId="R3",
                title="脱敏降级候选",
                effect="降级候选",
                fromGrade=baseline_grade,
                toGrade=max(1, baseline_grade - 1),
                reason="脱敏/去标识化衍生数据，可评估降级，需人工确认",
                standard="SL/T 864—2026 第 6.4 节 b) 2)、3)",
                evidence=[_context_evidence(i, item) for i, item in desensitized],
            )
        )

    # R4 衍生数据说明：汇总统计/脱敏结果均需按衍生数据评估
    if metadata.releaseForm in {"汇总统计", "脱敏结果"}:
        evidence.append(_derived_evidence(metadata))
        adjustments.append(
            Adjustment(
                ruleId="R4",
                title="衍生数据评估",
                effect="说明",
                fromGrade=baseline_grade,
                toGrade=current_grade,
                reason="发布形式为衍生数据，按 SL/T 864 第 6.4 节评估相对原始数据的级别",
                standard="SL/T 864—2026 第 6.4 节",
                evidence=[_derived_evidence(metadata)],
            )
        )

    if mixed:
        gaps.append("报告包含多个分类路径，当前主路径取最高级别字段路径，需确认报告主分类")
    if pending:
        gaps.append(f"待确认/待复核字段：{', '.join(f'{r.table}.{r.code}' for r in pending[:10])}")
    status: ReportStatus = "待复核" if needs_review else "已匹配"
    return ReportConclusion(
        path=baseline_path,
        paths=paths,
        grade=current_grade,
        gradeLevel=grade_level(current_grade),
        baselinePath=baseline_path,
        baselineGrade=baseline_grade,
        baselineLevel=grade_level(baseline_grade),
        status=status,
        mixed=mixed,
        adjustments=adjustments,
        evidence=evidence,
        gaps=gaps,
    )


def apply_review(
    conclusion: ReportConclusion,
    history: list[ReportReview],
    fingerprint: str,
) -> ReportConclusion:
    """把最近一次人工复核应用到自动结论。字段结果变化后复核失效，重新待复核"""
    if not history:
        return conclusion
    last = history[-1]
    if last.fieldFingerprint != fingerprint:
        return conclusion.model_copy(
            update={
                "status": "待复核",
                "gaps": [*conclusion.gaps, "字段结果已更新，请重新复核报告"],
            }
        )
    if last.decision == "转复核":
        return conclusion.model_copy(update={"status": "待复核"})
    return conclusion.model_copy(
        update={
            "path": last.path,
            "grade": last.grade,
            "gradeLevel": grade_level(last.grade),
            "status": "已复核",
        }
    )


class ReportReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=0)
    decision: Literal["确认", "调整", "转复核"]
    path: str = ""
    grade: int | None = None
    reason: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=500, pattern=CELL_TEXT),
    ]
    reviewer: Required


class ReportMetadataRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=0)
    metadata: ReportMetadata


def make_review(
    request: ReportReviewRequest,
    conclusion: ReportConclusion,
    fingerprint: str,
) -> ReportReview:
    if request.decision == "确认":
        if conclusion.grade is None:
            raise ValueError("没有可确认的报告结论")
        path, grade = conclusion.path, conclusion.grade
    elif request.decision == "调整":
        if not request.path or request.grade is None:
            raise ValueError("调整时需提供分类路径和级别")
        path, grade = request.path, request.grade
    else:
        path, grade = conclusion.path, conclusion.grade
    if grade is not None and not 1 <= grade <= 5:
        raise ValueError("级别应为 1 至 5")
    return ReportReview(
        decision=request.decision,
        path=path,
        grade=grade,
        reason=request.reason.strip(),
        reviewer=request.reviewer,
        time=datetime.now(UTC),
        fieldFingerprint=fingerprint,
    )
