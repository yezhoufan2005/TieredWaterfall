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

from .documents import ParseJob, ReportDocument, document_evidence
from .domain import CELL_TEXT, Description, Grade, RecordRow, Required

ContextKind = Literal[
    "关联部门",
    "精度",
    "规模",
    "深度",
    "覆盖度",
    "重要性",
    "事件场景",
    "脱敏",
    "其他",
]
AssociationKind = Literal["同表关联", "跨表关联", "对象-位置", "对象-精度", "对象-时间", "其他"]
SharingScope = Literal["内部使用", "跨部门共享", "公开服务", "其他"]
ReleaseForm = Literal["原始明细", "汇总统计", "脱敏结果", "其他"]
ReportStatus = Literal["已匹配", "待复核", "已复核"]
AdjustmentEffect = Literal["提级", "降级候选", "转复核", "说明"]
EvidenceKind = Literal["字段", "规则", "标准", "上下文", "文档", "复核"]
ReportRuleFactor = Literal[
    "关联部门", "精度", "规模", "深度", "覆盖度", "重要性", "事件场景", "脱敏", "字段关联", "其他"
]
ReportRuleEffect = Literal["提级", "转复核", "说明"]


class ContextItem(BaseModel):
    """报告上下文项。值由人工或后续解析层提供，必须保留来源，系统不猜测"""

    model_config = ConfigDict(extra="forbid")
    kind: ContextKind
    value: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=500, pattern=CELL_TEXT),
    ]
    source: Description = ""


class SceneFactor(BaseModel):
    """场景画像中的单个定级要素，值由人工或后续解析层填写，保留来源"""

    model_config = ConfigDict(extra="forbid")
    value: Description = ""
    source: Description = ""


class SceneProfile(BaseModel):
    """报告场景画像，对应 SL/T 864 第 6.3 节定级要素"""

    model_config = ConfigDict(extra="forbid")
    coverage: SceneFactor = Field(default_factory=SceneFactor)
    precision: SceneFactor = Field(default_factory=SceneFactor)
    scale: SceneFactor = Field(default_factory=SceneFactor)
    depth: SceneFactor = Field(default_factory=SceneFactor)
    importance: SceneFactor = Field(default_factory=SceneFactor)


class ReportAssociation(BaseModel):
    """报告内字段关联，引用同一字段任务中的来源序号"""

    model_config = ConfigDict(extra="forbid")
    kind: AssociationKind
    rowIds: list[int] = Field(min_length=1, max_length=20)
    description: Description = ""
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
    sceneProfile: SceneProfile = Field(default_factory=SceneProfile)
    associations: list[ReportAssociation] = Field(default_factory=list, max_length=100)


class ReportRule(BaseModel):
    """人工批准的报告级项目规则，创建报告时冻结快照，停用不影响已建报告"""

    id: int
    name: Required
    factor: ReportRuleFactor
    match: Required
    effect: ReportRuleEffect
    reason: Required
    standard: Description = ""
    approver: Required
    approvedAt: datetime
    origin: Description = ""
    demo: bool = False
    disabledAt: datetime | None = None
    disabledBy: str = ""
    disabledReason: str = ""

    def evidence(self) -> "Evidence":
        return Evidence(
            kind="规则",
            ref=f"report-rule:{self.id}",
            label=self.name,
            detail=f"{self.factor} 命中“{self.match}”，效果：{self.effect}",
            source=self.standard or "报告级项目规则",
        )


class ReportRuleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Required
    factor: ReportRuleFactor
    match: Required
    effect: ReportRuleEffect
    reason: Required
    standard: Description = ""
    approver: Required
    origin: Description = ""
    demo: bool = Field(default=False, strict=True)


class ReportRuleDisableRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    by: Required
    reason: Required


