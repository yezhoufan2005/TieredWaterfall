"""目录构建与规则判定：合成标准页和规则表，不读取真实材料"""

import hashlib
import json
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from backend.app.api import create_app
from backend.app.catalog import classify
from backend.app.domain import (
    Candidate,
    Catalog,
    GradeFactor,
    ImportanceReference,
    Metadata,
    StandardField,
    StandardReference,
)
from scripts.audit_materials import RULE_COLUMNS
from scripts.build_catalog import (
    TABLE_PATHS,
    apply_published_review,
    field_rules,
    import_rules,
    load_references,
    table_references,
)
from scripts.diagnose_development import diagnose
from scripts.sl323 import field_index, parse_standard


def workbook(path, *rows):
    book = Workbook()
    book.active.title = "业务术语"
    for row in [(), RULE_COLUMNS, *rows]:
        book.active.append(row)
    book.save(path)


def test_rule_index_retains_rows_and_distinct_grades(tmp_path):
    path = tmp_path / "rules.xlsx"
    workbook(
        path,
        ("Ａ — 水位", "2级", "甲", "乙"),
        (),
        ("A-水位", "2级", "甲", "乙"),
        ("A-水位", "3级", "甲", "乙"),
        ("A-水位", "2级", "甲", "丙"),
    )
    rules, originals, raised = import_rules(path)
    assert list(originals) == [3, 5, 6, 7] and not raised
    first, second, third = rules["A-水位"]
    assert "第 3 行「Ａ — 水位」" in first.source and "第 5 行" in first.source
    assert first.path == second.path != third.path
    assert first.grade != second.grade


def test_rule_paths_follow_standard_and_grades_respect_minimums(tmp_path):
    path = tmp_path / "rules.xlsx"
    workbook(
        path,
        ("堤防名称", "2级", "基础数据", "水利工程", "堤防"),
        ("堤防长度", "2级", "基础数据", "水利工程", "堤防"),
        ("堤防长度", "3级", "基础数据", "水利工程", "堤防"),
        ("站址", "3级", "基础数据", "监测站(点)", "水文测站"),
        ("监测点名称", "3级", "基础数据", "监测站 (点)", "供 （取） 水量监测点"),
        ("会议纪要", "2级", "行政管理数据", "综合办公", "会议"),
    )
    # 不给最低参考时只统一写法，级别保持原值
    rules, _, raised = import_rules(path)
    assert rules["堤防名称"][0].path == "水利基础数据 / 水利工程 / 堤防"
    assert rules["堤防名称"][0].grade == 2 and not raised
    assert rules["站址"][0].path == "水利基础数据 / 监测站（点） / 水文测站"
    # 合并去重表层级内带空格的写法去掉空白后与表 A.1 一致
    assert rules["监测点名称"][0].path == "水利基础数据 / 监测站（点） / 供（取）水量监测点"
    assert rules["会议纪要"][0].path == "管理数据 / 综合办公 / 会议"
    minimums = {"水利基础数据 / 水利工程 / 堤防": 3}
    rules, _, raised = import_rules(path, minimums)
    assert [item["row"] for item in raised] == [3, 4]
    assert rules["堤防名称"][0].grade == 3 and "原 2 级" in rules["堤防名称"][0].source
    assert "按标准取 3 级" in rules["堤防名称"][0].source
    # 提级后路径与级别相同的规则行合并为一条候选，来源逐行保留
    (merged,) = rules["堤防长度"]
    assert "第 4 行「堤防长度」原 2 级；第 5 行「堤防长度」 · " in merged.source


@pytest.mark.parametrize(
    "row",
    [
        ("示例", "6级", "甲"),
        ("示例", "2级", "甲", None, "乙"),
        ("示例", "2级", "甲", None, None, None, None, "3级(99)"),
    ],
)
def test_unusable_rule_stops_build(tmp_path, row):
    path = tmp_path / "rules.xlsx"
    workbook(path, row)
    with pytest.raises(ValueError, match="第 3 行"):
        import_rules(path)


