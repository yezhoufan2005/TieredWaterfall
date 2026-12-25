"""项目扩展规则：批准条件、判定优先级、停用与快照隔离。全部为合成目录和字段"""

from fastapi.testclient import TestClient

from backend.app.api import create_app
from backend.app.catalog import CATALOG, classify
from backend.app.domain import (
    Candidate,
    Catalog,
    Metadata,
    ProjectRule,
    StandardField,
    StandardReference,
    with_project_rules,
)

IRR = {"id": 3, "table": "DEMO_IRR", "code": "IRNM", "tableNote": "", "note": ""}
STATION = {"id": 4, "table": "DEMO_STATION", "code": "STNM", "tableNote": "", "note": ""}
APPROVAL = {"scope": "本项目灌区台账", "reason": "按取用水户管理", "approver": "学生甲"}


def create(client, fields, demo=True):
    response = client.post("/api/tasks", json={"name": "样例", "fields": fields, "demo": demo})
    assert response.status_code == 201, response.text
    return response.json()


def reviewed(client, task, row, choice, term="灌区名称"):
    url = f"/api/tasks/{task['id']}/rows/{row}/reviews"
    change = {"version": 0, "term": term, "choice": choice, "reason": "人工核对"}
    response = client.post(url, json=change)
    assert response.status_code == 200, response.text
    return f"/api/tasks/{task['id']}/rows/{row}/rules"


def test_project_rule_precedes_rule_library_and_keeps_options():
    rule = ProjectRule(
        id=1,
        term="灌区名称",
        path="水利基础数据 / 其他管理对象 / 取用水户",
        grade=3,
        demo=True,
        scope="合成",
        reason="合成",
        approver="甲",
        approvedAt="2026-12-25T00:00:00Z",
        origin="合成",
    )
    catalog = with_project_rules(CATALOG, [rule], 1)
    assert catalog.version == "demo-v1+rules-r1" and catalog.base == "demo-v1"
    assert with_project_rules(CATALOG, [], 3) is CATALOG
    row = classify(Metadata(**IRR), catalog)
    assert row.status == "已匹配" and row.result.source.startswith("项目扩展规则 #1")
    # 规则库原有两条候选仍列出，供人工改选
    assert len(row.candidates) == 3
    # 原目录不受影响
    assert classify(Metadata(**IRR), CATALOG).status == "待复核"


def test_approve_disable_and_snapshot_isolation(tmp_path):
    with TestClient(create_app(tmp_path / "tasks.db", model=False)) as client:
        old = create(client, [IRR, STATION])
        url = f"/api/tasks/{old['id']}/rows/3/rules"
        # 未复核的字段不能批准，模型建议也不能直接入库
        assert client.post(url, json={**APPROVAL, "version": 0}).status_code == 422
        url = reviewed(client, old, 3, 1)
        assert client.post(url, json={**APPROVAL, "version": 0}).status_code == 409
        for missing in ("scope", "reason", "approver"):
            body = {**APPROVAL, missing: " ", "version": 1}
            assert client.post(url, json=body).status_code == 422
        response = client.post(url, json={**APPROVAL, "version": 1})
        assert response.status_code == 201, response.text
        rule = response.json()
        assert rule["approver"] == "学生甲" and rule["grade"] == 3 and rule["demo"]
        assert "DEMO_IRR.IRNM" in rule["origin"]
        assert client.post(url, json={**APPROVAL, "version": 1}).status_code == 409

        # 规则库已有相同的唯一规则时无需扩展
        station = reviewed(client, old, 4, 0, "测站名称")
        assert client.post(station, json={**APPROVAL, "version": 1}).status_code == 422

        new = create(client, [IRR])
        assert new["catalog"]["version"] == "demo-v1+rules-r1"
        assert new["rows"][0]["status"] == "已匹配"
        assert new["rows"][0]["result"]["path"].endswith("取用水户")
        # 真实任务不并入演示规则
        real = create(client, [IRR], demo=False)
        assert "+rules" not in real["catalog"]["version"]

        disable = f"/api/rules/{rule['id']}/disable"
        assert client.post(disable, json={"by": "学生甲", "reason": " "}).status_code == 422
        stopped = client.post(disable, json={"by": "学生甲", "reason": "老师要求按灌区归类"})
        assert stopped.status_code == 200 and stopped.json()["disabledAt"]
        assert client.post(disable, json={"by": "甲", "reason": "重复"}).status_code == 409
        assert (
            client.post("/api/rules/99/disable", json={"by": "甲", "reason": "无"}).status_code
            == 404
        )

        after = create(client, [IRR])
        assert "+rules" not in after["catalog"]["version"]
        assert after["rows"][0]["status"] == "待复核"
        # 已建任务仍读取批准时的快照
        kept = client.get(f"/api/tasks/{new['id']}").json()
        assert kept["rows"][0]["status"] == "已匹配" and kept["catalog"]["projectRules"]
        listed = client.get("/api/rules", params={"demo": True}).json()
        assert [r["id"] for r in listed] == [rule["id"]] and listed[0]["disabledReason"]
        assert client.get("/api/rules").json() == []

        # 停用后可重新批准，修订号继续增加
        again = client.post(url, json={**APPROVAL, "version": 1})
        assert again.status_code == 201
        assert create(client, [IRR])["catalog"]["version"] == "demo-v1+rules-r3"


def test_approval_respects_standard_minimum(tmp_path):
    path = "水利业务数据 / 水文 / 实时"
    catalog = Catalog(
        version="test-v1",
        rules={
            "示例表-水位": [
                Candidate(path=path, grade=1, source="规则库 · 合成"),
                Candidate(path=path, grade=3, source="规则库 · 合成"),
            ]
        },
        fields={
            "ST_EX_R.Z": StandardField(
                tableName="示例表",
                name="水位",
                source="合成",
                dataType="N(7,3)",
                unit="m",
                description="",
                purpose="",
            )
        },
        standardReferences=[
            StandardReference(id="A1", path=path, minimumGrade=2, note="", source="表 A.1")
        ],
    )
    saved = tmp_path / "catalog.json"
    saved.write_text(catalog.model_dump_json())
    field = {"id": 2, "table": "ST_EX_R", "code": "Z", "tableNote": "", "note": ""}
    with TestClient(create_app(tmp_path / "tasks.db", saved, False)) as client:
        task = create(client, [field], demo=False)
        url = f"/api/tasks/{task['id']}/rows/2/reviews"
        change = {"version": 0, "term": "示例表-水位", "choice": 0, "reason": "人工核对"}
        assert client.post(url, json=change).status_code == 200
        response = client.post(
            f"/api/tasks/{task['id']}/rows/2/rules", json={**APPROVAL, "version": 1}
        )
        assert response.status_code == 422 and "最低 2 级" in response.json()["detail"]