class RuleDiff(BaseModel):
    """报告冻结规则快照与当前生效规则的差异"""

    frozenVersion: str
    currentVersion: str
    added: list[ReportRule] = Field(default_factory=list)
    removed: list[ReportRule] = Field(default_factory=list)
    unchanged: list[ReportRule] = Field(default_factory=list)
    changed: bool = False


class RulePreview(BaseModel):
    """按当前生效规则重新推导的报告结论预评估，不写入报告"""

    grade: int | None = None
    status: ReportStatus
    path: str = ""
    changedGrade: bool = False
    changedStatus: bool = False


class RuleDiffState(BaseModel):
    diff: RuleDiff
    preview: RulePreview
    note: str = "预评估按当前生效规则重新推导，不修改报告规则快照、复核历史和版本号"


class RuleImpactReport(BaseModel):
    id: int
    name: str
    status: str
    grade: int | None = None
    path: str = ""
    demo: bool = False


class RuleImpact(BaseModel):
    """新规则对现有报告的潜在影响预评估，不修改已有报告"""

    factor: ReportRuleFactor
    match: str
    effect: ReportRuleEffect
    demo: bool
    matchedReports: list[RuleImpactReport] = Field(default_factory=list)
    matchedCount: int = 0
    conflicts: list[ReportRule] = Field(default_factory=list)
    note: str = (
        "规则只影响之后新建的报告；预评估仅按现有报告上下文计算潜在命中，不修改规则快照和复核历史"
    )


def _rule_signature(rule: ReportRule) -> tuple:
    return (
        rule.name,
        rule.factor,
        rule.match,
        rule.effect,
        rule.reason,
        rule.standard,
        rule.approver,
        rule.origin,
        rule.demo,
    )


def diff_report_rules(
    frozen: list[ReportRule] | tuple[ReportRule, ...],
    current: list[ReportRule] | tuple[ReportRule, ...],
    frozen_version: str,
    current_version: str,
) -> RuleDiff:
    frozen_by_id = {rule.id: rule for rule in frozen}
    current_by_id = {rule.id: rule for rule in current}
    added = [rule for rule in current if rule.id not in frozen_by_id]
    unchanged = [
        rule
        for rule in current
        if rule.id in frozen_by_id
        and _rule_signature(rule) == _rule_signature(frozen_by_id[rule.id])
    ]
    removed = []
    for rule in frozen:
        if rule.id not in current_by_id or _rule_signature(rule) != _rule_signature(
            current_by_id[rule.id]
        ):
            removed.append(rule)
    added.sort(key=lambda item: item.id)
    removed.sort(key=lambda item: item.id)
    unchanged.sort(key=lambda item: item.id)
    return RuleDiff(
        frozenVersion=frozen_version,
        currentVersion=current_version,
        added=added,
        removed=removed,
        unchanged=unchanged,
        changed=bool(added or removed),
    )


def rule_matches_report(rule: ReportRule, report: "Report", rows: list[RecordRow]) -> bool:
    """规则是否命中报告；字段关联只计入通过引用、状态与表关系校验的条目，与结论推导一致"""
    items = list(report.metadata.context) + _scene_context(report.metadata)
    row_map = {row.id: row for row in rows}
    associations: list[str] = []
    for association in report.metadata.associations:
        if len(set(association.rowIds)) != len(association.rowIds) or len(association.rowIds) < 2:
            continue
        refs = [row_map.get(row_id) for row_id in association.rowIds]
        if any(row is None for row in refs):
            continue
        rows_ref = [row for row in refs if row is not None]
        if association.kind == "跨表关联" and len({row.table for row in rows_ref}) < 2:
            continue
        if any(row.status not in {"已匹配", "已复核"} or row.result is None for row in rows_ref):
            continue
        associations.append(f"{association.kind} {association.description}")
    return rule.disabledAt is None and _rule_matches(rule, items, associations)