def synthetic_pages():
    # 模拟续表无表头、序号跳跃及空行，不使用标准原文
    pages = {n: ("", []) for n in range(14, 103)}
    for n in range(103, 126):
        pages[n] = ("", [[["编号", "名称", "表标识" if n < 107 else "字段标识"]]])
    header = ["序号", "字段名", "字段标识", "类型及长度", "是否允许空值", "计量单位", "主键序号"]
    for i in range(1, 78):
        pages[103][1][0].append([str(i), f"示例{i}", f"ST_{i}", f"ST_01_{i}"])
        text = (
            f"5.{i} 示例{i}\n5.{i}.1 一般规定\n示例。\n表标识：ST_{i}。\n"
            f"表编号：ST_01_{i}。\n表{i} 示例表结构\n1 指标1 X1 N(4)\n"
        )
        pages[i + 13] = (text, [[header, ["1", "指标1", "X1", "N(4)", "", "", ""]]])
        if i == 77:
            # X5 的单位落在空值列，X6 的单位记法与附录 B 不同，X7 的附录条目属于表 1
            pages[91] = (
                "3 指标2 X2 N(3)\n5 指标5 X5 N(4)\n6 指标6 X6 N(4)\n7 指标7 X7 N(5)\n",
                [
                    [
                        ["3", "指标2", "X2", "N(3)", "", "m3", ""],
                        ["4", "", "", "", "", "", ""],
                        ["5", "指标5", "X5", "N(4)", "m", "", ""],
                        ["6", "指标6", "X6", "N(4)", "", "104m3", ""],
                        ["7", "指标7", "X7", "N(5)", "", "", ""],
                    ]
                ],
            )
        n = 91 if i == 77 else i + 13
        pages[n] = (pages[n][0] + "表结构各字段描述如下：\n指标1：定义。\n", pages[n][1])
    for i in range(1, 430):
        unit = "万m3" if i == 6 else ""
        owner = "ST_01_1" if i == 7 else "ST_01_77"
        pages[107][1][0].append([str(i), f"指标{i}", f"X{i}", "N(4)", unit, "", owner])
    return pages


def test_grid_continuation_and_appendix_checks():
    pages = synthetic_pages()
    fields, report = parse_standard(pages)
    assert len(fields) == 81 and len(report) == 77
    assert fields["ST_77.X1"].description == "定义。"
    value = fields["ST_77.X2"]
    assert value.unit == "m³" and value.caution and "PDF 第 91 页" in value.source
    # 错列单位和附录漏列单位只记入报告，不阻断术语确认
    assert fields["ST_77.X5"].unit == "m" and not fields["ST_77.X5"].caution
    assert fields["ST_77.X6"].unit == "10⁴m³" and not fields["ST_77.X6"].caution
    # 附录 B 条目属于其他表时只描述那张表，本表按正文
    assert fields["ST_77.X7"].dataType == "N(5)" and not fields["ST_77.X7"].caution
    issues = report[-1]["issues"]
    assert any("空行" in issue for issue in issues)
    assert any("上一序号" in issue for issue in issues)
    assert any("空值列" in issue for issue in issues)
    assert any("附录 B 未列计量单位" in issue for issue in issues)
    assert any("附录 B 条目属于 ST_01_1" in issue for issue in issues)
    # 字段索引列混入英文名末字母时仍按表编号定位
    pages[107][1][0][2][6] = "gST_01_77"
    index = field_index(pages)
    assert index["X2"] == "ST_77.X2" and index["X7"] == "ST_1.X7"
    pages[107][1][0][2][6] = "无法识别"
    with pytest.raises(ValueError, match="字段索引"):
        field_index(pages)
    pages[103][1][0][1][2] = "ST_UNKNOWN"
    with pytest.raises(ValueError, match="附录 A"):
        parse_standard(pages)


def test_published_review_renames_and_settles_cautions():
    fields, report = parse_standard(synthetic_pages())
    review = {
        "fields": {
            "ST_77.X1": {"name": "新指标1", "note": "字段名按发布版"},
            "ST_77.X2": {"caution": "类型无法确定：发布版两处相同"},
        }
    }
    apply_published_review(fields, report, review)
    assert fields["ST_77.X1"].name == "新指标1" and "发布版核对" in fields["ST_77.X1"].source
    assert fields["ST_77.X2"].caution == "类型无法确定：发布版两处相同"
    assert sum("发布版核对" in issue for issue in report[-1]["issues"]) == 2
    # 发布版能消解的类型差异放行
    apply_published_review(fields, report, {"fields": {"ST_77.X2": {"note": "发布版一致"}}})
    assert not fields["ST_77.X2"].caution
    # 差异已不存在或字段不在目录，说明核对数据过期
    with pytest.raises(ValueError, match="没有待核差异"):
        apply_published_review(fields, report, {"fields": {"ST_77.X2": {"note": "发布版一致"}}})
    with pytest.raises(ValueError, match="不在目录"):
        apply_published_review(fields, report, {"fields": {"ST_78.X1": {"note": "无"}}})


