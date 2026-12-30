"""报告多选批量导出：打包为 ZIP，缺失报告逐条说明"""

from io import BytesIO
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from backend.app.api import create_app


def field(number=2, table="DEMO_IRR", code="IRNM"):
    return {"id": number, "table": table, "tableNote": "", "code": code, "note": ""}


def metadata(title="示例报告"):
    return {
        "title": title,
        "reportType": "年度水资源公报",
        "issuer": "示例水利局",
        "region": "示例流域",
        "period": "2024年",
        "sharingScope": "内部使用",
        "releaseForm": "原始明细",
        "context": [],
    }


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "tasks.db", model=False)) as session:
        yield session


def create(client, title):
    response = client.post(
        "/api/reports",
        json={"name": title, "metadata": metadata(title), "fields": [field()], "demo": True},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_batch_export_packages_selected_reports(client):
    first, second = create(client, "报告甲"), create(client, "报告乙")
    response = client.post("/api/reports/export", json={"ids": [first["id"], second["id"]]})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert "reports.zip" in response.headers["content-disposition"]
    with ZipFile(BytesIO(response.content)) as archive:
        names = sorted(archive.namelist())
        assert names == [f"report-{first['id']}.xlsx", f"report-{second['id']}.xlsx"]
        for name in names:
            assert archive.read(name).startswith(b"PK")


def test_batch_export_rejects_empty_and_missing(client):
    report = create(client, "报告甲")
    assert client.post("/api/reports/export", json={"ids": []}).status_code == 422
    missing = client.post("/api/reports/export", json={"ids": [report["id"], 999]})
    assert missing.status_code == 404
    assert "999" in missing.json()["detail"] or "报告不存在" in missing.json()["detail"]


def test_report_summary_includes_version_and_pending_rows(client):
    report = create(client, "报告甲")
    items = client.get("/api/reports").json()
    assert items[0]["version"] == report["version"]
    assert items[0]["pendingRows"] == 1