def rule_conflicts(
    rule: ReportRule, existing: list[ReportRule] | tuple[ReportRule, ...]
) -> list[ReportRule]:
    match = rule.match.strip()
    return [
        item
        for item in existing
        if item.disabledAt is None
        and item.factor == rule.factor
        and item.effect != rule.effect
        and (match in item.match or item.match in match)
    ]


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
    # R6 冲突细分：提级冲突、转复核冲突；普通规则调整和说明规则为空
    conflictKind: Literal["提级冲突", "转复核冲突", "说明规则"] | None = None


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


MetadataField = Literal[
    "title",
    "reportType",
    "issuer",
    "issuedAt",
    "region",
    "period",
    "purpose",
    "sharingScope",
    "releaseForm",
    "description",
]
HintKind = Literal["元数据", "上下文", "章节", "表格"]


class TemplateItem(BaseModel):
    """模板中的结构检查项，关键词任一命中即视为已出现"""

    model_config = ConfigDict(extra="forbid")
    label: str
    keywords: list[str] = Field(min_length=1)


class ReportTemplate(BaseModel):
    """报告类型模板快照。保留版本和检查项，供已有报告按创建时的口径提示缺失项"""

    model_config = ConfigDict(extra="forbid")
    id: str
    version: str
    name: str
    reportTypes: list[str] = Field(min_length=1)
    description: str = ""
    requiredFields: list[MetadataField] = Field(default_factory=list)
    requiredContext: list[ContextKind] = Field(default_factory=list)
    expectedSections: list[TemplateItem] = Field(default_factory=list)
    expectedTables: list[TemplateItem] = Field(default_factory=list)


class TemplateHint(BaseModel):
    """模板缺失项提示，只作人工核对清单，不进入报告结论缺口或级别判定"""

    code: str
    kind: HintKind
    label: str
    message: str


class Report(BaseModel):
    id: int
    name: str
    metadata: ReportMetadata
    taskId: int
    catalogVersion: str
    rulesVersion: str = "report-v1"
    rules: list[ReportRule] = Field(default_factory=list)
    demo: bool = False
    version: int = 0
    createdAt: datetime
    conclusion: ReportConclusion
    history: list[ReportReview] = Field(default_factory=list)
    documents: list[ReportDocument] = Field(default_factory=list)
    parseJobs: list[ParseJob] = Field(default_factory=list)
    template: ReportTemplate | None = None
    templateHints: list[TemplateHint] = Field(default_factory=list)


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
    version: int = 0
    pendingRows: int = 0
    createdAt: datetime | None = None


def grade_level(grade: int | None) -> str:
    if grade is None:
        return ""
    if grade >= 5:
        return "核心数据"
    if grade == 4:
        return "重要数据"
    return "一般数据"


