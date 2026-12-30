"""评估摘要接口：读取本地评估输出摘要，不返回原始材料内容"""

import json

from fastapi.testclient import TestClient

from backend.app.api import create_app


def test_evaluation_summary_absent(tmp_path, monkeypatch):
    monkeypatch.setenv("TW_EVALUATION_DIR", str(tmp_path / "none"))
    with TestClient(create_app(tmp_path / "tasks.db", model=False)) as client:
        data = client.get("/api/evaluation").json()
        assert data["available"] is False
        assert data["latest"] is None
        assert data["runs"] == []


def test_evaluation_summary_reads_latest_and_omits_raw_cases(tmp_path, monkeypatch):
    folder = tmp_path / "eval"
    folder.mkdir()
    older = {
        "time": "2026-12-01T10:00:00+00:00",
        "benchmark": {
            "cases": 2,
            "metrics": {"all": {"hit": 1, "total": 2}},
            "ablations": {"baseline": {"all": {"hit": 1, "total": 2}}},
            "results": [{"secret": "raw-material"}],
        },
        "public": {"available": True, "summary": {"files": 1}, "files": ["材料.pdf"]},
    }
    newer = {
        "time": "2026-12-28T14:34:16+00:00",
        "benchmark": {
            "cases": 11,
            "metrics": {"all": {"hit": 11, "total": 11}},
            "ablations": {"full": {"all": {"hit": 11, "total": 11}}},
            "results": [{"secret": "raw-material"}],
        },
        "templates": {"metrics": {"fields": {"hit": 3, "total": 4}}},
        "manual": {"available": True, "summary": {"checked": 5, "agree": 4}},
        "public": {
            "available": True,
            "summary": {"files": 3, "parsed": 2},
            "files": ["材料.pdf"],
        },
    }
    (folder / "20261201-report-eval.json").write_text(json.dumps(older, ensure_ascii=False))
    (folder / "20261228-report-eval.json").write_text(json.dumps(newer, ensure_ascii=False))
    (folder / "broken.json").write_text("{not json")
    monkeypatch.setenv("TW_EVALUATION_DIR", str(folder))
    with TestClient(create_app(tmp_path / "tasks.db", model=False)) as client:
        data = client.get("/api/evaluation").json()
        assert data["available"] is True
        latest = data["latest"]
        assert latest["time"] == "2026-12-28T14:34:16+00:00"
        assert latest["benchmark"]["cases"] == 11
        assert latest["benchmark"]["metrics"]["all"] == {"hit": 11, "total": 11}
        assert latest["benchmark"]["ablations"]["full"]["all"] == {"hit": 11, "total": 11}
        assert latest["templates"]["metrics"]["fields"] == {"hit": 3, "total": 4}
        assert latest["manual"]["summary"] == {"checked": 5, "agree": 4}
        assert latest["public"]["summary"] == {"files": 3, "parsed": 2}
        assert [run["time"] for run in data["runs"]] == [
            "2026-12-28T14:34:16+00:00",
            "2026-12-01T10:00:00+00:00",
        ]
        assert "raw-material" not in json.dumps(data, ensure_ascii=False)
        assert "材料.pdf" not in json.dumps(data, ensure_ascii=False)


def test_evaluation_summary_skips_malformed_metrics(tmp_path, monkeypatch):
    folder = tmp_path / "eval"
    folder.mkdir()
    (folder / "broken-metrics.json").write_text(
        json.dumps({"benchmark": {"cases": 1, "metrics": ["not-a-dict"]}})
    )
    monkeypatch.setenv("TW_EVALUATION_DIR", str(folder))
    with TestClient(create_app(tmp_path / "tasks.db", model=False)) as client:
        response = client.get("/api/evaluation")
        assert response.status_code == 200
        assert response.json()["available"] is False
