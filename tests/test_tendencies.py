"""业务倾向：判定顺序、开关、冲突检查与接口。全部为合成标准和标签，不读取真实材料"""

import json

import pytest
from fastapi.testclient import TestClient

from backend.app.api import create_app
from backend.app.catalog import classify
from backend.app.domain import (
    Candidate,
    Catalog,
    Metadata,
    StandardField,
    StandardReference,
    Tendencies,
    field_kind,
    term_key,
    with_tendencies,
)
from scripts.derive_tendencies import Derivation, label_path
from scripts.evaluate_model import prompt_catalog

REALTIME = "水利业务数据 / 水文 / 实时"
RESERVOIR = "水利基础数据 / 水利工程 / 水库"
PUMP = "水利基础数据 / 水利工程 / 泵站"
STATION = "水利基础数据 / 监测站（点） / 水文测站"


def field(table: str, name: str, chapter: str) -> StandardField:
    return StandardField(
        tableName=table,
        name=name,
        source=f"SL 323—2011 · 第 {chapter}.1 节 · 表 1",
        dataType="C(8)",
        unit="",
        description="",
        purpose="",
    )


def catalog() -> Catalog:
    references = [
        StandardReference(id=f"A{i}", path=p, minimumGrade=g, note="", source="表 A.1")
        for i, (p, g) in enumerate(((REALTIME, 2), (RESERVOIR, 3), (PUMP, 3), (STATION, 3)))
    ]
    stage = Candidate(path=REALTIME, grade=2, source="表 A.1 · 按所属表推定", reference=True)
    return Catalog(
        version="test-v1",
        rules={},
        fields={
            "ST_RIVER_R.Z": field("河道水情表", "水位", "6"),
            "ST_RIVER_R.TM": field("河道水情表", "时间", "6"),
            "ST_RIVER_R.STCD": field("河道水情表", "测站编码", "6"),
            "ST_PUMP_R.Q": field("泵站水情表", "抽水流量", "6"),
            "ST_PUMP_R.PNT": field("泵站水情表", "开机台数", "6"),
            "ST_RSVRFCCH_B.NORMZ": field("库（湖）站防洪指标表", "正常高水位", "5"),
            "ST_RSVRFCCH_B.DSFLZ": field("库（湖）站防洪指标表", "设计洪水位", "5"),
            "ST_RSVRFCCH_B.STCD": field("库（湖）站防洪指标表", "测站编码", "5"),
            "ST_STBPRP_B.MODITIME": field("测站基本属性表", "时间戳", "5"),
        },
        standardReferences=references,
        tableReferences={"ST_RIVER_R": stage},
        fieldIndex={"MODITIME": "ST_STBPRP_B.MODITIME"},
        fieldRules={"ST_RIVER_R.Z": Candidate(path=REALTIME, grade=2, source="标准派生")},
    )


def meta(n: int, table: str, code: str) -> Metadata:
    return Metadata(id=n, table=table, code=code, tableNote="", note="")


def tendencies(base: Catalog, **fields: Candidate) -> Tendencies:
    return Tendencies(version="tendency-test", baseCatalog=base.version, fields=fields)


def test_field_kind_recognises_auxiliary_fields():
    assert [field_kind(n) for n in ("时间戳", "测站编码", "水位标志", "备注", "水位")] == [
        "时间",
        "编码",
        "标志",
        "备注",
        "",
    ]


def test_tendency_matches_after_rules_and_only_when_enabled():
    base = catalog()
    tendency = Candidate(path=RESERVOIR, grade=3, source="业务倾向 · 示例")
    item = meta(1, "ST_RSVRFCCH_B", "NORMZ")
    assert classify(item, base).status == "待复核"
    enabled = with_tendencies(base, tendencies(base, **{"ST_RSVRFCCH_B.NORMZ": tendency}))
    assert enabled.version == "test-v1+tendency-test"
    row = classify(item, enabled)
    assert row.status == "已匹配" and row.result == tendency
    # 等价映射到同一标准字段的扩展表字段不使用字段倾向，与标准派生规则一致
    assert classify(meta(2, "ST_EXT_B", "NORMZ"), enabled).result is None
    # 规则库和标准派生规则优先于倾向
    enabled.rules[term_key("库（湖）站防洪指标表-正常高水位")] = [
        Candidate(path="甲", grade=2, source="规则")
    ]
    assert classify(item, enabled).result.path == "甲"
    river = with_tendencies(base, tendencies(base, **{"ST_RIVER_R.Z": tendency}))
    assert classify(meta(3, "ST_RIVER_R", "Z"), river).result.source == "标准派生"


