"""仅定义模型适配器边界，模型输出不得直接变成已复核结果。"""

from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .domain import Grade, Metadata, Required


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: Required
    grade: Grade
    classification_reason: Required
    grading_reason: Required
    evidence_ids: list[Required] = Field(min_length=1)


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: Metadata
    term: Required
    evidence: dict[Required, Required] = Field(min_length=1)

    def validate_proposal(self, proposal: Proposal) -> None:
        if not set(proposal.evidence_ids) <= self.evidence.keys():
            raise ValueError("建议引用了未提供的证据")


class Assessment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["通过", "修订", "人工复核"]
    feedback: Required | None = None

    @model_validator(mode="after")
    def check_feedback(self):
        if self.status != "通过" and not self.feedback:
            raise ValueError("未通过审查时必须说明原因")
        return self


class SuggestionProvider(Protocol):
    def match(
        self, request: Request, candidate: Required
    ) -> Literal["同义", "不同义", "不确定"]: ...

    def suggest(self, request: Request, feedback: str | None = None) -> Proposal: ...

    def assess(self, request: Request, proposal: Proposal) -> Assessment: ...
