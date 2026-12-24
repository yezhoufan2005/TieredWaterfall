"""任务接口：导入、复核、版本冲突、导出、迁移与重启恢复，使用内置目录和合成数据"""

import json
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
    assert result["M2"].value == "待复核" and result["N2"].value == "仅标准参考"
    assert result["E3"].data_type == "s" and result["E3"].value == "=1+1"


@pytest.mark.parametrize("suffix", ["xls", "xlsx"])
def test_corrupt_excel_is_not_accepted(client, suffix):
    assert (
        client.post(
            "/api/preview", files={"file": ("bad." + suffix, b"not an excel file")}
        ).status_code
        == 422
    )


def test_task_list_shares_catalog_snapshot(client):
    first = create(client, [field(2, "ST_RIVER_R", "Z"), field(3, "UNKNOWN", "X")])
    second = create(client, [field(2, "ST_SED_R", "S")])
    listed = client.get("/api/tasks", params={"limit": 5}).json()
    assert [item["id"] for item in listed] == [second["id"], first["id"]]
    assert listed[1]["rows"] == 2 and listed[1]["statuses"] == {"待复核": 1, "待确认": 1}
    assert listed[0]["catalogVersion"] == "reference-v1" and listed[0]["createdAt"]
    assert client.get("/api/tasks", params={"limit": 0}).status_code == 422
    store = client.app.state.store
    with store.engine.connect() as conn:
        assert len(conn.execute(store.catalogs.select()).all()) == 1


def test_review_reason_is_derived_not_stored(client):
    task = create(client, [field(2, "ST_RIVER_R", "Z"), field(3, "UNKNOWN", "X")])
    reference, missing = task["rows"]
    assert reference["reason"] == "仅标准参考" and missing["reason"] == ""
    store = client.app.state.store
    with store.engine.connect() as conn:
        payloads = conn.scalars(store.records.select().with_only_columns(store.records.c.payload))
        assert all("reason" not in item for item in payloads)


def test_migration_keeps_existing_tasks(tmp_path):
    import sqlalchemy as sa
    from alembic import command
    from alembic.config import Config

    from backend.app.catalog import REFERENCES
    from backend.app.store import Store

    path = tmp_path / "old.db"
    engine = sa.create_engine(f"sqlite:///{path}")
    config = Config()
    config.set_main_option("script_location", "backend/migrations")
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0001_tasks")
        snapshot = REFERENCES.model_dump(mode="json")
        for task_id in (1, 2):
            connection.execute(
                sa.text("INSERT INTO tasks (id, name, catalog) VALUES (:id, '旧任务', :catalog)"),
                {"id": task_id, "catalog": json.dumps(snapshot, ensure_ascii=False)},
            )
    engine.dispose()
    store = Store(path)
    assert store.get(1).catalog == REFERENCES
    summary = store.list(5)
    assert [item.id for item in summary] == [2, 1] and summary[0].createdAt is None
    with store.engine.connect() as conn:
        assert len(conn.execute(store.catalogs.select()).all()) == 1
    store.engine.dispose()


def test_full_regression_reports_coverage(tmp_path):
    from scripts.regress_full import regress

    fields = [field(2, "ST_RIVER_R", "Z"), field(3, "UNKNOWN", "X"), field(4, "ST_SED_R", "S")]
    result = regress(fields, None, tmp_path / "regress.db")
    assert result["rows"] == 3 and result["problems"] == []
    assert result["statuses"] == {"待复核": 2, "待确认": 1}
    assert result["reasons"] == {"仅标准参考": 2}
