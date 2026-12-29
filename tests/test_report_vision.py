"""视觉模型图片辅助：只产生待核对描述与候选，严格模式跳过，调用记录可回看"""

import json
import time

from fastapi.testclient import TestClient

from backend.app.api import create_app
from backend.app.documents import VisionPage, parse_document
from backend.app.llm import ModelConfig, Reply
from backend.app.runner import Runner

VISION_TEXT = "图 1 示例流域 2024 年径流量趋势；图例为实测值；来源：示例公报第 8 页"


class VisionRecorder:
    def __init__(self, result=None, error=None):
        self.calls = []
        self.result = result
        self.error = error

    def __call__(self, filename, content, hint):
        self.calls.append((filename, content, hint))
        if self.error:
            raise self.error
        if self.result is not None:
            return self.result
        return VisionPage(
            text=VISION_TEXT,
            engine="fake-vision",
            model="fake-vision",
            issues=["图例文字较小"],
            tokens=12,
            latencyMs=30,
        )


def test_parse_image_with_vision_engine_only():
    vision = VisionRecorder()
    document = parse_document("graph.png", b"\x89PNG\r\n", vision=vision)
    assert document.status == "部分解析"
    assert document.method == "视觉（fake-vision）"
    section = document.sections[0]
    assert section.origin == "视觉"
    assert section.heading == "视觉观察"
    assert section.source == "图片第 1 页（视觉模型 · fake-vision）"
    assert "径流量趋势" in section.text
    assert any("视觉模型" in issue and "人工核对" in issue for issue in document.issues)
    assert any("图例文字较小" in issue for issue in document.issues)
    assert vision.calls[0][0] == "graph.png"


def test_parse_image_vision_failure_stays_manual():
    document = parse_document(
        "graph.png", b"\x89PNG\r\n", vision=VisionRecorder(error=RuntimeError("服务不可用"))
    )
    assert document.status == "需人工补录"
    assert document.sections == []
    assert any("视觉模型失败" in issue for issue in document.issues)


def test_vision_upload_records_call_and_uses_visual_evidence(tmp_path):
    vision = VisionRecorder()
    app = create_app(tmp_path / "tasks.db", model=False, vision=vision)
    with TestClient(app) as client:
        report = create_report(client)
        uploaded = client.post(
            f"/api/reports/{report['id']}/documents",
            files={"file": ("graph.png", b"\x89PNG\r\n", "image/png")},
        )
        assert uploaded.status_code == 201, uploaded.text
        body = uploaded.json()
        document = body["documents"][0]
        assert document["status"] == "部分解析"
        assert document["sections"][0]["origin"] == "视觉"
        assert len(vision.calls) == 1

        calls = client.get(f"/api/reports/{report['id']}/model/calls").json()
        assert calls[0]["model"] == "fake-vision"
        assert calls[0]["tokens"] == 12
        assert "graph.png" in calls[0]["user"]
        assert "base64" not in calls[0]["user"]

        lenient = client.get(f"/api/reports/{report['id']}/model/outbound").json()
        assert "径流量趋势" in json.dumps(lenient, ensure_ascii=False)

        # 严格模式不再外发视觉模型生成的描述
        client.put("/api/model/settings", json={"disclosure": "严格"})
        strict = client.get(f"/api/reports/{report['id']}/model/outbound")
        assert strict.status_code == 409
        assert "视觉模型" in strict.json()["detail"]

        # 回到宽松模式，候选校验通过后须人工采纳才写入元数据
        client.put("/api/model/settings", json={"disclosure": "宽松"})
        script = Script(
            {
                "summary": "图像候选",
                "candidates": [
                    {
                        "kind": "区域",
                        "value": "示例流域",
                        "reason": "图题注明示例流域",
                        "evidence_ids": ["D1"],
                    }
                ],
            }
        )
        inject_model(app, script)
        generated = client.post(f"/api/reports/{report['id']}/model")
        assert generated.status_code == 200, generated.text
        suggestion = generated.json()["suggestion"]
        assert suggestion["candidates"][0]["value"] == "示例流域"
        before = client.get(f"/api/reports/{report['id']}").json()
        adopted = client.post(
            f"/api/reports/{report['id']}/model/adopt",
            json={
                "version": before["version"],
                "candidateIndex": 0,
                "reason": "已核对图题",
            },
        )
        assert adopted.status_code == 200, adopted.text
        after = adopted.json()
        assert after["metadata"]["region"] == "示例流域"
        assert after["conclusion"]["grade"] == before["conclusion"]["grade"]


def test_strict_mode_skips_vision_on_upload_and_background_parse(tmp_path):
    vision = VisionRecorder()
    app = create_app(tmp_path / "tasks.db", model=False, vision=vision)
    with TestClient(app) as client:
        report = create_report(client)
        client.put("/api/model/settings", json={"disclosure": "严格"})
        uploaded = client.post(
            f"/api/reports/{report['id']}/documents",
            files={"file": ("graph.png", b"\x89PNG\r\n", "image/png")},
        )
        assert uploaded.status_code == 201, uploaded.text
        document = uploaded.json()["documents"][0]
        assert document["status"] == "需人工补录"
        assert document["sections"] == []
        assert vision.calls == []
        assert client.get(f"/api/reports/{report['id']}/model/calls").json() == []

        # 宽松模式后台解析调用视觉模型，完成后文档包含视觉描述
        client.put("/api/model/settings", json={"disclosure": "宽松"})
        queued = client.post(
            f"/api/reports/{report['id']}/documents",
            params={"background": "true"},
            files={"file": ("background.png", b"\x89PNG\r\n", "image/png")},
        )
        assert queued.status_code == 202, queued.text
        job_id = queued.json()["parseJobs"][0]["id"]
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            current = client.get(f"/api/reports/{report['id']}").json()
            job = next(item for item in current["parseJobs"] if item["id"] == job_id)
            if job["status"] == "已完成":
                break
            time.sleep(0.02)
        else:
            raise AssertionError("后台视觉解析未完成")
        section = current["documents"][-1]["sections"][0]
        assert section["origin"] == "视觉"
        assert len(vision.calls) == 1


class Script:
    def __init__(self, answer):
        self.answer = answer
        self.sent = []

    def __call__(self, system, user, thinking_disabled=False):
        self.sent.append(user)
        return Reply(json.dumps(self.answer, ensure_ascii=False), "fake-model", 10, 5, 20, 2)


def inject_model(app, script):
    class Fake:
        def __init__(self, config):
            pass

        def complete(self, system, user, thinking_disabled=False):
            return script(system, user, thinking_disabled)

    app.state.runner = Runner(
        app.state.store, ModelConfig("https://example.invalid", "key", "fake-model"), Fake
    )


def create_report(client):
    response = client.post(
        "/api/reports",
        json={
            "name": "视觉辅助报告",
            "metadata": {
                "title": "示例水资源公报",
                "reportType": "年度水资源公报",
                "region": "",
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
