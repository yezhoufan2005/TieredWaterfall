"""产品功能开关与标准目录接口：默认值、环境变量覆盖和开关只影响入口"""

import pytest
from fastapi.testclient import TestClient

from backend.app.api import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "features.db")) as session:
        yield session


def test_feature_defaults(client):
    features = client.get("/api/features").json()
    assert features == {
        "batchProcessing": True,
        "evaluationCenter": True,
        "reportBatchCreate": False,
        "advancedAnalytics": False,
        "darkMode": False,
        "commandPalette": False,
        "demoMode": True,
    }


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0", False),
        ("false", False),
        ("off", False),
        ("no", False),
        ("", False),
        ("1", True),
        ("true", True),
        ("on", True),
        ("yes", True),
    ],
)
def test_feature_environment_override(client, monkeypatch, raw, expected):
    monkeypatch.setenv("TW_FEATURE_BATCH_PROCESSING", raw)
    assert client.get("/api/features").json()["batchProcessing"] is expected


def test_feature_reads_dotenv_fallback(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text(
        "TW_FEATURE_COMMAND_PALETTE=1\nTW_FEATURE_EVALUATION_CENTER=0\n", encoding="utf-8"
    )
    from backend.app import api

    monkeypatch.delenv("TW_FEATURE_COMMAND_PALETTE", raising=False)
    monkeypatch.delenv("TW_FEATURE_EVALUATION_CENTER", raising=False)
    original = api.env_file_values
    try:
        api.env_file_values = lambda path=None: original(env)
        features = api.load_features()
    finally:
        api.env_file_values = original
    assert features.commandPalette is True
    assert features.evaluationCenter is False


def test_catalog_endpoint_exposes_builtin_rules(client):
    catalog = client.get("/api/catalog").json()
    assert catalog["version"] == "reference-v1"
    assert catalog["rules"]


def test_spa_fallback_serves_index_for_client_routes(tmp_path, monkeypatch):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<html>app</html>", encoding="utf-8")
    (static / "assets").mkdir()
    (static / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    monkeypatch.setenv("TW_STATIC", str(static))
    # 静态挂载在 create_app 时读取环境变量，直接构造一次独立应用
    app = create_app(tmp_path / "spa.db")
    with TestClient(app) as session:
        assert session.get("/fields/3").text == "<html>app</html>"
        assert session.get("/reports/1").status_code == 200
        asset = session.get("/assets/app.js")
        assert asset.status_code == 200 and "console.log" in asset.text
        missing = session.get("/assets/missing.js")
        assert missing.status_code == 404
