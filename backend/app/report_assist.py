"""报告级模型辅助：从已解析的章节和表格抽取上下文与定级要素候选

模型只提出候选和解释，每条候选必须引用报告内证据；程序校验引用和取值，
人工采纳后才写入报告元数据并由规则重新推导级别。模型不直接修改报告级别。
本模块不依赖 HTTP 和存储，调用与落库由接口层和存储层负责
"""

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .assist import Assistant, Call, OutputError, Skip
from .domain import CELL_TEXT, Required
from .llm import ModelError, ServiceError
from .reporting import Report
from .suggestions import ModelSettings

PROMPT_VERSION = "report-assist-v1"

CandidateKind = Literal[
    "字段",
    "指标",
    "区域",
    "时间",
    "关联部门",
    "精度",
    "规模",
    "覆盖度",
    "深度",
    "重要性",
    "事件场景",
    "脱敏",
    "其他",
]

Reason = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500, pattern=CELL_TEXT)
]
Value = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=CELL_TEXT)
]

REPORT_STRICT_RULES = (
    "不发送原始上传文件，只发送内存中已解析的章节和表格摘录",
    "不发送报告标题、编制单位、用途和报告说明等自由文本",
    "章节只发送标题、页码和正文前 300 字",
    "表格只发送表名、表头和前 2 行",
    "字段只发送业务术语、分类路径、级别和状态，不发送字段描述",
    "不发送原始图片、OCR 原文或视觉模型生成的图片描述",
    "模型只提出候选和解释，不直接修改报告级别",
)

MAX_SECTIONS = 20
MAX_TABLES = 10
MAX_FIELDS = 30
LENIENT_SECTION_CHARS = 1200
STRICT_SECTION_CHARS = 300
LENIENT_TABLE_ROWS = 5
STRICT_TABLE_ROWS = 2


class ReportCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: CandidateKind
    value: Value
    reason: Reason
    evidence_ids: list[Required] = Field(min_length=1, max_length=10)


class ReportExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: Annotated[
        str, StringConstraints(strip_whitespace=True, max_length=1000, pattern=CELL_TEXT)
    ] = ""
    candidates: list[ReportCandidate] = Field(default_factory=list, max_length=30)


class ReportSuggestion(BaseModel):
    basisVersion: int = Field(ge=0)
    fingerprint: str
    summary: str = ""
    candidates: list[ReportCandidate] = Field(default_factory=list)
    model: str = ""
    disclosure: Literal["宽松", "严格"]
    promptVersion: str = PROMPT_VERSION
    tokens: int = 0
    cachedTokens: int = 0
    time: datetime
    error: str = ""


class ReportModelState(BaseModel):
    configured: bool
    model: str = ""
    host: str = ""
    promptVersion: str = PROMPT_VERSION
    settings: ModelSettings
    usedToday: int = 0
    reportUsed: int = 0
    budgetLeft: int | None = None
    valid: bool = False
    suggestion: ReportSuggestion | None = None
    strictRules: list[str] = Field(default_factory=list)


def _metadata_text(report: Report, settings: ModelSettings) -> str:
    meta = report.metadata
    parts = [
        f"报告类型：{meta.reportType or '未填写'}",
        f"共享范围：{meta.sharingScope}",
        f"发布形式：{meta.releaseForm}",
    ]
    if settings.disclosure == "宽松":
        if meta.title:
            parts.append(f"报告标题：{meta.title}")
        if meta.issuer:
            parts.append(f"编制单位：{meta.issuer}")
        if meta.issuedAt:
            parts.append(f"发布日期：{meta.issuedAt}")
        if meta.region:
            parts.append(f"区域：{meta.region}")
        if meta.period:
            parts.append(f"时间范围：{meta.period}")
        if meta.purpose:
            parts.append(f"用途：{meta.purpose}")
        if meta.description:
            parts.append(f"报告说明：{meta.description[:800]}")
    else:
        if meta.period:
            parts.append(f"时间范围：{meta.period}")
    return "；".join(parts)


