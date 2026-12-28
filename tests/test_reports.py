"""报告级最小闭环：就高基线、组合放大、待复核、场景冲突、复核与导出"""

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
    assert any("字段结果已更新" in gap for gap in stale["conclusion"]["gaps"])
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
    assert any("字段结果已更新" in gap for gap in body["conclusion"]["gaps"])
    stale = client.put(
        f"/api/reports/{report['id']}/metadata",
        json={"version": 1, "metadata": metadata()},
    )
    assert stale.status_code == 409


def test_report_export_contains_summary_and_fields(client):
    report = create_report(client, [field(2, "DEMO_STATION", "STNM")])
    response = client.get(f"/api/reports/{report['id']}/export")
    assert response.status_code == 200
    book = load_workbook(BytesIO(response.content))
    assert book.sheetnames == ["报告结论", "字段依据"]
    summary = book["报告结论"]
    values = [cell.value for cell in summary["A"]]
    assert "报告分类路径" in values and "证据类型" in values
    fields = book["字段依据"]
    assert fields["A2"].value == 2