def test_term_tendency_covers_mapped_fields():
    base = catalog()
    tendency = Candidate(path=STATION, grade=3, source="业务倾向 · 时间戳")
    t = Tendencies(version="t", baseCatalog=base.version, terms={"测站基本属性表-时间戳": tendency})
    row = classify(meta(1, "ST_EXT_E", "MODITIME"), with_tendencies(base, t))
    assert row.status == "已匹配" and row.result == tendency


def test_tendencies_must_match_catalog_version_and_keep_adopted_grades():
    base = catalog()
    with pytest.raises(ValueError, match="重新推导"):
        with_tendencies(base, Tendencies(version="t", baseCatalog="other"))
    base.adoptedGrades = {REALTIME: Candidate(path=REALTIME, grade=3, source="ADR 0007")}
    grades = {
        REALTIME: Candidate(path=REALTIME, grade=4, source="倾向"),
        PUMP: Candidate(path=PUMP, grade=4, source="倾向"),
    }
    enabled = with_tendencies(base, Tendencies(version="t", baseCatalog="test-v1", grades=grades))
    assert enabled.adoptedGrades[REALTIME].grade == 3 and enabled.adoptedGrades[PUMP].grade == 4


def labelled(base: Catalog, items: list[tuple[str, str, str, str]]):
    rows, labels = [], {}
    for n, (table, code, path, grade) in enumerate(items, 1):
        rows.append(classify(meta(n, table, code), base))
        labels[n] = {"业务术语": "", "分类": path, "分级": grade}
    return rows, labels


def test_derivation_rejects_conflicts_and_keeps_evidence():
    base = catalog()
    rows, labels = labelled(
        base,
        [
            # 库站防洪指标：表 A.1 水库示例含特征水位，人工归水库不冲突
            *[
                ("ST_RSVRFCCH_B", c, "水利基础数据-水利工程-水库", "3级")
                for c in ("NORMZ", "DSFLZ")
            ],
            ("ST_RSVRFCCH_B", "NORMZ", "水利基础数据-水利工程-水库", "3级"),
            *[("ST_RSVRFCCH_B", "STCD", "水利基础数据-水利工程-水库", "3级")] * 3,
            # 泵站水情：第 6 章观测表含流量要素，人工按对象归类与标准冲突
            *[("ST_PUMP_R", c, "水利基础数据-水利工程-泵站", "3级") for c in ("Q", "PNT", "Q")],
            # 河道水情：人工路径与按表类推定的参考冲突
            *[("ST_RIVER_R", "TM", "水利业务数据-水资源-水域岸线", "3级")] * 3,
            # 扩展表时间戳按字段索引映射，人工写法含空格和半角括号
            *[("ST_EXT_E", "MODITIME", "水利基础数据-监测站 (点)-水文测站", "3级")] * 3,
        ],
    )
    derivation = Derivation(base, rows, labels)
    result = derivation.derive()
    assert result.baseCatalog == base.version
    assert result.fields["ST_RSVRFCCH_B.NORMZ"].path == RESERVOIR
    assert "开发集人工 3/3 行" in result.fields["ST_RSVRFCCH_B.NORMZ"].source
    assert "ST_PUMP_R.Q" not in result.fields
    assert result.terms["测站基本属性表-时间戳"].path == STATION
    reasons = {i["subject"]: i["reason"] for i in derivation.rejected}
    assert "水文要素：流量" in reasons["ST_PUMP_R"]
    # 河道水情没有业务字段可归纳表倾向。编码随表主体 3/3，主体取标准参考；
    # 时间没有随表主体的证据，不生成倾向
    assert "ST_RIVER_R" not in reasons
    assert result.fields["ST_RIVER_R.STCD"].path == REALTIME
    assert "ST_RIVER_R.TM" not in result.fields


def test_derivation_requires_minimum_rows_and_share():
    base = catalog()
    rows, labels = labelled(
        base,
        [
            ("ST_RSVRFCCH_B", "NORMZ", "水利基础数据-水利工程-水库", "3级"),
            ("ST_RSVRFCCH_B", "DSFLZ", "水利基础数据-水利工程-水库", "3级"),
        ],
    )
    assert not Derivation(base, rows, labels).derive().fields