def report_evidence(report: Report, rows, settings: ModelSettings) -> dict[str, str]:
    """按外发模式组装报告证据。没有可外发的章节或表格时跳过模型调用"""
    strict = settings.disclosure == "严格"
    has_sections = bool(
        report.documents
        and any(
            any(not (strict and section.origin in {"OCR", "视觉"}) for section in doc.sections)
            for doc in report.documents
            if doc.sections
        )
    )
    has_tables = bool(report.documents and any(doc.tables for doc in report.documents))
    if not has_sections and not has_tables:
        if strict and any(doc.sections for doc in report.documents):
            raise Skip(
                "严格模式不发送 OCR 原文或视觉模型生成的图片描述，且没有其他可外发章节或表格"
            )
        raise Skip("没有可外发的报告章节或表格，请先上传报告原文或结构化清单")
    evidence: dict[str, str] = {"M": f"报告元数据：{_metadata_text(report, settings)}"}
    section_chars = STRICT_SECTION_CHARS if strict else LENIENT_SECTION_CHARS
    table_rows = STRICT_TABLE_ROWS if strict else LENIENT_TABLE_ROWS
    section_index = 0
    table_index = 0
    for document in report.documents:
        # 严格模式先过滤 OCR/视觉章节再截断，避免前部被过滤内容挤占配额
        sections = (
            section
            for section in document.sections
            if not (strict and section.origin in {"OCR", "视觉"})
        )
        for section in sections:
            if section_index >= MAX_SECTIONS:
                break
            section_index += 1
            location = section.source or (
                f"第 {section.page} 页" if section.page else document.filename
            )
            heading = section.heading or "正文片段"
            text = section.text[:section_chars]
            if len(section.text) > section_chars:
                text += "…"
            evidence[f"D{section_index}"] = (
                f"章节：{heading}；位置：{location}；正文：{text or '无'}"
            )
        for table in document.tables[:MAX_TABLES]:
            table_index += 1
            if table_index > MAX_TABLES:
                break
            location = table.source or (f"第 {table.page} 页" if table.page else document.filename)
            body_rows = table.rows[:table_rows]
            header = " | ".join(table.headers) if table.headers else "无表头"
            body = " / ".join(" | ".join(cell) for cell in body_rows)
            evidence[f"T{table_index}"] = (
                f"表格：{table.caption or '未命名'}；位置：{location}；表头：{header}；"
                f"前 {len(body_rows)} 行：{body or '无'}"
            )
    if not strict:
        for index, row in enumerate(rows, 1):
            if index > MAX_FIELDS:
                break
            result = row.result
            evidence[f"F{index}"] = (
                f"字段：{row.table}.{row.code}；描述：{row.note or '无'}；术语：{row.term or '未确认'}；"
                f"分类路径：{result.path if result else '未形成'}；级别：{result.grade if result else '无'}；"
                f"状态：{row.status}"
            )
    else:
        for index, row in enumerate(rows, 1):
            if index > MAX_FIELDS:
                break
            result = row.result
            evidence[f"F{index}"] = (
                f"字段：{row.term or '未确认'}；分类路径：{result.path if result else '未形成'}；"
                f"级别：{result.grade if result else '无'}；状态：{row.status}"
            )
    return evidence


def _normalize(value: str) -> str:
    return "".join(value.split()).casefold()


def clean_extraction(extraction: ReportExtraction) -> ReportExtraction:
    seen: set[tuple[str, str]] = set()
    candidates = []
    for candidate in extraction.candidates:
        ids = [item.strip("[] ") for item in candidate.evidence_ids]
        key = (candidate.kind, _normalize(candidate.value))
        if key in seen:
            continue
        seen.add(key)
        candidates.append(candidate.model_copy(update={"evidence_ids": ids}))
    return extraction.model_copy(update={"candidates": candidates})


def check_extraction(extraction: ReportExtraction, evidence: dict[str, str]) -> str:
    for candidate in extraction.candidates:
        if not candidate.evidence_ids:
            return f"候选「{candidate.value}」未引用证据"
        missing = [item for item in candidate.evidence_ids if item not in evidence]
        if missing:
            return f"候选「{candidate.value}」引用了不存在的证据 {', '.join(missing)}"
        cited = " ".join(evidence[item] for item in candidate.evidence_ids)
        if _normalize(candidate.value) not in _normalize(cited):
            return f"候选「{candidate.value}」在引用的证据原文中找不到，不能确认取值"
    return ""


