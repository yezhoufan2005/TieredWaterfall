"""字段判定与复核。已确认术语是分类分级的前置条件。"""

import unicodedata
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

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


class Catalog(BaseModel):
    version: str
    rules: dict[str, list[Candidate]]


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


class RecordRow(Metadata):
    original: str
    term: str
    termSource: str
    candidates: list[Candidate]
    result: Candidate | None
    status: Literal["待确认", "待复核", "已匹配", "已复核"]
    history: list[Review]


def term_key(value: str) -> str:
    key = "".join(unicodedata.normalize("NFKC", value).split())
    return key.translate(str.maketrans({"—": "-", "–": "-"}))


def decide(
    field: Metadata, original: str, source: str, catalog: Catalog, history: list[Review]
) -> RecordRow:
    last = history[-1] if history else None
    term = last.term if last else original
    candidates = [
        item
        for key, options in catalog.rules.items()
        if term and term_key(key) == term_key(term)
        for item in options
    ]
    # 更改术语后只考虑新一轮的选择，不沿用上次复核的结论。
    selected = last.choice if last else None
    result = selected or (candidates[0] if len(candidates) == 1 else None)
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
        status=status,
        history=history,
    )


def revise(row: RecordRow, request: ReviewRequest, catalog: Catalog) -> RecordRow:
    choice = None
    if request.choice is not None:
        if request.term != row.term or request.choice >= len(row.candidates):
            raise ValueError("候选不属于当前术语")
        choice = row.candidates[request.choice]
    elif request.term == row.term:
        raise ValueError("请选择候选或修改术语")
    review = Review(
        term=request.term, reason=request.reason.strip(), choice=choice, time=datetime.now(UTC)
    )
    field = Metadata.model_validate(row.model_dump(include=set(Metadata.model_fields)))
    return decide(
        field,
        row.original,
        row.termSource if choice else "人工修正",
        catalog,
        [*row.history, review],
    )
