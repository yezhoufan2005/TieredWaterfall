"""批量复核：仅对单一明确候选且与所选分类路径、级别一致的行生效，其余逐行说明跳过原因"""

from fastapi.testclient import TestClient

from backend.app.api import create_app

STATION = {"id": 2, "table": "DEMO_STATION", "code": "STNM", "tableNote": "", "note": ""}
RAIN = {"id": 3, "table": "DEMO_RAIN", "code": "DRP", "tableNote": "", "note": ""}
IRR = {"id": 4, "table": "DEMO_IRR", "code": "IRNM", "tableNote": "", "note": ""}
UNKNOWN = {"id": 5, "table": "UNKNOWN", "code": "X", "tableNote": "", "note": ""}
PATH = "水利基础数据 / 监测站（点） / 水文测站"


def test_batch_review_applies_only_to_unambiguous_matching_rows(tmp_path):
    with TestClient(create_app(tmp_path / "tasks.db", model=False)) as client:
        created = client.post(
            "/api/tasks",
            json={"name": "批量复核", "fields": [STATION, RAIN, IRR, UNKNOWN], "demo": True},
        )
        assert created.status_code == 201, created.text
        task = created.json()
        url = f"/api/tasks/{task['id']}/reviews/batch"
        response = client.post(
            url,
            json={"rows": [2, 3, 4, 5, 99], "path": PATH, "grade": 3, "reason": "人工核对无误"},
        )
        assert response.status_code == 200, response.text
        result = response.json()
        assert [row["id"] for row in result["reviewed"]] == [2]
        reviewed = result["reviewed"][0]
        assert reviewed["status"] == "已复核" and reviewed["result"]["grade"] == 3
        assert reviewed["history"][-1]["reason"] == "人工核对无误"
        skipped = result["skipped"]
        assert skipped["3"] == "候选与所选分类不一致"
        assert skipped["4"] == "存在多条规则需逐条核对"
        assert skipped["5"] == "术语未确认"
        assert skipped["99"] == "未找到该字段"
        # 已复核行再次批量复核跳过
        again = client.post(
            url,
            json={"rows": [2], "path": PATH, "grade": 3, "reason": "再次核对"},
        ).json()
        assert again["reviewed"] == []
        assert again["skipped"]["2"] == "已复核"


def test_batch_review_rejects_invalid_requests(tmp_path):
    with TestClient(create_app(tmp_path / "tasks.db", model=False)) as client:
        task = client.post(
            "/api/tasks",
            json={"name": "批量复核校验", "fields": [STATION], "demo": True},
        ).json()
        url = f"/api/tasks/{task['id']}/reviews/batch"
        valid = {"rows": [2], "path": PATH, "grade": 3, "reason": "人工核对"}
        assert client.post(url, json={**valid, "rows": []}).status_code == 422
        assert client.post(url, json={**valid, "reason": " "}).status_code == 422
        assert client.post(url, json={**valid, "grade": 9}).status_code == 422
        assert client.post("/api/tasks/999/reviews/batch", json=valid).status_code == 404