def report_fingerprint(
    metadata: ReportMetadata,
    rows: list[RecordRow],
    documents: list[ReportDocument] | tuple[ReportDocument, ...] = (),
) -> str:
    """字段结果、报告上下文和已关联文档的指纹，任一变化都使报告复核失效"""
    data = {
        "metadata": metadata.model_dump(mode="json"),
        "documents": [
            {"id": item.id, "filename": item.filename, "status": item.status} for item in documents
        ],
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


def _context_evidence(index: int, item: ContextItem, prefix: str = "context") -> Evidence:
    return Evidence(
        kind="上下文",
        ref=f"{prefix}:{index}",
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
    if item.kind == "覆盖度":
        return any(word in value for word in ("全国", "全流域", "跨流域", "跨省", "大范围"))
    if item.kind == "重要性":
        return value not in {"", "无", "一般", "低", "否"}
    if item.kind == "事件场景":
        return value not in {"", "无"}
    return False


def _scene_context(metadata: ReportMetadata) -> list[ContextItem]:
    """把场景画像转成与上下文项一致的证据输入，保留人工填写的来源"""
    profile = metadata.sceneProfile
    factors = [
        ("覆盖度", profile.coverage),
        ("精度", profile.precision),
        ("规模", profile.scale),
        ("深度", profile.depth),
        ("重要性", profile.importance),
    ]
    return [
        ContextItem(kind=kind, value=factor.value, source=factor.source or "报告场景画像")
        for kind, factor in factors
        if factor.value.strip()
    ]


def _association_matches(association: ReportAssociation) -> bool:
    return association.kind in {"跨表关联", "对象-位置", "对象-精度", "对象-时间"}


def _rule_matches(rule: ReportRule, items: list[ContextItem], associations: list[str]) -> bool:
    match = rule.match.strip()
    if rule.factor == "字段关联":
        return any(match in value for value in associations)
    return any(item.kind == rule.factor and match in item.value for item in items)


def _derived_evidence(metadata: ReportMetadata) -> Evidence:
    return Evidence(
        kind="规则",
        ref="R4",
        label="衍生数据评估",
        detail=f"发布形式为“{metadata.releaseForm}”，按 SL/T 864 第 6.4 节评估相对原始数据的级别",
        source="SL/T 864—2026 第 6.4 节",
    )


class _Draft:
    """报告级结论草稿，各阶段依次补充证据、调整、缺口和复核标记"""

    def __init__(self, baseline_grade: int):
        self.baseline_grade = baseline_grade
        self.grade = baseline_grade
        self.evidence: list[Evidence] = []
        self.adjustments: list[Adjustment] = []
        self.gaps: list[str] = []
        self.needs_review = False
        self.amplified = False


def _check_associations(
    metadata: ReportMetadata, rows: list[RecordRow], draft: _Draft
) -> list[tuple[int, ReportAssociation, list[RecordRow]]]:
    """字段关联：引用缺失、引用未确认字段或关联类型与实际表关系冲突时进入复核"""
    row_map = {r.id: r for r in rows}
    valid: list[tuple[int, ReportAssociation, list[RecordRow]]] = []
    invalid = False
    for index, association in enumerate(metadata.associations):
        refs = [row_map.get(row_id) for row_id in association.rowIds]
        missing = [
            row_id for row_id, row in zip(association.rowIds, refs, strict=True) if row is None
        ]
        if missing:
            draft.gaps.append(f"字段关联 #{index + 1} 引用的字段不存在：{missing}")
            invalid = True
            continue
        rows_ref = [row for row in refs if row is not None]
        if len(set(association.rowIds)) != len(association.rowIds):
            draft.gaps.append(f"字段关联 #{index + 1} 引用了重复字段")
            invalid = True
            continue
        if len(rows_ref) < 2:
            draft.gaps.append(f"字段关联 #{index + 1} 需至少引用两个字段")
            invalid = True
            continue
        if association.kind == "跨表关联" and len({r.table for r in rows_ref}) < 2:
            draft.gaps.append(f"字段关联 #{index + 1} 标记为跨表关联，但引用字段属于同一张表")
            invalid = True
            continue
        if any(r.status not in {"已匹配", "已复核"} or r.result is None for r in rows_ref):
            draft.gaps.append(f"字段关联 #{index + 1} 引用了尚未确认分类分级的字段")
            invalid = True
            continue
        valid.append((index, association, rows_ref))
    if invalid:
        draft.needs_review = True
    return valid


def _amplify(
    metadata: ReportMetadata,
    task_id: int,
    valid_associations: list[tuple[int, ReportAssociation, list[RecordRow]]],
    draft: _Draft,
) -> list[ContextItem]:
    """R2 组合放大：上下文、场景画像和有效字段关联合并为一次提级，最多提一级

    返回合并后的上下文项，供后续报告级项目规则匹配使用
    """
    scene_items = _scene_context(metadata)
    context_items = list(metadata.context) + scene_items
    context_with_refs = [(f"context:{i}", item) for i, item in enumerate(metadata.context)] + [
        (f"scene:{i}", item) for i, item in enumerate(scene_items)
    ]
    matched = [(ref, item) for ref, item in context_with_refs if _amplify_matches(item)]
    amplifying_associations = [
        (index, association, rows_ref)
        for index, association, rows_ref in valid_associations
        if _association_matches(association)
    ]
    if matched or amplifying_associations:
        to_grade = min(5, draft.baseline_grade + 1)
        if to_grade > draft.baseline_grade:
            context_evidence = [
                _context_evidence(int(ref.split(":", 1)[1]), item, ref.split(":", 1)[0])
                for ref, item in matched
            ]
            association_evidence = [
                Evidence(
                    kind="上下文",
                    ref=f"association:{index}",
                    label=association.kind,
                    detail=(association.description or "字段关联")
                    + "（"
                    + "、".join(f"{r.table}.{r.code}" for r in rows_ref)
                    + "）",
                    source=association.source or "报告字段关联",
                )
                for index, association, rows_ref in amplifying_associations
            ]
            draft.evidence.extend(context_evidence)
            draft.evidence.extend(association_evidence)
            for _, _, rows_ref in amplifying_associations:
                draft.evidence.extend(_field_evidence(row, task_id) for row in rows_ref)
            draft.evidence.append(
                _standard_evidence(
                    "组合放大",
                    "定级要素达到一定条件时，应定较原级别更高级别",
                    "SL/T 864—2026 第 6.4 节 a)",
                )
            )
            draft.evidence.append(
                _rule_evidence("R2", "组合放大", "报告上下文或字段关联命中定级要素提级条件")
            )
            reasons = [item.kind for _, item in matched]
            reasons.extend(association.kind for _, association, _ in amplifying_associations)
            draft.adjustments.append(
                Adjustment(
                    ruleId="R2",
                    title="组合放大",
                    effect="提级",
                    fromGrade=draft.baseline_grade,
                    toGrade=to_grade,
                    reason="报告上下文、场景画像或字段关联命中组合放大条件：" + "；".join(reasons),
                    standard="SL/T 864—2026 第 6.4 节 a)",
                    evidence=[*context_evidence, *association_evidence],
                )
            )
            draft.grade = to_grade
            draft.amplified = True
    return context_items


def _apply_rules(
    rules: list[ReportRule] | tuple[ReportRule, ...],
    context_items: list[ContextItem],
    valid_associations: list[tuple[int, ReportAssociation, list[RecordRow]]],
    draft: _Draft,
) -> None:
    """报告级项目规则：仅使用报告创建时冻结的规则快照，不读取之后新增或停用的规则"""
    association_texts = [
        f"{association.kind} {association.description}" for _, association, _ in valid_associations
    ]
    matched_rules = [
        rule
        for rule in rules
        if rule.disabledAt is None and _rule_matches(rule, context_items, association_texts)
    ]
    if not matched_rules:
        return
    effects = {rule.effect for rule in matched_rules}
    draft.evidence.extend(rule.evidence() for rule in matched_rules)
    if len(effects) > 1:
        draft.needs_review = True
        draft.gaps.append("多条报告级项目规则效果冲突，需人工复核")
        if "提级" in effects:
            conflict_kind = "提级冲突"
            conflicting = "、".join(sorted(effects - {"提级"}))
            title = "提级规则冲突"
            detail = f"提级规则与{conflicting}规则同时命中"
        else:
            conflict_kind = "转复核冲突"
            conflicting = "、".join(sorted(effects - {"转复核"}))
            title = "转复核规则冲突"
            detail = f"转复核规则与{conflicting}规则同时命中"
        draft.adjustments.append(
            Adjustment(
                ruleId="R6",
                title=title,
                effect="转复核",
                fromGrade=draft.baseline_grade,
                toGrade=draft.grade,
                reason=detail,
                standard="SL/T 864—2026 第 7 章审核流程",
                evidence=[rule.evidence() for rule in matched_rules],
                conflictKind=conflict_kind,
            )
        )
    conflicting = len(effects) > 1
    for rule in matched_rules:
        if rule.effect == "提级":
            # 效果冲突时已转复核，不再自动提级；已提级过（如 R2 组合放大）不重复提级
            if not conflicting and not draft.amplified:
                to_grade = min(5, draft.baseline_grade + 1)
                draft.grade = max(draft.grade, to_grade)
                draft.amplified = True
            draft.adjustments.append(
                Adjustment(
                    ruleId=f"RP-{rule.id}",
                    title=rule.name,
                    effect="提级",
                    fromGrade=draft.baseline_grade,
                    toGrade=draft.grade,
                    reason=rule.reason,
                    standard=rule.standard or "人工批准的报告级项目规则",
                    evidence=[rule.evidence()],
                )
            )
        elif rule.effect == "转复核":
            draft.needs_review = True
            draft.gaps.append(f"报告级项目规则 {rule.id} 要求转复核")
            draft.adjustments.append(
                Adjustment(
                    ruleId=f"RP-{rule.id}",
                    title=rule.name,
                    effect="转复核",
                    fromGrade=draft.baseline_grade,
                    toGrade=draft.grade,
                    reason=rule.reason,
                    standard=rule.standard or "人工批准的报告级项目规则",
                    evidence=[rule.evidence()],
                )
            )
        else:
            draft.adjustments.append(
                Adjustment(
                    ruleId=f"RP-{rule.id}",
                    title=rule.name,
                    effect="说明",
                    fromGrade=draft.baseline_grade,
                    toGrade=draft.grade,
                    reason=rule.reason,
                    standard=rule.standard or "人工批准的报告级项目规则",
                    evidence=[rule.evidence()],
                    conflictKind="说明规则",
                )
            )


def _scene_conflict(metadata: ReportMetadata, draft: _Draft) -> None:
    """R3 场景冲突：公开服务与较高基线级别不匹配，转人工核对共享范围或脱敏"""
    if metadata.sharingScope == "公开服务" and draft.baseline_grade >= 3:
        draft.needs_review = True
        draft.gaps.append("公开服务与基线级别不匹配，需核对共享范围或脱敏")
        draft.evidence.append(
            _standard_evidence(
                "场景冲突",
                "公开服务与较高安全级别不匹配",
                "SL/T 864—2026 第 6.2 节表 2、第 6.4 节 b)",
            )
        )
        draft.adjustments.append(
            Adjustment(
                ruleId="R3",
                title="场景冲突",
                effect="转复核",
                fromGrade=draft.baseline_grade,
                toGrade=draft.grade,
                reason="公开服务与基线级别不匹配，需核对共享范围或脱敏",
                standard="SL/T 864—2026 第 6.2 节表 2、第 6.4 节 b)",
                evidence=[_rule_evidence("R3", "场景冲突", "公开服务与基线级别不匹配")],
            )
        )


def _desensitize_candidate(metadata: ReportMetadata, draft: _Draft) -> None:
    """R3 脱敏降级候选：只提出候选，不自动降级，需人工确认"""
    desensitized = [
        (i, item)
        for i, item in enumerate(metadata.context)
        if item.kind == "脱敏"
        or any(word in item.value for word in ("已脱敏", "去标识化", "匿名化", "删除关键字段"))
    ]
    if metadata.releaseForm == "脱敏结果" or desensitized:
        draft.needs_review = True
        draft.gaps.append("脱敏/去标识化衍生数据存在降级候选，需人工确认")
        draft.evidence.extend(_context_evidence(i, item) for i, item in desensitized)
        draft.evidence.append(
            _standard_evidence(
                "衍生数据降级候选",
                "脱敏、删除关键字段或去标识化后可评估降级",
                "SL/T 864—2026 第 6.4 节 b) 2)、3)",
            )
        )
        draft.adjustments.append(
            Adjustment(
                ruleId="R3",
                title="脱敏降级候选",
                effect="降级候选",
                fromGrade=draft.baseline_grade,
                toGrade=max(1, draft.baseline_grade - 1),
                reason="脱敏/去标识化衍生数据，可评估降级，需人工确认",
                standard="SL/T 864—2026 第 6.4 节 b) 2)、3)",
                evidence=[_context_evidence(i, item) for i, item in desensitized],
            )
        )


def _derived_note(metadata: ReportMetadata, draft: _Draft) -> None:
    """R4 衍生数据说明：汇总统计/脱敏结果均需按衍生数据评估"""
    if metadata.releaseForm in {"汇总统计", "脱敏结果"}:
        draft.evidence.append(_derived_evidence(metadata))
        draft.adjustments.append(
            Adjustment(
                ruleId="R4",
                title="衍生数据评估",
                effect="说明",
                fromGrade=draft.baseline_grade,
                toGrade=draft.grade,
                reason="发布形式为衍生数据，按 SL/T 864 第 6.4 节评估相对原始数据的级别",
                standard="SL/T 864—2026 第 6.4 节",
                evidence=[_derived_evidence(metadata)],
            )
        )


def conclude(
    metadata: ReportMetadata,
    rows: list[RecordRow],
    task_id: int,
    rules: list[ReportRule] | tuple[ReportRule, ...] = (),
    documents: list[ReportDocument] | tuple[ReportDocument, ...] = (),
) -> ReportConclusion:
    """按字段结果、报告上下文、场景画像和项目规则生成报告级结论。不修改字段结果"""
    confirmed = [r for r in rows if r.status in {"已匹配", "已复核"} and r.result is not None]
    pending = [r for r in rows if r.status in {"待确认", "待复核"}]
    gaps: list[str] = []
    if pending:
        gaps.append(f"存在 {len(pending)} 个待确认或待复核字段")
    if not confirmed:
        gaps.append("没有已确认分类分级的字段")
        evidence = [_field_evidence(r, task_id) for r in rows[:20]]
        for document in documents:
            evidence.extend(document_evidence(document))
            if document.status in {"解析失败", "需人工补录"}:
                gaps.append(f"文档“{document.filename}”{document.status}，需核对或补录")
        return ReportConclusion(
            path="",
            paths=[],
            grade=None,
            gradeLevel="",
            baselinePath="",
            baselineGrade=None,
            baselineLevel="",
            status="待复核",
            evidence=evidence,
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
    draft = _Draft(baseline_grade)
    draft.needs_review = bool(pending)
    if pending:
        draft.gaps.append(f"存在 {len(pending)} 个待确认或待复核字段")
    draft.evidence = [_field_evidence(r, task_id) for r in baseline_rows]
    for document in documents:
        draft.evidence.extend(document_evidence(document))
        if document.status in {"解析失败", "需人工补录"}:
            draft.gaps.append(f"文档“{document.filename}”{document.status}，需核对或补录")
    valid_associations = _check_associations(metadata, rows, draft)
    context_items = _amplify(metadata, task_id, valid_associations, draft)
    _apply_rules(rules, context_items, valid_associations, draft)
    _scene_conflict(metadata, draft)
    _desensitize_candidate(metadata, draft)
    _derived_note(metadata, draft)
    if mixed:
        draft.gaps.append("报告包含多个分类路径，当前主路径取最高级别字段路径，需确认报告主分类")
    if pending:
        draft.gaps.append(
            f"待确认 / 待复核字段：{', '.join(f'{r.table}.{r.code}' for r in pending[:10])}"
        )
    status: ReportStatus = "待复核" if draft.needs_review else "已匹配"
    return ReportConclusion(
        path=baseline_path,
        paths=paths,
        grade=draft.grade,
        gradeLevel=grade_level(draft.grade),
        baselinePath=baseline_path,
        baselineGrade=baseline_grade,
        baselineLevel=grade_level(baseline_grade),
        status=status,
        mixed=mixed,
        adjustments=draft.adjustments,
        evidence=draft.evidence,
        gaps=draft.gaps,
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
                "gaps": [*conclusion.gaps, "报告字段或上下文已更新，请重新复核报告"],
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