def test_label_path_normalises_spacing_and_aliases():
    assert label_path("水利基础数据-监测站 (点)-水文测站") == STATION
    assert label_path("水利业务数据-水资源-水域岸线") == "水利业务数据 / 河湖管理 / 水域岸线"


def test_prompt_catalog_reuses_cache_when_grades_unchanged():
    base = catalog()
    enabled = with_tendencies(base, tendencies(base))
    assert prompt_catalog(enabled) == base.version
    grades = {PUMP: Candidate(path=PUMP, grade=4, source="倾向")}
    changed = with_tendencies(base, Tendencies(version="t", baseCatalog="test-v1", grades=grades))
    assert prompt_catalog(changed) == changed.version


def test_api_switch_snapshots_tendencies(tmp_path):
    base = catalog()
    path, saved = tmp_path / "catalog.json", tmp_path / "tendencies.json"
    path.write_text(base.model_dump_json())
    tendency = Candidate(path=RESERVOIR, grade=3, source="业务倾向 · 示例")
    fields = [meta(1, "ST_RSVRFCCH_B", "NORMZ").model_dump()]
    with TestClient(create_app(tmp_path / "a.db", path, False, saved)) as client:
        assert client.get("/api/tendencies").json() == {
            "available": False,
            "version": "",
            "fields": 0,
            "terms": 0,
            "grades": 0,
            "issue": "未推导业务倾向",
        }
        request = {"name": "任务", "fields": fields, "tendencies": True}
        assert client.post("/api/tasks", json=request).status_code == 422
    saved.write_text(tendencies(base, **{"ST_RSVRFCCH_B.NORMZ": tendency}).model_dump_json())
    with TestClient(create_app(tmp_path / "b.db", path, False, saved)) as client:
        assert client.get("/api/tendencies").json()["fields"] == 1
        plain = client.post("/api/tasks", json={**request, "tendencies": False}).json()
        assert plain["rows"][0]["status"] == "待复核" and plain["catalog"]["tendencies"] is None
        task = client.post("/api/tasks", json=request).json()
        assert task["rows"][0]["status"] == "已匹配"
        assert task["catalog"]["version"].endswith("+tendency-test")
        demo = {**request, "demo": True}
        assert client.post("/api/tasks", json=demo).status_code == 422
        # 快照固定当时的倾向，之后改动倾向文件不影响已有任务
        saved.write_text(json.dumps({}))
        assert client.get(f"/api/tasks/{task['id']}").json()["rows"][0]["status"] == "已匹配"
    stale = Tendencies(version="t", baseCatalog="old").model_dump_json()
    saved.write_text(stale)
    with TestClient(create_app(tmp_path / "c.db", path, False, saved)) as client:
        assert "重新推导" in client.get("/api/tendencies").json()["issue"]


def test_experiment_export_keeps_only_aggregates(tmp_path):
    from scripts.export_experiments import summarise

    report = {
        "pipeline": {"stage2_completed": {"hit": 2, "total": 4, "rate": 0.5}},
        "classification": {"joint": {"hit": 1, "total": 3, "rate": 0.33}},
        "outcomes": {"待复核 · 失败": 1, "待复核 · 审查通过": 2},
        "variant": "baseline",
        "dirty": True,
        "duration_seconds": 0.04,
    }
    path = tmp_path / "report-dev-v6-skip-only.json"
    path.write_text(json.dumps(report))
    row = summarise(path)
    assert row["规则自动完成"] == "2/4" and row["模型-联合一致"] == "1/3"
    assert row["失败"] == 1 and row["代码未提交"] == "是" and row["耗时秒"] == ""
    assert row["变体"] == "baseline"
    del report["variant"]
    path.write_text(json.dumps(report))
    assert summarise(path)["变体"] == "skip-only"


def test_experiment_export_includes_rules_only_reports(tmp_path, monkeypatch):
    import sys

    from scripts import export_experiments

    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "rules.json").write_text(
        json.dumps(
            {
                "pipeline": {"term_confirmed": {"hit": 1, "total": 2, "rate": 0.5}},
                "variant": "rules-only",
            }
        )
    )
    output = tmp_path / "runs.csv"
    monkeypatch.setattr(
        sys, "argv", ["export_experiments", "--reports", str(reports), "--output", str(output)]
    )
    export_experiments.main()
    text = output.read_text(encoding="utf-8-sig")
    assert "rules.json" in text and "rules-only" in text and "1/2" in text
