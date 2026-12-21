from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from backend.app.api import create_app
from backend.app.catalog import CATALOG


def field(number=2, table="ST_SED_R", code="S", note=""):
    return {"id": number, "table": table, "code": code, "tableNote": "", "note": note}


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "tasks.db")) as session:
        yield session


def create(client, fields, demo=False):
    response = client.post("/api/tasks", json={"name": "示例", "fields": fields, "demo": demo})
    assert response.status_code == 201, response.text
    return response.json()


def test_same_code_in_different_tables(client):
    task = create(
        client,
        [
            field(2, "ST_RIVER_R", "Z"),
            field(3, "ST_FORECAST_F", "Z"),
            field(4, "UNKNOWN", "Z"),
            field(5, "ST_RIVER_R", "Z", "预报水位"),
        ],
    )
    live, forecast, missing, conflict = task["rows"]
    assert live["result"]["grade"] == 2 and forecast["result"]["grade"] == 3
    assert live["status"] == forecast["status"] == "待复核"
    assert missing["status"] == conflict["status"] == "待确认"
    assert missing["result"] is None and conflict["candidates"] == []


def test_builtin_reference_rejects_unverified_descriptions(client):
    task = create(client, [field(note="水位"), {**field(3), "tableNote": "无关表"}])
    for row in task["rows"]:
        assert row["status"] == "待确认"
        assert "描述" in row["termSource"]
        assert not row["term"] and not row["candidates"]
        assert row["result"] is None


def test_review_survives_restart_and_rejects_old_version(tmp_path, monkeypatch):
    path = tmp_path / "tasks.db"
    with TestClient(create_app(path)) as client:
        assert client.get("/api/tasks/latest").json() is None
        task = create(client, [field(3, "DEMO_IRR", "IRNM")], demo=True)
        assert task["rows"][0]["result"] is None
        url = f"/api/tasks/{task['id']}/rows/3/reviews"
        change = {"version": 0, "term": "灌区名称", "choice": 1, "reason": "取用水户"}
        assert client.post(url, json={**change, "choice": 2}).status_code == 422
        assert client.post(url, json={**change, "term": "新术语"}).status_code == 422
        assert client.post(url, json={**change, "reason": " "}).status_code == 422
        saved = client.post(url, json=change).json()
        assert saved["status"] == "已复核" and saved["result"]["grade"] == 3
    with TestClient(create_app(path)) as client:
        assert client.get("/api/tasks/latest").json()["rows"] == [saved]
        assert client.post(url, json=change).status_code == 409
        revised = client.post(url, json={"version": 1, "term": "新术语", "reason": "修正"}).json()
        assert revised["result"] is None and len(revised["history"]) == 2
        assert revised["original"] == "灌区名称"
        monkeypatch.delitem(CATALOG.rules, "测站名称")
        restored = client.post(
            url, json={"version": 2, "term": "测站名称", "reason": "复核"}
        ).json()
        assert restored["status"] == "已匹配"


def test_input_isolation_and_duplicate_ids(client):
    for fields in [[field(), field()], [{**field(), "grade": 3}], [field(note="\x01")], []]:
        assert (
            client.post("/api/tasks", json={"name": "无效输入", "fields": fields}).status_code
            == 422
        )
    assert client.get("/api/tasks/latest").json() is None
    assert len(create(client, [field(2), field(3)])["rows"]) == 2


def test_xlsx_preview_export_and_literal_formula(client):
    book = Workbook()
    sheet = book.active
    sheet.append(["表结构信息"])
    sheet.append(["字段名", "表描述", "表名", "字段描述", "业务术语", "分级"])
    sheet.append(["S", None, "ST_SED_R", "含沙量", "错误标签", "5级"])
    stream = BytesIO()
    book.save(stream)
    preview = client.post("/api/preview", files={"file": ("input.xlsx", stream.getvalue())}).json()
    assert preview["ignored"] == ["业务术语", "分级"]
    assert preview["fields"] == [field(3, note="含沙量")]
    task = create(client, [*preview["fields"], field(4, note="=1+1")])
    exported = client.get(f"/api/tasks/{task['id']}/export")
    result = load_workbook(BytesIO(exported.content)).active
    assert result["A2"].value == 3 and result["G2"].value == "含沙量表-含沙量"
    assert result["J2"].value == 2 and result["L2"].value is None
    assert result["E3"].data_type == "s" and result["E3"].value == "=1+1"


@pytest.mark.parametrize("suffix", ["xls", "xlsx"])
def test_corrupt_excel_is_not_accepted(client, suffix):
    assert (
        client.post(
            "/api/preview", files={"file": ("bad." + suffix, b"not an excel file")}
        ).status_code
        == 422
    )
