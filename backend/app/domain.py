"""领域模型：字段元数据、目录、候选、判定状态和人工复核

两阶段判定在此收口。业务术语确认后才查规则，候选唯一且不是参考时为已匹配，
多候选、同名召回或仅有最低参考时待复核，人工复核另存历史，不覆盖系统判定。
本模块不依赖 HTTP、存储或模型接口
"""

import unicodedata
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, computed_field

CELL_TEXT = r"^[^\x00-\x08\x0b\x0c\x0e-\x1f\uFFFE\uFFFF]*$"
Required = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256, pattern=CELL_TEXT)
]
Description = Annotated[str, StringConstraints(max_length=2000, pattern=CELL_TEXT)]
Grade = Annotated[int, Field(ge=1, le=5)]


class Metadata(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int = Field(gt=0)
    table: Required
    tableNote: Description
    code: Required
    note: Description


class Candidate(BaseModel):
    path: Required
    grade: Grade
    source: Required
    reference: bool = False


class StandardField(BaseModel):
    tableName: Required
    name: Required
    source: Required
    dataType: Required
    unit: str
    description: str
    purpose: str
    caution: str = ""


class StandardReference(BaseModel):
    id: Required
    path: Required
    minimumGrade: Grade
    note: Description
    source: Required


class GradeFactor(BaseModel):
    name: Required
    description: Description
    criteria: Description
    source: Required


class ImportanceReference(BaseModel):
    grade: Literal[1, 4]
    scenario: Required
    source: Required


class Catalog(BaseModel):
    version: str
    rules: dict[str, list[Candidate]]
    fields: dict[str, StandardField] = Field(default_factory=dict)
    standardReferences: list[StandardReference] = Field(default_factory=list)
    gradeFactors: list[GradeFactor] = Field(default_factory=list)
    importanceReferences: list[ImportanceReference] = Field(default_factory=list)
    # 按表所属业务环节给出的最低参考，键为表标识。只说明表的业务环节，不核对字段本身
    tableReferences: dict[str, Candidate] = Field(default_factory=dict)
    # SL 323 附录 B 字段索引，字段标识对应首次定义它的标准字段键
    fieldIndex: dict[str, str] = Field(default_factory=dict)
    # 从两份标准派生的字段级规则，键为标准字段键。只对本表定义的字段生效，见 ADR 0006
    fieldRules: dict[str, Candidate] = Field(default_factory=dict)
    # 标准只给最低参考、未明确具体级别时采信的人工级别，键为表 A.1 路径，见 ADR 0007
    adoptedGrades: dict[str, Candidate] = Field(default_factory=dict)


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=0)
    term: Required
    reason: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=500, pattern=CELL_TEXT),
    ]
    choice: int | None = Field(default=None, ge=0, strict=True)


class Review(BaseModel):
    term: str
    reason: str
    choice: Candidate | None
    time: datetime
    # 采纳模型建议时记录模型和提示版本，人工自行判断时为空
    adopted: str = ""


class RecordRow(Metadata):
    original: str
    term: str
    termSource: str
    candidates: list[Candidate]
    relatedTerm: str = ""
    result: Candidate | None
    status: Literal["待确认", "待复核", "已匹配", "已复核"]
    history: list[Review]

    @computed_field
    @property
    def reason(self) -> Literal["", "仅标准参考", "同名候选", "多条规则", "无适用规则"]:
        # 由候选推导，旧任务快照无需迁移。仅待复核行有原因，写库时排除
        if self.status != "待复核":
            return ""
        if not self.candidates:
            return "无适用规则"
        if self.relatedTerm:
            return "同名候选"
        if all(c.reference for c in self.candidates):
            return "仅标准参考"
        return "多条规则"


def term_key(value: str) -> str:
    key = "".join(unicodedata.normalize("NFKC", value).split())
    return key.translate(str.maketrans({"—": "-", "–": "-"}))


def decide(
    field: Metadata,
    original: str,
    source: str,
    catalog: Catalog,
    history: list[Review],
    field_name: str = "",
) -> RecordRow:
    last = history[-1] if history else None
    term = last.term if last else original
    candidates = catalog.rules.get(term_key(term), []) if term else []
    related = ""
    key = f"{field.table}.{field.code}".upper()
    standard = catalog.fields.get(key)
    # 派生依据是字段所在的标准表，等价映射或人工改过的术语不适用
    if (
        term
        and not candidates
        and key in catalog.fieldRules
        and standard
        and term_key(term) == term_key(f"{standard.tableName}-{standard.name}")
    ):
        candidates = [catalog.fieldRules[key]]
    # 仅使用标准字段名召回，不从任意术语截取后缀。同名不证明业务对象相同
    elif term and not candidates:
        if field_name:
            candidates = catalog.rules.get(term_key(field_name), [])
            if candidates:
                related = field_name
        # 规则库无完整术语时才附上表级参考，与同名候选并列由人工选择
        stage = catalog.tableReferences.get(field.table.upper())
        if stage:
            candidates = [*candidates, stage]
    # 更改术语后只考虑新一轮的选择，不沿用上次复核的结论
    selected = last.choice if last else None
    result = selected or (candidates[0] if len(candidates) == 1 and not related else None)
    if selected:
        status = "已复核"
    elif not term:
        status = "待确认"
    elif result is None or result.reference:
        status = "待复核"
    else:
        status = "已匹配"
    return RecordRow(
        **field.model_dump(),
        original=original,
        term=term,
        termSource=source,
        candidates=candidates,
        result=result,
        relatedTerm=related,
        status=status,
        history=history,
    )


def revise(
    row: RecordRow,
    request: ReviewRequest,
    catalog: Catalog,
    proposed: Candidate | None = None,
    adopted: str = "",
) -> RecordRow:
    """人工复核。proposed 是人工采纳的模型分类分级建议，不在候选中时由调用方传入"""
    choice = proposed
    if proposed is not None:
        if request.term != row.term:
            raise ValueError("建议不属于当前术语")
    elif request.choice is not None:
        if request.term != row.term or request.choice >= len(row.candidates):
            raise ValueError("候选不属于当前术语")
        choice = row.candidates[request.choice]
    elif request.term == row.term:
        raise ValueError("请选择候选或修改术语")
    review = Review(
        term=request.term,
        reason=request.reason.strip(),
        choice=choice,
        time=datetime.now(UTC),
        adopted=adopted,
    )
    field = Metadata.model_validate(row.model_dump(include=set(Metadata.model_fields)))
    return decide(
        field,
        row.original,
        row.termSource
        if choice
        else f"人工采纳模型术语建议 · {adopted}"
        if adopted
        else "人工修正",
        catalog,
        [*row.history, review],
        row.relatedTerm if choice else "",
    )
