"""模型建议的契约。模型输出只是建议，须经人工采纳才成为复核结论"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .domain import CELL_TEXT, Grade, Metadata, Required

PROMPT_VERSION = "assist-v6"

# 提示要求理由不超过 200 字，上限留出余量，避免模型略超即整行失败
Reason = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000, pattern=CELL_TEXT)
]


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: Required
    grade: Grade
    classification_reason: Reason
    grading_reason: Reason
    evidence_ids: list[Required] = Field(min_length=1)


class TermProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    term: Required
    reason: Reason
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
    status: Literal["通过", "修订", "人工复核", "未审查"]
    # 通过时模型常输出空字符串
    feedback: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""

    @model_validator(mode="after")
    def check_feedback(self):
        if self.status != "通过" and not self.feedback:
            raise ValueError("未通过审查时必须说明原因")
        return self


class ModelSettings(BaseModel):
    """外发范围与预算开关，保存在本机库"""

    model_config = ConfigDict(extra="forbid")
    disclosure: Literal["宽松", "严格"] = "宽松"
    budgetEnabled: bool = False
    dailyTokens: int = Field(default=2_000_000, ge=1_000, le=10**10)
    taskTokens: int = Field(default=500_000, ge=1_000, le=10**10)
    concurrency: int = Field(default=8, ge=1, le=8)


class Basis(BaseModel):
    # 建议针对的行版本和术语。行被复核或改术语后，旧建议自动失效
    version: int
    term: str


class Suggestion(BaseModel):
    stage: Literal["术语", "分类分级"]
    basis: Basis
    term: TermProposal | None = None
    proposal: Proposal | None = None
    # 建议与现有候选的路径和级别相同时，记录候选序号
    candidate: int | None = None
    assessment: Assessment | None = None
    rounds: int = 1
    error: str = ""
    model: str
    disclosure: Literal["宽松", "严格"]
    promptVersion: str = PROMPT_VERSION
    tokens: int = 0
    cachedTokens: int = 0
    time: datetime
