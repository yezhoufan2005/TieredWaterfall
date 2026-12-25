"""领域模型：字段元数据、目录、候选、判定状态和人工复核

两阶段判定在此收口。业务术语确认后才查规则，候选唯一且不是参考时为已匹配，
多候选、同名召回或仅有最低参考时待复核；任务启用业务倾向且有对应倾向时按倾向匹配。
人工批准的项目规则优先于规则库。
人工复核另存历史，不覆盖系统判定。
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


class Tendencies(BaseModel):
    """从开发集人工结果聚合的业务倾向，只在与标准不冲突处生效，见 ADR 0008

    倾向带主观性，单独保存，任务创建时选择是否并入快照。启用后排在规则库和标准派生规则之后
    """

    version: Required
    # 推导所用的目录版本。目录重建后字段与参考可能变化，须重新推导
    baseCatalog: Required
    # 标准字段键对应的倾向，含随表主体的辅助字段和表级倾向展开到的字段，只对本表定义的字段生效
    fields: dict[str, Candidate] = Field(default_factory=dict)
    # 业务术语对应的倾向，主要覆盖按字段索引等价映射得到术语的扩展表字段
    terms: dict[str, Candidate] = Field(default_factory=dict)
    # 表 A.1 路径的常用级别倾向，启用时并入 adoptedGrades，供模型建议取常用级别
    grades: dict[str, Candidate] = Field(default_factory=dict)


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
    # 只在启用业务倾向的任务快照中出现，目录文件本身不含倾向
    tendencies: Tendencies | None = None
    # 经人工批准的项目扩展规则，键为规范化业务术语。建任务时并入快照，见 ADR 0009
    projectRules: dict[str, Candidate] = Field(default_factory=dict)

    @property
    def base(self) -> str:
        # 去掉业务倾向、项目规则后缀后的目录版本
        return self.version.split("+", 1)[0]


class ProjectRule(BaseModel):
    """项目扩展库中的一条规则。只能由人工从已复核字段批准，不改规则库原件

    停用后不再并入新任务，已建任务的快照不受影响。不提供重新启用，需要时重新批准
    """

    id: int
    term: str
    path: str
    grade: Grade
    # 演示规则只并入演示任务，真实规则只并入真实任务，互不混入
    demo: bool
    scope: str
    reason: str
    approver: str
    approvedAt: datetime
    # 批准时所依据的任务、字段与复核记录
    origin: str
    disabledAt: datetime | None = None
    disabledBy: str = ""
    disabledReason: str = ""

    def candidate(self) -> Candidate:
        return Candidate(
            path=self.path,
            grade=self.grade,
            source=f"项目扩展规则 #{self.id} · {self.approver} 于 {self.approvedAt:%Y-%m-%d} 批准",
        )


def with_project_rules(catalog: Catalog, rules: list[ProjectRule], revision: int) -> Catalog:
    """把生效的项目规则并入任务目录。无生效规则时原样返回，版本不变"""
    if not rules:
        return catalog
    return catalog.model_copy(
        update={
            "version": f"{catalog.version}+rules-r{revision}",
            "projectRules": {term_key(r.term): r.candidate() for r in rules},
        }
    )


def with_tendencies(catalog: Catalog, tendencies: Tendencies) -> Catalog:
    """生成启用业务倾向的任务目录。版本带倾向版本，使快照、缓存和导出可区分"""
    if tendencies.baseCatalog != catalog.version:
        raise ValueError(f"业务倾向基于目录 {tendencies.baseCatalog}，与当前目录不符，请重新推导")
    return catalog.model_copy(
        update={
            "version": f"{catalog.version}+{tendencies.version}",
            "tendencies": tendencies,
            # 已有采信级别依据标准和学生决定，优先于倾向
            "adoptedGrades": {**tendencies.grades, **catalog.adoptedGrades},
        }
    )


def field_kind(name: str) -> str:
    """按 SL 323 字段名识别编码、时间、标志、备注等辅助字段，其余返回空串

    辅助字段本身不表达业务内容，表 A.1 也没有单列，业务倾向按其所在表归类
    """
    if name == "备注":
        return "备注"
    if name.endswith("标志"):
        return "标志"
    if name.endswith(("时间", "时间戳", "日期")):
        return "时间"
    if name.endswith(("编码", "站码", "代码", "特征码", "区划码")):
        return "编码"
    return ""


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
    # 人工批准的项目规则是针对该术语的明确决定，排在规则库之前，规则库原有候选仍列出备查
    project = catalog.projectRules.get(term_key(term)) if term else None
    related = ""
    tendency = None
    key = f"{field.table}.{field.code}".upper()
    standard = catalog.fields.get(key)
    if project:
        candidates = [project, *candidates]
    # 派生依据是字段所在的标准表，等价映射或人工改过的术语不适用
    elif (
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
        # 业务倾向排在规则库和标准派生规则之后。字段倾向只用于本表定义的字段，同派生规则
        if tendencies := catalog.tendencies:
            own = standard and term_key(term) == term_key(f"{standard.tableName}-{standard.name}")
            tendency = (tendencies.fields.get(key) if own else None) or tendencies.terms.get(
                term_key(term)
            )
            if tendency:
                candidates = [tendency, *candidates]
    # 更改术语后只考虑新一轮的选择，不沿用上次复核的结论
    selected = last.choice if last else None
    result = (
        selected
        or project
        or tendency
        or (candidates[0] if len(candidates) == 1 and not related else None)
    )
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
