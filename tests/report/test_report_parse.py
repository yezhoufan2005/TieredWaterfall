"""报告文档后台解析任务：异步状态、超时、重试和中断恢复"""

import json
import time
from threading import Lock

from fastapi.testclient import TestClient

from backend.app.api import create_app
from backend.app.documents import OcrPage


def create_report(client: TestClient, name: str = "后台解析报告") -> dict:
    response = client.post(
        "/api/reports",
        json={
            "name": name,
            "metadata": {
                "title": "示例水资源公报",
                "reportType": "年度水资源公报",
                "releaseForm": "原始明细",
                "context": [],
            },
            "fields": [
                {
                    "id": 2,
                    "table": "DEMO_STATION",
                    "tableNote": "",
                    "code": "STNM",
                    "note": "",
                }
            ],
            "demo": True,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def manifest() -> bytes:
    return json.dumps(
        {
            "sections": [{"heading": "1 综述", "page": 2, "text": "全年供水量 120 亿立方米"}],
            "tables": [
                {
                    "caption": "表 1 供水量",
                    "page": 2,
                    "headers": ["指标", "数值"],
                    "rows": [["供水量", "120"]],
                }
            ],
        },
        ensure_ascii=False,
    ).encode()


def wait_job(client: TestClient, report_id: int, job_id: int, statuses: set[str]):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        report = client.get(f"/api/reports/{report_id}").json()
        job = next(item for item in report["parseJobs"] if item["id"] == job_id)
        if job["status"] in statuses:
            return report, job
        time.sleep(0.02)
    raise AssertionError(f"解析任务未进入预期状态：{job}")


def test_background_upload_completes_without_blocking_sync_upload(tmp_path):
    with TestClient(create_app(tmp_path / "tasks.db", model=False)) as client:
        report = create_report(client)
        uploaded = client.post(
            f"/api/reports/{report['id']}/documents",
            params={"background": "true"},
            files={"file": ("manifest.json", manifest(), "application/json")},
        )
        assert uploaded.status_code == 202, uploaded.text
        job = uploaded.json()["parseJobs"][0]
        assert job["status"] in {"排队中", "解析中", "已完成"}
        report, job = wait_job(client, report["id"], job["id"], {"已完成"})
        assert job["documentStatus"] == "已解析"
        assert job["retryable"] is False
        assert job["durationMs"] is not None
        assert job["attempts"] == 1
        assert report["version"] == 1
        assert len(report["documents"]) == 1
        assert report["documents"][0]["id"] == job["documentId"]
        assert report["documents"][0]["sections"][0]["page"] == 2
        assert "1 综述" in report["documents"][0]["sections"][0]["heading"]

        # 原有同步上传契约保持兼容
        sync = client.post(
            f"/api/reports/{report['id']}/documents",
            files={"file": ("sync.json", manifest(), "application/json")},
        )
        assert sync.status_code == 201, sync.text
        assert sync.json()["version"] == 2
        assert len(sync.json()["documents"]) == 2

        # 已完成的解析任务不能重试
        retry = client.post(f"/api/reports/{report['id']}/parse-jobs/{job['id']}/retry")
        assert retry.status_code == 409


def test_background_upload_validates_file_and_report(tmp_path):
    with TestClient(create_app(tmp_path / "tasks.db", model=False)) as client:
        report = create_report(client)
        unsupported = client.post(
            f"/api/reports/{report['id']}/documents",
            params={"background": "true"},
            files={"file": ("report.txt", b"x", "text/plain")},
        )
        assert unsupported.status_code == 415
        empty = client.post(
            f"/api/reports/{report['id']}/documents",
            params={"background": "true"},
            files={"file": ("manifest.json", b"", "application/json")},
        )
        assert empty.status_code == 422
        missing = client.post(
            "/api/reports/999/documents",
            params={"background": "true"},
            files={"file": ("manifest.json", manifest(), "application/json")},
        )
        assert missing.status_code == 404
        assert client.get("/api/reports/999/parse-jobs").status_code == 404


def test_timeout_marks_failure_and_retry_parses_again(tmp_path):
    calls = {"count": 0}
    lock = Lock()

    def ocr(filename: str, content: bytes, page: int | None) -> OcrPage:
        with lock:
            calls["count"] += 1
            first = calls["count"] == 1
        if first:
            time.sleep(1.5)
        return OcrPage(text="雨情 第 1 页 转写文本", engine="假引擎")

    app = create_app(tmp_path / "tasks.db", model=False, ocr=ocr, parse_timeout=1)
    with TestClient(app) as client:
        report = create_report(client)
        uploaded = client.post(
            f"/api/reports/{report['id']}/documents",
            params={"background": "true"},
            files={"file": ("page.jpg", b"fake-jpg", "image/jpeg")},
        )
        assert uploaded.status_code == 202, uploaded.text
        job_id = uploaded.json()["parseJobs"][0]["id"]
        report, job = wait_job(client, report["id"], job_id, {"失败"})
        assert "超时" in job["message"]
        assert job["retryable"] is True
        assert report["documents"] == []
        assert report["version"] == 0

        retried = client.post(f"/api/reports/{report['id']}/parse-jobs/{job_id}/retry")
        assert retried.status_code == 200, retried.text
        report, job = wait_job(client, report["id"], job_id, {"已完成"})
        assert job["attempts"] == 2
        assert job["documentStatus"] == "部分解析"
        assert job["retryable"] is False
        assert report["version"] == 1
        assert len(report["documents"]) == 1
        assert report["documents"][0]["status"] == "部分解析"


def test_interrupted_jobs_are_marked_and_can_be_retried_with_upload(tmp_path):
    database = tmp_path / "tasks.db"
    with TestClient(create_app(database, model=False)) as client:
        report = create_report(client)
        # 尚未提交执行器的排队任务模拟服务退出时的未完成任务
        job = client.app.state.store.create_parse_job(report["id"], "scan.png", "image", 120)
        assert job.status == "排队中"

    # 重新启动后未完成任务标记为已中断且不可直接重试
    with TestClient(create_app(database, model=False)) as client:
        restarted = client.get(f"/api/reports/{report['id']}").json()
        interrupted = restarted["parseJobs"][0]
        assert interrupted["status"] == "已中断"
        assert interrupted["retryable"] is False
        assert "重启" in interrupted["message"]
        retry = client.post(f"/api/reports/{report['id']}/parse-jobs/{job.id}/retry")
        assert retry.status_code == 409
        assert "重新上传" in retry.json()["detail"]

        # 已中断任务可附带新文件重新解析
        uploaded = client.post(
            f"/api/reports/{report['id']}/parse-jobs/{job.id}/retry",
            files={"file": ("manifest.json", manifest(), "application/json")},
        )
        assert uploaded.status_code == 200, uploaded.text
        report, done = wait_job(client, report["id"], job.id, {"已完成"})
        assert done["attempts"] == 1
        assert done["filename"] == "manifest.json"
        assert done["documentStatus"] == "已解析"
        assert report["documents"][0]["status"] == "已解析"


def test_sync_upload_applies_parse_timeout(tmp_path):
    def slow_ocr(filename: str, content: bytes, page: int | None) -> OcrPage:
        time.sleep(1.5)
        return OcrPage(text="转写文本", engine="假引擎")

    app = create_app(tmp_path / "tasks.db", model=False, ocr=slow_ocr, parse_timeout=1)
    with TestClient(app) as client:
        report = create_report(client)
        uploaded = client.post(
            f"/api/reports/{report['id']}/documents",
            files={"file": ("page.jpg", b"fake-jpg", "image/jpeg")},
        )
        assert uploaded.status_code == 201, uploaded.text
        document = uploaded.json()["documents"][0]
        assert document["status"] == "解析失败"
        assert any("超时" in issue for issue in document["issues"])


def test_queue_limits_concurrent_parsing(tmp_path):
    state = {"active": 0, "peak": 0}
    lock = Lock()

    def ocr(filename: str, content: bytes, page: int | None) -> OcrPage:
        with lock:
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
        time.sleep(0.2)
        with lock:
            state["active"] -= 1
        return OcrPage(text="转写文本", engine="假引擎")

    app = create_app(tmp_path / "tasks.db", model=False, ocr=ocr, parse_workers=1)
    with TestClient(app) as client:
        report = create_report(client)
        jobs = []
        for index in range(2):
            uploaded = client.post(
                f"/api/reports/{report['id']}/documents",
                params={"background": "true"},
                files={"file": (f"page-{index}.jpg", b"fake-jpg", "image/jpeg")},
            )
            assert uploaded.status_code == 202, uploaded.text
            jobs.append(uploaded.json()["parseJobs"][0]["id"])
        for job_id in jobs:
            wait_job(client, report["id"], job_id, {"已完成", "部分解析"})
        assert state["peak"] == 1
