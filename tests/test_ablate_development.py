"""开发集逐级对照的计数口径，使用合成行和合成建议"""

from backend.app.domain import Candidate, RecordRow
from scripts.ablate_development import agreement, outcomes

PATH = "水利业务数据 / 水文 / 实时"


def row(n: int, status: str, source: str = "", term_source: str = "SL 323") -> RecordRow:
    result = Candidate(path=PATH, grade=3, source=source) if status == "已匹配" else None
    return RecordRow(
        id=n,
        table="T",
        tableNote="",
        code=f"C{n}",
        note="",
        original="术语",
        term="术语",
        termSource=term_source,
        candidates=[result] if result else [],
        result=result,
        status=status,
        history=[],
    )


def suggestion(n: int, stage: str, status: str, grade: int = 3, error: str = "") -> dict:
    proposal = {"path": PATH, "grade": grade} if stage == "分类分级" else None
    return {
        "id": n,
        "suggestion": {
            "stage": stage,
            "error": error,
            "proposal": proposal,
            "tokens": 10,
            "assessment": {"status": status},
        },
    }


def test_outcomes_and_agreement():
    rows = [
        row(1, "已匹配", "标准派生 · 合成"),
        row(2, "已匹配", "业务倾向 · 合成"),
        row(3, "待复核"),
        row(4, "待复核"),
        row(5, "待确认"),
        row(6, "待复核"),
    ]
    items = [
        suggestion(3, "分类分级", "通过", 2),
        suggestion(4, "分类分级", "修订"),
        # 术语建议不产生分类分级，失败的建议不计
        suggestion(5, "术语", "通过"),
        suggestion(6, "分类分级", "通过", error="超时"),
    ]
    every = outcomes(rows, items, False)
    passed = outcomes(rows, items, True)
    assert set(every) == {1, 2, 3, 4} and set(passed) == {1, 2, 3}
    assert every[1][0] == "标准派生规则" and every[2][0] == "业务倾向" and every[3][0] == "模型建议"
    labels = {n: {"业务术语": "", "分类": PATH, "分级": "3级"} for n in range(1, 7)}
    # 第 5 行缺分级，不进入分母
    labels[5]["分级"] = ""
    report = agreement(every, labels, list(range(1, 7)))
    assert report["completed"]["hit"] == 4 and report["completed"]["total"] == 6
    assert report["joint"] == {"hit": 3, "total": 4, "rate": 0.75}
    assert report["labeled_joint"]["total"] == 5
    assert report["by_source"]["模型建议"]["grade"]["hit"] == 1
    # 分母限定在给定行，范围外的完成行不计入
    subset = agreement(every, labels, [1, 3])
    assert subset["completed"] == {"hit": 2, "total": 2, "rate": 1.0}
    assert subset["joint"]["total"] == 2
