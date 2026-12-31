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


# 裁定集合、逐级对照与命令行入口
def ladder_catalog():
    from backend.app.domain import Catalog, StandardField

    field = StandardField(
        tableName="示例表",
        name="水位",
        source="合成",
        dataType="N",
        unit="m",
        description="合成定义",
        purpose="合成用途",
    )
    return Catalog(
        version="ladder-v1",
        fields={"ST_EX_R.Z": field},
        # 规则库不匹配示例字段，让标准派生规则在 R2 生效
        rules={"其他术语": [Candidate(path=PATH, grade=3, source="规则")]},
        fieldRules={"ST_EX_R.Z": Candidate(path=PATH, grade=2, source="标准派生 · 合成证据")},
        tableReferences={"ST_EX_R": Candidate(path=PATH, grade=2, source="参考", reference=True)},
    )


LADDER_SOURCE = {
    2: {"表名": "ST_EX_R", "表描述": "", "字段名": "Z", "字段描述": ""},
    3: {"表名": "UNKNOWN_E", "表描述": "", "字段名": "X", "字段描述": ""},
    4: {"表名": "UNKNOWN_E", "表描述": "", "字段名": "Y", "字段描述": ""},
}

LADDER_LABELS = {
    2: {
        "表名": "ST_EX_R",
        "字段名": "Z",
        "业务术语": "示例表-水位",
        "分类": "水利基础数据-水利工程-水库",
        "分级": "3级",
    },
    3: {
        "表名": "UNKNOWN_E",
        "字段名": "X",
        "业务术语": "未知",
        "分类": "水利业务数据-水资源-水域岸线",
        "分级": "3级",
    },
    4: {
        "表名": "UNKNOWN_E",
        "字段名": "Y",
        "业务术语": "",
        "分类": "其他数据-其他数据-其他数据",
        "分级": "4级",
    },
}


def test_adjudicated_ids_counts_only_reviewed_rows():
    from scripts.ablate_development import adjudicated_ids
    from scripts.evaluate_model import record_rows

    catalog = ladder_catalog()
    rows = record_rows(LADDER_SOURCE, LADDER_SOURCE, catalog)
    # 第 2 行字段级裁定，第 3 行末级名称对应表 A.1，第 4 行未裁定
    assert adjudicated_ids(rows, LADDER_LABELS, catalog) == [2, 3]
    # 缺标签或标签不完整的行不算已裁定
    removed = {k: v for k, v in LADDER_LABELS.items() if k != 3}
    removed[4] = {"表名": "UNKNOWN_E", "字段名": "Y", "业务术语": "", "分类": "", "分级": ""}
    # 只给看第 2、4 行：第 3 行缺标签不计
    assert adjudicated_ids([rows[0], rows[2]], removed, catalog) == [2]


def test_ladder_reports_every_step_without_model_cache(tmp_path):
    from backend.app.domain import Tendencies
    from scripts.ablate_development import ladder

    catalog = ladder_catalog()
    tendencies = Tendencies(version="t-v1", baseCatalog="ladder-v1")
    report = ladder(
        LADDER_SOURCE,
        [2, 3, 4],
        catalog,
        tendencies,
        LADDER_LABELS,
        tmp_path / "missing-cache.jsonl",
    )
    assert report["catalog"] == "ladder-v1"
    assert report["rows"] == 3
    assert report["adjudicated_rows"] == 2
    assert report["source_adjudication"] == {
        "字段级标准证据裁定": 1,
        "末级名称对应表 A.1": 1,
        "未裁定": 1,
    }
    steps = report["steps"]
    assert set(steps) == {
        "R0 规则库精确术语",
        "R1 加字段标识等价映射",
        "R2 加标准派生字段规则",
        "R3 加业务倾向",
        "R2 + 模型建议（全部采用）",
        "R2 + 模型建议（仅审查通过）",
        "R3 + 模型建议（全部采用）",
        "R3 + 模型建议（仅审查通过）",
    }
    # 无缓存时模型各级没有建议，完成行数不高于规则级
    assert steps["R2 + 模型建议（全部采用）"]["model_rows"] == 0
    assert steps["R2 + 模型建议（全部采用）"]["tokens"] == 0
    # 第 2 行由标准派生规则匹配，只剩第 3、4 行待模型处理
    assert report["model_cache_missing"] == 2
    assert (
        steps["R2 加标准派生字段规则"]["original"]["completed"]["hit"]
        == steps["R2 + 模型建议（全部采用）"]["original"]["completed"]["hit"]
    )
    # 裁定口径只在已裁定行上统计
    assert steps["R2 加标准派生字段规则"]["adjudicated_only"]["completed"]["total"] == 2


def test_main_writes_ladder_report(tmp_path, monkeypatch, capsys):
    import json
    import sys

    from scripts import ablate_development

    materials = tmp_path / "materials"
    materials.mkdir()
    split = tmp_path / "split.json"
    split.write_text(json.dumps({"version": "v1", "partitions": {"development": [2, 3, 4]}}))
    catalog = tmp_path / "catalog.json"
    catalog.write_text(ladder_catalog().model_dump_json())
    tendencies = tmp_path / "tendencies.json"
    tendencies.write_text('{"version": "t-v1", "baseCatalog": "ladder-v1"}')
    cache = tmp_path / "cache.jsonl"
    source_rows = {**LADDER_SOURCE}
    for n, label in LADDER_LABELS.items():
        source_rows[n] = {
            **source_rows[n],
            **{k: v for k, v in label.items() if k in ("业务术语", "分类", "分级")},
        }
    source_rows[2]["字段描述"] = ""
    monkeypatch.setattr(ablate_development, "manual_rows", lambda path, columns: source_rows)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "ablate",
            "--materials",
            str(materials),
            "--split",
            str(split),
            "--catalog",
            str(catalog),
            "--tendencies",
            str(tendencies),
            "--cache",
            str(cache),
        ],
    )

    ablate_development.main()

    printed = json.loads(capsys.readouterr().out)
    assert printed["split"] == "v1" and printed["rows"] == 3
    reports = list((tmp_path / "reports").glob("*-dev-ladder.json"))
    assert len(reports) == 1
    assert json.loads(reports[0].read_text()) == printed