def test_missing_continuation_is_not_silently_dropped():
    pages = synthetic_pages()
    pages[91][1].clear()
    with pytest.raises(ValueError, match="网格与正文字段不一致"):
        parse_standard(pages)


def sample_catalog():
    standard = StandardField(
        tableName="示例表",
        name="水位",
        source="示例页",
        dataType="N(4)",
        unit="m",
        description="示例水位",
        purpose="示例",
    )
    candidate = Candidate(path="甲 / 乙", grade=3, source="示例行")
    return Catalog(version="test-v1", fields={"ST_EX_R.Z": standard}, rules={"水位": [candidate]})


def test_no_fallback_during_conflict_or_full_term_match():
    catalog = sample_catalog()
    meta = Metadata(id=1, table="st_ex_r", code="z", note="预报水位", tableNote="无")
    assert not classify(meta, catalog).candidates
    meta.note = "水位"
    catalog.rules["示例表-水位"] = [Candidate(path="丙", grade=2, source="示例")]
    assert classify(meta, catalog).result.grade == 2
    catalog.fields["ST_EX_R.Z"].caution = "类型待核对"
    assert classify(meta, catalog).status == "待确认"


def test_local_standard_references_are_typed_and_persisted(tmp_path):
    catalog = sample_catalog()
    catalog.standardReferences = [
        StandardReference(
            id="example",
            path="业务 / 水文 / 实时",
            minimumGrade=2,
            note="最低参考，不是最终级别",
            source="SL/T 864 · 表 A.1 · PDF 第 18 页",
        )
    ]
    catalog.gradeFactors = [
        GradeFactor(
            name="规模", description="数据量", criteria="达到参考阈值", source="附录 B · 表 B.1"
        )
    ]
    catalog.importanceReferences = [
        ImportanceReference(grade=4, scenario="经审核的合成重要性案例", source="附录 B.2")
    ]
    saved = Catalog.model_validate_json(catalog.model_dump_json())
    assert saved.standardReferences[0].minimumGrade == 2
    assert saved.gradeFactors[0].criteria == "达到参考阈值"
    assert saved.importanceReferences[0].grade == 4
    # 最低参考和定级要素只供核验，不能让无规则字段得到正式级别
    meta = Metadata(id=1, table="ST_EX_R", code="Q", note="无", tableNote="无")
    assert classify(meta, saved) == classify(meta, sample_catalog())


def test_table_reference_is_reviewable_and_never_overrides_rules():
    catalog = sample_catalog()
    stage = Candidate(path="业务 / 水文 / 实时", grade=2, source="表级参考", reference=True)
    catalog.tableReferences = {"ST_EX_R": stage}
    catalog.fields["ST_EX_R.H"] = catalog.fields["ST_EX_R.Z"].model_copy(update={"name": "水深"})
    # 规则库无条目时只给最低参考，仍待复核
    meta = Metadata(id=1, table="st_ex_r", code="h", note="", tableNote="")
    row = classify(meta, catalog)
    assert row.result == stage and row.status == "待复核"
    # 同名候选与表级参考并列，均需人工选择
    row = classify(meta.model_copy(update={"code": "z"}), catalog)
    assert row.candidates[-1] == stage and row.result is None and row.relatedTerm == "水位"
    catalog.rules["示例表-水位"] = [Candidate(path="丙", grade=3, source="示例")]
    row = classify(meta.model_copy(update={"code": "z"}), catalog)
    assert row.status == "已匹配" and stage not in row.candidates