def suggest_report(
    report: Report,
    rows,
    settings: ModelSettings,
    call: Call,
) -> ReportSuggestion:
    """从报告章节和表格中抽取候选。证据或取值校验失败时重试一轮"""
    from .reporting import report_fingerprint

    evidence = report_evidence(report, rows, settings)
    assistant = Assistant(call)
    system = (
        "你是水利数据分类分级报告级辅助助手。请从给定报告证据中抽取上下文与定级要素候选，"
        "候选类型只能是：字段、指标、区域、时间、关联部门、精度、规模、覆盖度、深度、重要性、"
        "事件场景、脱敏、其他。value 必须使用所引用证据中直接出现的原文短语或数值，不得改写或编造；"
        "无法在原文中找到依据时不要输出候选。每条候选给出简短理由和 evidence_ids，"
        "evidence_ids 只能引用证据方括号中的编号。模型只提出候选，不给出报告级别，"
        "不猜测报告未写明的规模、精度、覆盖度或部门关系。"
        '只输出 JSON：{"summary": "概述", "candidates": [{"kind": "区域", "value": "原文短语", '
        '"reason": "依据", "evidence_ids": ["D1"]}]}'
    )
    user = f"外发模式：{settings.disclosure}\n\n证据：\n" + "\n".join(
        f"[{key}] {text}" for key, text in evidence.items()
    )
    feedback = ""
    extraction = ReportExtraction()
    try:
        for round_number in (1, 2):
            extraction = assistant.ask(ReportExtraction, system, user + feedback)
            extraction = clean_extraction(extraction)
            problem = check_extraction(extraction, evidence)
            if not problem:
                break
            if round_number == 2:
                raise OutputError(problem)
            feedback = f"\n\n上一次输出有误：{problem}。请改正后重新输出"
        return ReportSuggestion(
            basisVersion=report.version,
            fingerprint=report_fingerprint(report.metadata, rows, report.documents),
            summary=extraction.summary,
            candidates=extraction.candidates,
            model=assistant.model,
            disclosure=settings.disclosure,
            tokens=assistant.tokens,
            cachedTokens=assistant.cached_tokens,
            time=datetime.now(UTC),
        )
    except ServiceError:
        raise
    except (ModelError, OutputError) as error:
        return ReportSuggestion(
            basisVersion=report.version,
            fingerprint=report_fingerprint(report.metadata, rows, report.documents),
            model=assistant.model,
            disclosure=settings.disclosure,
            tokens=assistant.tokens,
            cachedTokens=assistant.cached_tokens,
            time=datetime.now(UTC),
            error=str(error),
        )


class ReportAdoptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=0)
    candidateIndex: int = Field(ge=0)
    reason: Required


class ReportCallRecord(BaseModel):
    reportId: int
    createdAt: datetime
    tokens: int
    model: str
    latencyMs: int
    system: str
    user: str
    reply: str


def adopt_candidate(
    metadata,
    candidate: ReportCandidate,
    suggestion: ReportSuggestion,
    reason: str,
):
    """把人工采纳的候选写入报告元数据或场景画像，保留模型与引用来源"""
    from .reporting import ContextItem, SceneFactor

    # 来源文本进入 SceneFactor/ContextItem 的 2000 字上限，证据编号过多时截断说明部分
    prefix = f"模型建议 · {suggestion.model} · {suggestion.promptVersion} · "
    tail = f" · 采纳理由：{reason}"
    ids = ", ".join(candidate.evidence_ids)
    budget = 2000 - len(prefix) - len(tail) - len("引用 ")
    if len(ids) > budget:
        ids = ids[: max(0, budget - 1)] + "…"
    source = f"{prefix}引用 {ids}{tail}"[:2000]
    meta = metadata.model_copy(deep=True)
    kind = candidate.kind
    value = candidate.value
    if kind in {"区域", "时间"}:
        field = "region" if kind == "区域" else "period"
        current = getattr(meta, field)
        merged = value if not current or value in current else f"{current}；{value}"
        # 合并后不能超过报告元数据字段上限，否则下一次读取会校验失败
        if len(merged) > 2000:
            raise ValueError(f"报告{kind}字段已达长度上限，无法合并候选")
        setattr(meta, field, merged)
        return meta
    scene_key = {
        "精度": "precision",
        "规模": "scale",
        "覆盖度": "coverage",
        "深度": "depth",
        "重要性": "importance",
    }.get(kind)
    if scene_key:
        profile = meta.sceneProfile
        current = getattr(profile, scene_key)
        if current.value and current.value != value:
            raise ValueError(f"场景画像“{kind}”已有取值“{current.value}”，请先调整上下文后再采纳")
        setattr(profile, scene_key, SceneFactor(value=value, source=source))
        return meta
    context_kind = (
        kind
        if kind
        in {"关联部门", "精度", "规模", "深度", "覆盖度", "重要性", "事件场景", "脱敏", "其他"}
        else "其他"
    )
    context_value = value if context_kind == kind else f"{kind}：{value}"
    if not any(item.kind == context_kind and item.value == context_value for item in meta.context):
        if len(meta.context) >= 100:
            raise ValueError("报告上下文已达 100 项上限，无法继续采纳候选")
        meta.context.append(ContextItem(kind=context_kind, value=context_value, source=source))
    return meta
