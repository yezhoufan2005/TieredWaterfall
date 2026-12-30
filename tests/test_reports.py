"""报告级最小闭环：就高基线、组合放大、待复核、场景冲突、复核与导出"""

import json
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from backend.app.api import create_app


def field(number, table, code, note=""):
    return {"id": number, "table": table, "tableNote": "", "code": code, "note": note}


def metadata(**overrides):
    base = {
        "title": "2024年示例水资源公报",
        "reportType": "年度水资源公报",
        "issuer": "示例水利局",
        "region": "示例流域",
        "period": "2024年",
        "sharingScope": "内部使用",
        "releaseForm": "原始明细",
        "context": [],
    }
    base.update(overrides)
    return base


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "tasks.db")) as session:
        yield session


def create_report(client, fields, **meta):
    response = client.post(
        "/api/reports",
        json={"name": "示例报告", "metadata": metadata(**meta), "fields": fields, "demo": True},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_report_baseline_and_evidence(client):
    report = create_report(
        client,
        [
            field(2, "DEMO_STATION", "STNM"),
            field(3, "DEMO_RAIN", "DRP"),
        ],
    )
    conclusion = report["conclusion"]
    assert conclusion["status"] == "已匹配"
    assert conclusion["grade"] == 3 and conclusion["gradeLevel"] == "一般数据"
    assert conclusion["baselineGrade"] == 3
    assert conclusion["path"] == "水利基础数据 / 监测站（点） / 水文测站"
    assert conclusion["mixed"] is True
    assert len(conclusion["paths"]) == 2
    assert any("多个分类路径" in gap for gap in conclusion["gaps"])
    assert any(
        item["kind"] == "字段" and item["ref"] == f"task:{report['taskId']}/row:2"
        for item in conclusion["evidence"]
    )
    listed = client.get("/api/reports").json()
    assert listed[0]["id"] == report["id"] and listed[0]["status"] == "已匹配"


def test_report_combination_amplification(client):
    report = create_report(
        client,
        [field(2, "DEMO_STATION", "STNM")],
        context=[{"kind": "关联部门", "value": "多个业务部门", "source": "报告说明"}],
    )
    conclusion = report["conclusion"]
    assert conclusion["grade"] == 4 and conclusion["gradeLevel"] == "重要数据"
    assert conclusion["baselineGrade"] == 3
    assert any(
        item["ruleId"] == "R2" and item["effect"] == "提级" for item in conclusion["adjustments"]
    )
    assert any(item["kind"] == "上下文" for item in conclusion["evidence"])


def test_report_pending_field_keeps_report_pending(client):
    report = create_report(client, [field(2, "DEMO_STATION", "STNM"), field(3, "UNKNOWN", "X")])
    conclusion = report["conclusion"]
    assert conclusion["status"] == "待复核"
    assert conclusion["grade"] == 3
    assert any("待确认或待复核字段" in gap for gap in conclusion["gaps"])


def test_report_public_scope_conflict_and_desensitized_candidate(client):
    public = create_report(
        client,
        [field(2, "DEMO_STATION", "STNM")],
        sharingScope="公开服务",
    )
    assert public["conclusion"]["status"] == "待复核"
    assert any(item["effect"] == "转复核" for item in public["conclusion"]["adjustments"])

    desensitized = create_report(
        client,
        [field(2, "DEMO_STATION", "STNM")],
        releaseForm="脱敏结果",
        context=[{"kind": "脱敏", "value": "已删除关键字段", "source": "报告说明"}],
    )
    assert desensitized["conclusion"]["status"] == "待复核"
    assert any(item["effect"] == "降级候选" for item in desensitized["conclusion"]["adjustments"])


def test_report_review_and_field_change_invalidates_review(client):
    report = create_report(client, [field(2, "DEMO_STATION", "STNM")])
    url = f"/api/reports/{report['id']}/reviews"
    reviewed = client.post(
        url,
        json={
            "version": 0,
            "decision": "确认",
            "reason": "报告范围与字段一致",
            "reviewer": "示例复核人",
        },
    )
    assert reviewed.status_code == 200, reviewed.text
    body = reviewed.json()
    assert body["conclusion"]["status"] == "已复核" and body["version"] == 1
    assert len(body["history"]) == 1
    # 字段任务变化后，原报告复核失效，重新提示待复核
    task_id = report["taskId"]
    changed = client.post(
        f"/api/tasks/{task_id}/rows/2/reviews",
        json={"version": 0, "term": "测站名称", "reason": "重新确认", "choice": 0},
    )
    assert changed.status_code == 200, changed.text
    stale = client.get(f"/api/reports/{report['id']}").json()
    assert stale["conclusion"]["status"] == "待复核"
    assert any("报告字段或上下文已更新" in gap for gap in stale["conclusion"]["gaps"])
    # 旧版本号提交仍被拒绝
    assert (
        client.post(
            url,
            json={"version": 0, "decision": "确认", "reason": "过期", "reviewer": "示例"},
        ).status_code
        == 409
    )


def test_report_review_adjustment_validates_standard_path(client):
    report = create_report(client, [field(2, "DEMO_STATION", "STNM")])
    url = f"/api/reports/{report['id']}/reviews"
    invalid = client.post(
        url,
        json={
            "version": 0,
            "decision": "调整",
            "path": "不存在的路径",
            "grade": 3,
            "reason": "调整",
            "reviewer": "示例",
        },
    )
    assert invalid.status_code == 422
    valid = client.post(
        url,
        json={
            "version": 0,
            "decision": "调整",
            "path": "水利基础数据 / 监测站（点） / 水文测站",
            "grade": 4,
            "reason": "人工确认提级",
            "reviewer": "示例",
        },
    )
    assert valid.status_code == 200, valid.text
    assert valid.json()["conclusion"]["grade"] == 4
    assert valid.json()["conclusion"]["status"] == "已复核"


def test_report_metadata_update_recomputes_and_invalidates_review(client):
    report = create_report(client, [field(2, "DEMO_STATION", "STNM")])
    url = f"/api/reports/{report['id']}/reviews"
    reviewed = client.post(
        url,
        json={"version": 0, "decision": "确认", "reason": "确认", "reviewer": "示例"},
    )
    assert reviewed.status_code == 200
    changed = client.put(
        f"/api/reports/{report['id']}/metadata",
        json={
            "version": 1,
            "metadata": metadata(
                context=[{"kind": "关联部门", "value": "多个业务部门", "source": "调整场景"}]
            ),
        },
    )
    assert changed.status_code == 200, changed.text
    body = changed.json()
    assert body["conclusion"]["grade"] == 4
    assert body["conclusion"]["status"] == "待复核"
    assert body["version"] == 2
    assert any("报告字段或上下文已更新" in gap for gap in body["conclusion"]["gaps"])
    stale = client.put(
        f"/api/reports/{report['id']}/metadata",
        json={"version": 1, "metadata": metadata()},
    )
    assert stale.status_code == 409


def test_report_export_contains_summary_and_fields(client):
    report = create_report(
        client,
        [field(2, "DEMO_STATION", "STNM")],
        context=[{"kind": "关联部门", "value": "多个业务部门", "source": "报告说明"}],
    )
    response = client.get(f"/api/reports/{report['id']}/export")
    assert response.status_code == 200
    book = load_workbook(BytesIO(response.content))
    assert book.sheetnames == ["报告结论", "字段依据"]
    summary = book["报告结论"]
    values = [cell.value for cell in summary["A"]]
    assert "报告分类路径" in values and "证据类型" in values
    assert "上下文项" in values and "报告规则快照" in values and "报告文档" in values
    rows = list(summary.iter_rows(values_only=True))
    assert any(row[:3] == ("关联部门", "多个业务部门", "报告说明") for row in rows)
    fields = book["字段依据"]
    assert fields["A2"].value == 2

    only_fields = client.get(f"/api/reports/{report['id']}/export?part=fields")
    assert only_fields.status_code == 200
    fields_book = load_workbook(BytesIO(only_fields.content))
    assert fields_book.sheetnames == ["字段依据"]
    assert fields_book["字段依据"]["A2"].value == 2
    assert all(
        cell.value != "报告名称" for row in fields_book["字段依据"].iter_rows() for cell in row
    )


def test_report_creation_validates_template_and_partition(client):
    before = len(client.get("/api/tasks").json())
    invalid = client.post(
        "/api/reports",
        json={
            "name": "模板不存在",
            "metadata": metadata(),
            "fields": [field(2, "DEMO_STATION", "STNM")],
            "demo": True,
            "templateId": "missing-template",
        },
    )
    assert invalid.status_code == 422
    assert len(client.get("/api/tasks").json()) == before

    real = client.post(
        "/api/tasks",
        json={"name": "真实分区", "fields": [field(2, "ST_SED_R", "S")], "demo": False},
    ).json()
    mismatch = client.post(
        "/api/reports",
        json={"name": "分区不一致", "metadata": metadata(), "taskId": real["id"], "demo": True},
    )
    assert mismatch.status_code == 422


def test_rule_preview_ignores_invalid_field_associations(client):
    created = create_report(
        client,
        [field(2, "DEMO_STATION", "STNM")],
        associations=[
            {
                "kind": "其他",
                "rowIds": [2, 99],
                "description": "引用不存在的字段",
                "source": "报告说明",
            }
        ],
    )
    preview = client.post(
        "/api/report-rules/preview",
        json=rule_request(name="关联规则", factor="其他", match="引用不存在的字段"),
    )
    assert preview.status_code == 200
    assert preview.json()["matchedCount"] == 0
    assert created["conclusion"]["status"] == "待复核"


def test_report_scene_profile_and_field_association_amplify(client):
    scene = create_report(
        client,
        [field(2, "DEMO_STATION", "STNM")],
        sceneProfile={"precision": {"value": "高精度坐标", "source": "报告说明 1.2"}},
    )
    conclusion = scene["conclusion"]
    assert conclusion["grade"] == 4
    assert any(item["ruleId"] == "R2" for item in conclusion["adjustments"])
    assert any(
        item["kind"] == "上下文" and item["ref"] == "scene:0" and item["detail"] == "高精度坐标"
        for item in conclusion["evidence"]
    )

    linked = create_report(
        client,
        [field(2, "DEMO_STATION", "STNM"), field(3, "DEMO_RAIN", "DRP")],
        associations=[
            {
                "kind": "跨表关联",
                "rowIds": [2, 3],
                "description": "测站与时段降水按站码关联",
                "source": "表 1-2 说明",
            }
        ],
    )
    linked_conclusion = linked["conclusion"]
    assert linked_conclusion["grade"] == 4
    assert any(item["ruleId"] == "R2" for item in linked_conclusion["adjustments"])
    assert any(
        item["ref"] == "association:0" and "跨表关联" in item["label"]
        for item in linked_conclusion["evidence"]
    )


def test_report_association_gaps_enter_review(client):
    missing = create_report(
        client,
        [field(2, "DEMO_STATION", "STNM")],
        associations=[{"kind": "跨表关联", "rowIds": [2, 99], "description": "引用缺失"}],
    )
    assert missing["conclusion"]["status"] == "待复核"
    assert any("引用的字段不存在" in gap for gap in missing["conclusion"]["gaps"])

    conflict = create_report(
        client,
        [field(2, "DEMO_STATION", "STNM"), field(3, "DEMO_STATION", "STNM")],
        associations=[{"kind": "跨表关联", "rowIds": [2, 3], "description": "同表误标跨表"}],
    )
    assert conflict["conclusion"]["status"] == "待复核"
    assert any("同一张表" in gap for gap in conflict["conclusion"]["gaps"])

    duplicate = create_report(
        client,
        [field(2, "DEMO_STATION", "STNM")],
        associations=[{"kind": "跨表关联", "rowIds": [2, 2], "description": "重复引用同一字段"}],
    )
    assert duplicate["conclusion"]["status"] == "待复核"
    assert any("引用了重复字段" in gap for gap in duplicate["conclusion"]["gaps"])
    assert not any(item["ruleId"] == "R2" for item in duplicate["conclusion"]["adjustments"])


def test_report_project_rule_snapshot_isolation(client):
    created = client.post(
        "/api/report-rules",
        json={
            "name": "多部门共享提级",
            "factor": "其他",
            "match": "跨业务共享",
            "effect": "提级",
            "reason": "跨业务共享场景提级",
            "standard": "SL/T 864—2026 第 6.4 节 a)",
            "approver": "示例审批人",
            "origin": "合成报告评审",
            "demo": True,
        },
    )
    assert created.status_code == 201, created.text
    rule = created.json()
    assert client.get("/api/report-rules", params={"demo": False}).json() == []
    context = [{"kind": "其他", "value": "跨业务共享", "source": "报告说明"}]
    first = create_report(client, [field(2, "DEMO_STATION", "STNM")], context=context)
    assert first["conclusion"]["grade"] == 4
    assert any(item["ruleId"] == f"RP-{rule['id']}" for item in first["conclusion"]["adjustments"])
    assert first["rulesVersion"] == "report-v1+r1"
    assert first["rules"][0]["id"] == rule["id"]

    disabled = client.post(
        f"/api/report-rules/{rule['id']}/disable",
        json={"by": "示例管理员", "reason": "场景调整后停用"},
    )
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["disabledAt"]
    unchanged = client.get(f"/api/reports/{first['id']}").json()
    assert unchanged["conclusion"]["grade"] == 4
    assert unchanged["rulesVersion"] == "report-v1+r1"

    second = create_report(client, [field(2, "DEMO_STATION", "STNM")], context=context)
    assert second["conclusion"]["grade"] == 3
    assert second["rules"] == []
    assert second["rulesVersion"] == "report-v1+r2"
    listed = client.get("/api/report-rules", params={"demo": True}).json()
    assert listed[0]["disabledAt"]


def test_report_review_keeps_frozen_rules_snapshot(client):
    created = client.post(
        "/api/report-rules",
        json={
            "name": "跨业务共享提级",
            "factor": "其他",
            "match": "跨业务共享",
            "effect": "提级",
            "reason": "跨业务共享场景提级",
            "standard": "SL/T 864—2026 第 6.4 节 a)",
            "approver": "示例审批人",
            "origin": "合成报告评审",
            "demo": True,
        },
    )
    assert created.status_code == 201, created.text
    rule = created.json()
    report = create_report(
        client,
        [field(2, "DEMO_STATION", "STNM")],
        context=[{"kind": "其他", "value": "跨业务共享", "source": "报告说明"}],
    )
    assert report["conclusion"]["grade"] == 4
    reviewed = client.post(
        f"/api/reports/{report['id']}/reviews",
        json={
            "version": report["version"],
            "decision": "确认",
            "reason": "确认规则快照继续生效",
            "reviewer": "示例复核人",
        },
    )
    assert reviewed.status_code == 200, reviewed.text
    body = reviewed.json()
    assert body["rulesVersion"] == "report-v1+r1"
    assert [item["id"] for item in body["rules"]] == [rule["id"]]
    assert body["conclusion"]["grade"] == 4
    assert any(item["ruleId"] == f"RP-{rule['id']}" for item in body["conclusion"]["adjustments"])
    assert body["conclusion"]["status"] == "已复核"


def test_report_conflicting_project_rules_require_review(client):
    base = {
        "factor": "关联部门",
        "match": "多个业务部门",
        "reason": "测试冲突",
        "standard": "SL/T 864—2026 第 7 章",
        "approver": "示例",
        "origin": "测试",
        "demo": True,
    }
    for name, effect in [("提级规则", "提级"), ("转复核规则", "转复核")]:
        response = client.post("/api/report-rules", json={**base, "name": name, "effect": effect})
        assert response.status_code == 201, response.text
    report = create_report(
        client,
        [field(2, "DEMO_STATION", "STNM")],
        context=[{"kind": "关联部门", "value": "多个业务部门", "source": "报告说明"}],
    )
    assert report["conclusion"]["status"] == "待复核"
    assert any("效果冲突" in gap for gap in report["conclusion"]["gaps"])
    assert any(item["ruleId"] == "R6" for item in report["conclusion"]["adjustments"])


def test_report_template_snapshot_hints_and_no_auto_fill(client):
    templates = client.get("/api/report-templates").json()
    assert {item["id"] for item in templates} >= {
        "annual-water-resources",
        "hydrology-annual",
        "flood-bulletin",
        "engineering-report",
    }
    response = client.post(
        "/api/reports",
        json={
            "name": "模板报告",
            "metadata": metadata(
                reportType="汛情简报",
                issuer="",
                region="",
            ),
            "fields": [field(2, "DEMO_STATION", "STNM")],
            "templateId": "flood-bulletin",
            "demo": True,
        },
    )
    assert response.status_code == 201, response.text
    report = response.json()
    assert report["template"]["id"] == "flood-bulletin"
    assert report["template"]["version"] == "tpl-flood-v1"
    # 模板缺失项只作提示，不进入报告结论缺口，也不改变级别
    assert report["conclusion"]["grade"] == 3
    assert report["conclusion"]["status"] == "已匹配"
    assert report["conclusion"]["gaps"] == []
    codes = {hint["code"] for hint in report["templateHints"]}
    assert {"metadata:issuer", "metadata:region", "context:事件场景"} <= codes
    assert any(hint["kind"] == "章节" for hint in report["templateHints"])

    # 补充文档和元数据后提示减少，但仍不自动补齐事件场景
    uploaded = client.post(
        f"/api/reports/{report['id']}/documents",
        files={
            "file": (
                "manifest.json",
                json.dumps(
                    {
                        "sections": [
                            {"heading": "雨情", "page": 1, "text": "降雨情况"},
                            {"heading": "水情", "page": 2, "text": "水位情况"},
                        ]
                    },
                    ensure_ascii=False,
                ).encode(),
                "application/json",
            )
        },
    )
    assert uploaded.status_code == 201, uploaded.text
    hints = uploaded.json()["templateHints"]
    assert not any(hint["kind"] == "章节" for hint in hints)
    assert any(hint["code"] == "context:事件场景" for hint in hints)
    assert uploaded.json()["conclusion"]["status"] == "已匹配"

    # 按报告类型自动匹配模板；不存在的显式模板被拒绝
    auto = create_report(client, [field(2, "DEMO_STATION", "STNM")], reportType="水文年报")
    assert auto["template"]["id"] == "hydrology-annual"
    bad = client.post(
        "/api/reports",
        json={
            "name": "未知模板",
            "metadata": metadata(),
            "fields": [field(2, "DEMO_STATION", "STNM")],
            "templateId": "not-exists",
            "demo": True,
        },
    )
    assert bad.status_code == 422


def rule_request(**overrides):
    base = {
        "name": "跨业务共享规则",
        "factor": "其他",
        "match": "跨业务共享",
        "effect": "提级",
        "reason": "跨业务共享场景需核对",
        "standard": "SL/T 864—2026 第 6.4 节 a)",
        "approver": "示例审批人",
        "origin": "合成报告评审",
        "demo": True,
    }
    base.update(overrides)
    return base


def test_report_rule_impact_preview_does_not_modify_reports(client):
    report = create_report(
        client,
        [field(2, "DEMO_STATION", "STNM")],
        context=[{"kind": "其他", "value": "跨业务共享", "source": "报告说明"}],
    )
    preview = client.post("/api/report-rules/preview", json=rule_request())
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["matchedCount"] == 1
    assert body["matchedReports"][0]["id"] == report["id"]
    assert body["matchedReports"][0]["grade"] == 3
    assert body["conflicts"] == []
    assert client.get("/api/report-rules", params={"demo": True}).json() == []
    unchanged = client.get(f"/api/reports/{report['id']}").json()
    assert unchanged["conclusion"]["grade"] == 3 and unchanged["rules"] == []

    created = client.post("/api/report-rules", json=rule_request(name="提级规则", effect="提级"))
    assert created.status_code == 201, created.text
    conflict = client.post(
        "/api/report-rules/preview", json=rule_request(name="转复核规则", effect="转复核")
    ).json()
    assert conflict["matchedCount"] == 1
    assert [item["id"] for item in conflict["conflicts"]] == [created.json()["id"]]


def test_report_rule_diff_previews_current_rules_without_changing_snapshot(client):
    created = client.post("/api/report-rules", json=rule_request())
    assert created.status_code == 201, created.text
    rule = created.json()
    report = create_report(
        client,
        [field(2, "DEMO_STATION", "STNM")],
        context=[{"kind": "其他", "value": "跨业务共享", "source": "报告说明"}],
    )
    assert report["conclusion"]["grade"] == 4
    unchanged = client.get(f"/api/reports/{report['id']}/rule-diff").json()
    assert unchanged["diff"]["changed"] is False
    assert unchanged["preview"]["changedGrade"] is False
    assert unchanged["preview"]["grade"] == 4

    disabled = client.post(
        f"/api/report-rules/{rule['id']}/disable",
        json={"by": "示例管理员", "reason": "场景调整后停用"},
    )
    assert disabled.status_code == 200, disabled.text
    added = client.post(
        "/api/report-rules",
        json=rule_request(name="转复核规则", effect="转复核", reason="命中后转人工复核"),
    )
    assert added.status_code == 201, added.text
    new_rule = added.json()

    diff = client.get(f"/api/reports/{report['id']}/rule-diff").json()
    assert diff["diff"]["changed"] is True
    assert [item["id"] for item in diff["diff"]["removed"]] == [rule["id"]]
    assert [item["id"] for item in diff["diff"]["added"]] == [new_rule["id"]]
    assert diff["preview"]["changedGrade"] is True
    assert diff["preview"]["grade"] == 3
    assert diff["preview"]["changedStatus"] is True
    assert diff["preview"]["status"] == "待复核"
    assert "不修改报告规则快照" in diff["note"]

    # 已有快照、版本号和复核历史不受预评估影响
    after = client.get(f"/api/reports/{report['id']}").json()
    assert after["version"] == report["version"]
    assert after["rulesVersion"] == report["rulesVersion"] == "report-v1+r1"
    assert [item["id"] for item in after["rules"]] == [rule["id"]]
    assert after["conclusion"]["grade"] == 4
    assert after["history"] == report["history"]

    exported = client.get(f"/api/reports/{report['id']}/export")
    assert exported.status_code == 200
    summary = load_workbook(BytesIO(exported.content))["报告结论"]
    rows = list(summary.iter_rows(values_only=True))
    values = {cell for row in rows for cell in row if isinstance(cell, str)}
    assert "规则版本差异" in values
    assert "按当前规则预评估级别" in values
    assert "预评估不修改报告规则快照、复核历史和版本号" in values
    assert any(row[0] == "调整规则" and "冲突细分" in row for row in rows)


def test_r6_rule_conflict_subtypes_and_informational_rule(client):
    base = rule_request()
    for name, effect in [("提级规则", "提级"), ("转复核规则", "转复核")]:
        response = client.post("/api/report-rules", json={**base, "name": name, "effect": effect})
        assert response.status_code == 201, response.text
    report = create_report(
        client,
        [field(2, "DEMO_STATION", "STNM")],
        context=[{"kind": "其他", "value": "跨业务共享", "source": "报告说明"}],
    )
    conflict = next(item for item in report["conclusion"]["adjustments"] if item["ruleId"] == "R6")
    assert conflict["conflictKind"] == "提级冲突"
    assert conflict["title"] == "提级规则冲突"
    assert "提级规则与转复核规则同时命中" in conflict["reason"]

    # 转复核与说明规则同时命中时归为转复核冲突，说明规则仍单独记录
    for rule in client.get("/api/report-rules", params={"demo": True}).json():
        if rule["effect"] == "提级":
            client.post(
                f"/api/report-rules/{rule['id']}/disable",
                json={"by": "示例管理员", "reason": "切换冲突组合"},
            )
    note = client.post(
        "/api/report-rules",
        json={**base, "name": "说明规则", "effect": "说明", "reason": "仅记录说明"},
    )
    assert note.status_code == 201, note.text
    second = create_report(
        client,
        [field(2, "DEMO_STATION", "STNM")],
        context=[{"kind": "其他", "value": "跨业务共享", "source": "报告说明"}],
    )
    conflict2 = next(item for item in second["conclusion"]["adjustments"] if item["ruleId"] == "R6")
    assert conflict2["conflictKind"] == "转复核冲突"
    assert conflict2["title"] == "转复核规则冲突"
    assert any(
        item["effect"] == "说明" and item["conflictKind"] == "说明规则"
        for item in second["conclusion"]["adjustments"]
    )

    # 仅命中说明规则时不产生 R6 冲突，也不自动改级或转复核
    for rule in client.get("/api/report-rules", params={"demo": True}).json():
        if rule["effect"] == "转复核":
            client.post(
                f"/api/report-rules/{rule['id']}/disable",
                json={"by": "示例管理员", "reason": "仅保留说明规则"},
            )
    third = create_report(
        client,
        [field(2, "DEMO_STATION", "STNM")],
        context=[{"kind": "其他", "value": "跨业务共享", "source": "报告说明"}],
    )
    assert not any(item["ruleId"] == "R6" for item in third["conclusion"]["adjustments"])
    assert third["conclusion"]["status"] == "已匹配"
    assert third["conclusion"]["grade"] == 3
    assert any(
        item["effect"] == "说明" and item["conflictKind"] == "说明规则"
        for item in third["conclusion"]["adjustments"]
    )