def test_field_index_maps_undefined_fields_to_first_definition():
    catalog = sample_catalog()
    catalog.fieldIndex = {"Z": "ST_EX_R.Z"}
    catalog.rules["示例表-水位"] = [Candidate(path="丙", grade=2, source="示例")]
    # 非标准表与标准表中未定义的字段都按首次定义识别，表描述不参与核对
    for table in ("ST_EX_COPY", "ST_OTHER_R"):
        meta = Metadata(id=1, table=table, code="z", note="", tableNote="扩展表")
        row = classify(meta, catalog)
        assert row.term == "示例表-水位" and row.status == "已匹配"
        assert row.termSource.startswith("等价映射 · SL 323 附录 B 字段索引")
    # 字段描述不符或标准字段待核时不确认
    meta = Metadata(id=1, table="ST_EX_COPY", code="Z", note="流量", tableNote="")
    assert not classify(meta, catalog).term
    catalog.fields["ST_EX_R.Z"].caution = "类型待核对"
    assert not classify(meta.model_copy(update={"note": ""}), catalog).term
    assert not classify(meta.model_copy(update={"code": "Q"}), catalog).term


def test_table_references_follow_standard_chapters():
    # 第 6 章实时信息类和第 8 章统计信息类都归实时
    path = "水利业务数据 / 水文 / 实时"
    groups = [(c, n) for p, c, _, n in TABLE_PATHS if p == path]
    assert [c for c, _ in groups] == ["6", "8"]
    tables = [{"table": name, "chapter": f"{c}.1"} for c, names in groups for name in names]
    names = {name for _, n in groups for name in n}
    entry = {"id": "A1-047", "path": path, "minimumGrade": 2, "note": "", "source": "A.1"}
    stages = table_references(tables, [entry])
    assert set(stages) == names and all(c.reference and c.grade == 2 for c in stages.values())
    assert "第 8 章" in stages["ST_PDMMYAV_S"].source
    # 未录入参考条目时不生成，表所在章节变化时停止构建
    assert table_references(tables, []) == {}
    tables[0]["chapter"] = "7.1"
    with pytest.raises(ValueError, match="业务环节"):
        table_references(tables, [entry])


def test_development_diagnosis_separates_term_and_rule_gaps():
    catalog = sample_catalog()
    catalog.fields["ST_EX_R.Q"] = catalog.fields["ST_EX_R.Z"].model_copy(
        update={"name": "流量", "caution": "类型待核对"}
    )
    catalog.fields["ST_EX_R.W"] = catalog.fields["ST_EX_R.Z"].model_copy(update={"name": "水量"})
    rows = {
        1: ("ST_NEW_E", "Z"),
        2: ("ST_EX_R", "X"),
        3: ("ST_EX_R", "Q"),
        4: ("ST_EX_R", "Z"),
        5: ("ST_EX_R", "W"),
    }
    metadata = {
        n: {"表名": t, "表描述": "", "字段名": c, "字段描述": ""} for n, (t, c) in rows.items()
    }
    result = diagnose(metadata, [1, 2, 3, 4, 5], catalog)
    assert result["rows"] == 5
    assert result["buckets"] == {
        "术语 · 表不在标准目录": 1,
        "术语 · 表在目录但字段不在": 1,
        "术语 · 标准类型或单位待核": 1,
        "规则 · 仅字段名同名候选": 1,
        "规则 · 无适用规则": 1,
    }


def test_reference_data_must_match_source_hash(tmp_path):
    source = tmp_path / "standard.pdf"
    source.write_bytes(b"synthetic standard")
    data = tmp_path / "references.json"
    assert load_references(data, source) == {}
    entry = {"grade": 4, "scenario": "合成情形", "source": "附录 B.2"}
    data.write_text(json.dumps({"_source_sha256": "0" * 64, "importanceReferences": [entry]}))
    with pytest.raises(ValueError, match="SHA-256"):
        load_references(data, source)
    digest = hashlib.sha256(b"synthetic standard").hexdigest()
    data.write_text(json.dumps({"_source_sha256": digest, "importanceReferences": [entry]}))
    assert load_references(data, source)["_source_sha256"] == digest
    data.write_text(json.dumps({"_source_sha256": digest, "importanceReferences": [{"grade": 3}]}))
    with pytest.raises(ValueError):
        load_references(data, source)


