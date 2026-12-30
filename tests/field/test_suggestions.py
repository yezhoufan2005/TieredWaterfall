"""模型建议契约：请求和输出的结构校验"""

import pytest
from pydantic import ValidationError

from backend.app.domain import Metadata
from backend.app.suggestions import Assessment, Proposal, Request


def test_proposal_requires_in_scope_evidence_and_valid_grade():
    request = Request(
        field=Metadata(id=1, table="T", tableNote="", code="C", note=""),
        term="合成术语",
        evidence={"A": "合成条目"},
    )
    data = {
        "path": "示例路径",
        "grade": 2,
        "classification_reason": "对象属性",
        "grading_reason": "适用场景",
    }
    request.validate_proposal(Proposal(**data, evidence_ids=["A"]))
    with pytest.raises(ValueError, match="未提供的证据"):
        request.validate_proposal(Proposal(**data, evidence_ids=["B"]))
    for invalid in ({"grade": 6}, {"grade": True}, {"evidence_ids": []}, {"grading_reason": ""}):
        with pytest.raises(ValidationError):
            Proposal.model_validate({**data, "evidence_ids": ["A"], **invalid})


def test_assessment_cannot_approve_on_behalf_of_human():
    with pytest.raises(ValidationError):
        Assessment.model_validate({"status": "已复核"})
    with pytest.raises(ValidationError):
        Assessment(status="修订")
    assert Assessment(status="人工复核", feedback="缺少规模").feedback == "缺少规模"