def test_loaded_catalog_review_snapshot_and_export(tmp_path):
    catalog = sample_catalog()
    path = tmp_path / "catalog.json"
    path.write_text(catalog.model_dump_json())
    database = tmp_path / "tasks.db"
    fields = [
        {"id": i, "table": table, "code": code, "tableNote": "", "note": ""}
        for i, (table, code) in enumerate([("ST_EX_R", "Z"), ("DEMO_IRR", "IRNM")], 2)
    ]
    with TestClient(create_app(database, path)) as client:
        task = client.post("/api/tasks", json={"name": "合成样例", "fields": fields}).json()
        row, demo = task["rows"]
        assert not demo["term"] and not demo["candidates"]
        assert row["term"] == "示例表-水位" and row["relatedTerm"] == "水位"
        assert row["result"] is None and row["status"] == "待复核"
        sheet = load_workbook(BytesIO(client.get("/api/tasks/1/export").content)).active
        assert (
            sheet["K2"].value is None
            and sheet["N2"].value == "同名候选"
            and sheet["R2"].value == "水位"
            and "示例行" in sheet["S2"].value
        )
        assert (
            client.post("/api/tasks", json={"name": "样例", "fields": fields, "demo": True}).json()[
                "rows"
            ][1]["term"]
            == "灌区名称"
        )
    with TestClient(create_app(database)) as client:
        url = "/api/tasks/1/rows/2/reviews"
        choice = client.post(
            url, json={"version": 0, "term": row["term"], "choice": 0, "reason": "已核对用途"}
        ).json()
        assert choice["status"] == "已复核" and choice["relatedTerm"] == "水位"
        revised = client.post(
            url, json={"version": 1, "term": "水 位", "reason": "确认术语"}
        ).json()
        assert not revised["relatedTerm"] and revised["status"] == "已匹配"
        assert revised["result"]["source"] == "示例行"


def test_field_rules_derive_from_standard_elements_only():
    catalog = sample_catalog()
    hydro = Candidate(
        path="水利业务数据 / 水文 / 实时",
        grade=2,
        source="A.1 · 按所属表推定：第 6 章",
        reference=True,
    )
    catalog.tableReferences = {"ST_EX_R": hydro}
    catalog.fields["ST_EX_R.STCD"] = catalog.fields["ST_EX_R.Z"].model_copy(
        update={"name": "测站编码"}
    )
    catalog.fields["ST_EX_R.ICE"] = catalog.fields["ST_EX_R.Z"].model_copy(
        update={"name": "冰流量"}
    )
    catalog.fields["ST_EX_R.Q"] = catalog.fields["ST_EX_R.Z"].model_copy(
        update={"name": "流量", "caution": "待核"}
    )
    rules = field_rules(catalog)
    # 编码类字段和待核字段不派生，要素按顺序取第一个命中项
    assert set(rules) == {"ST_EX_R.Z", "ST_EX_R.ICE"}
    assert "「水位」" in rules["ST_EX_R.Z"].source and "「冰情」" in rules["ST_EX_R.ICE"].source
    assert rules["ST_EX_R.Z"].grade == 2 and not rules["ST_EX_R.Z"].reference
    assert "规则库无该路径，取最低参考" in rules["ST_EX_R.Z"].source
    # 规则库有同路径规则时取常用级别
    catalog.rules["其他"] = [Candidate(path=hydro.path, grade=3, source="规则")] * 2
    assert field_rules(catalog)["ST_EX_R.Z"].grade == 3


def test_field_rule_applies_to_own_table_and_yields_to_rule_library():
    catalog = sample_catalog()
    catalog.rules = {}
    rule = Candidate(path="水利业务数据 / 水文 / 实时", grade=2, source="标准派生")
    catalog.fieldRules = {"ST_EX_R.Z": rule}
    catalog.fieldIndex = {"Z": "ST_EX_R.Z"}
    meta = Metadata(id=1, table="st_ex_r", code="z", note="", tableNote="")
    row = classify(meta, catalog)
    assert row.status == "已匹配" and row.result == rule
    # 等价映射得到同一术语时不适用，派生依据是字段所在的标准表
    row = classify(meta.model_copy(update={"table": "ST_EX_COPY"}), catalog)
    assert row.term == "示例表-水位" and row.status == "待复核" and not row.candidates
    # 规则库有完整术语时以规则库为准
    catalog.rules["示例表-水位"] = [Candidate(path="丙", grade=3, source="规则")]
    assert classify(meta, catalog).result.path == "丙"
