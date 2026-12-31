"""报告级模型辅助：假客户端和合成报告，验证引用校验、严格外发、预算与人工采纳"""

import json
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from backend.app.api import create_app
from backend.app.llm import ModelConfig, Reply, ServiceError
from backend.app.report_assist import (
    ReportCandidate,
    ReportExtraction,
    ReportSuggestion,
    adopt_candidate,
    check_extraction,
    clean_extraction,
)
from backend.app.reporting import ReportMetadata
from backend.app.runner import Runner

MANIFEST = {
    "title": "示例流域水资源公报",
    "issuer": "示例水利局",
    "purpose": "内部委托用途",
    "period": "2024年",
    "sections": [
        {
            "heading": "流域概况",
            "page": 2,
            "text": "本报告覆盖示例流域，由多个业务部门联合编制，监测站点密度较高。"
            + "报告整理流域水资源监测统计信息并汇总年度数据变化情况。" * 12,
            "source": "第 2 页",
        }
    ],
    "tables": [
        {
            "caption": "表 1 监测站点统计",
            "page": 5,
            "headers": ["指标", "数量"],
            "rows": [["监测站点", "120"]],
        }
    ],
}


def metadata(**overrides):
    base = {
        "title": "示例流域水资源公报",
        "reportType": "年度水资源公报",
        "issuer": "示例水利局",
        "region": "示例流域",
        "period": "2024年",
        "sharingScope": "内部使用",
        "releaseForm": "原始明细",
        "purpose": "内部委托用途",
        "description": "委托方保密说明内容",
        "context": [],
    }
    base.update(overrides)
    return base


class Script:
    """按提示内容返回预设输出，记录每次发送的内容"""

    def __init__(self, answer):
        self.answer = answer if isinstance(answer, list) else [answer]
        self.sent = []

    def __call__(self, system, user, thinking_disabled=False):
        self.sent.append(user)
        answer = self.answer.pop(0) if len(self.answer) > 1 else self.answer[0]
        if isinstance(answer, Exception):
            raise answer
        return Reply(json.dumps(answer, ensure_ascii=False), "fake-model", 10, 5, 20, 2)


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path / "tasks.db", model=False)
    with TestClient(app) as session:
        script = Script({"summary": "已抽取", "candidates": []})

        class Fake:
            def __init__(self, config):
                pass

            def complete(self, system, user, thinking_disabled=False):
                return script(system, user, thinking_disabled)

        app.state.runner = Runner(
            app.state.store, ModelConfig("https://example.invalid", "key", "fake-model"), Fake
        )
        session.script = script
        session.fake = Fake
        yield session


def make_report(client, **meta):
    response = client.post(
        "/api/reports",
        json={
            "name": "示例报告",
            "metadata": metadata(**meta),
            "fields": [
                {"id": 2, "table": "DEMO_STATION", "tableNote": "", "code": "STNM", "note": ""}
            ],
            "demo": True,
        },
    )
    assert response.status_code == 201, response.text
    report = response.json()
    uploaded = client.post(
        f"/api/reports/{report['id']}/documents",
        files={
            "file": (
                "manifest.json",
                json.dumps(MANIFEST, ensure_ascii=False).encode(),
                "application/json",
            )
        },
    )
    assert uploaded.status_code == 201, uploaded.text
    return uploaded.json()


def use_script(client, answer):
    script = Script(answer)

    class Fake:
        def __init__(self, config):
            pass

        def complete(self, system, user, thinking_disabled=False):
            return script(system, user, thinking_disabled)

    app = client.app
    app.state.runner = Runner(app.state.store, app.state.runner.config, Fake)
    return script


def test_outbound_preview_and_strict_mode(client):
    report = make_report(client)
    url = f"/api/reports/{report['id']}/model/outbound"
    lenient = client.get(url).json()
    assert "流域概况" in json.dumps(lenient, ensure_ascii=False)
    assert "委托方保密说明内容" in lenient["M"]
    assert "多个业务部门" in lenient["D1"]
    assert "STNM" in lenient["F1"]
    assert "表 1 监测站点统计" in lenient["T1"]

    client.put("/api/model/settings", json={"disclosure": "严格"})
    strict = client.get(url).json()
    text = json.dumps(strict, ensure_ascii=False)
    assert "委托方保密说明内容" not in text
    assert "报告标题" not in strict["M"] and "编制单位" not in strict["M"]
    assert "时间范围" not in strict["M"] and "2024年" not in strict["M"]
    assert "示例流域水资源公报" not in text
    assert len(strict["D1"]) < len(lenient["D1"])
    assert "STNM" not in text and len(strict["F1"]) > 0

    # 严格模式下没有文档章节或表格时跳过外发
    plain = client.post(
        "/api/reports",
        json={
            "name": "无原文报告",
            "metadata": metadata(),
            "fields": [
                {"id": 2, "table": "DEMO_STATION", "tableNote": "", "code": "STNM", "note": ""}
            ],
            "demo": True,
        },
    ).json()
    assert client.get(f"/api/reports/{plain['id']}/model/outbound").status_code == 409, (
        "no document should skip"
    )


def test_candidate_citation_validation_and_retry(client):
    report = make_report(client)
    bad = {
        "summary": "有误",
        "candidates": [
            {
                "kind": "区域",
                "value": "不存在的区域",
                "reason": "编造",
                "evidence_ids": ["D1"],
            }
        ],
    }
    good = {
        "summary": "抽取完成",
        "candidates": [
            {
                "kind": "区域",
                "value": "示例流域",
                "reason": "章节写明覆盖示例流域",
                "evidence_ids": ["D1"],
            },
            {
                "kind": "关联部门",
                "value": "多个业务部门",
                "reason": "章节写明多个业务部门联合编制",
                "evidence_ids": ["D1"],
            },
        ],
    }
    missing = {
        "summary": "x",
        "candidates": [{**bad["candidates"][0], "evidence_ids": ["D9"]}],
    }
    script = use_script(client, [missing, good])

    response = client.post(f"/api/reports/{report['id']}/model")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["valid"] is True
    assert len(body["suggestion"]["candidates"]) == 2
    assert "不存在的证据" in script.sent[1]
    assert body["suggestion"]["tokens"] == 30
    assert body["suggestion"]["cachedTokens"] == 4
    assert body["reportUsed"] == 30

    # 取值必须能在引用原文中找到，两轮都失败时保存错误且不采纳
    bad_value = {
        "summary": "x",
        "candidates": [
            {"kind": "区域", "value": "编造区域", "reason": "x", "evidence_ids": ["D1"]}
        ],
    }
    use_script(client, bad_value)
    failed = client.post(f"/api/reports/{report['id']}/model").json()
    assert failed["suggestion"]["error"] and "找不到" in failed["suggestion"]["error"]
    assert failed["valid"] is False
    assert (
        client.post(
            f"/api/reports/{report['id']}/model/adopt",
            json={"version": report["version"], "candidateIndex": 0, "reason": "采纳"},
        ).status_code
        == 409
    )


def test_adopt_rejects_metadata_limits_without_truncating():
    suggestion = ReportSuggestion(
        basisVersion=0,
        fingerprint="f",
        model="fake-model",
        disclosure="宽松",
        time=datetime.now(UTC),
    )
    context = [
        {"kind": "其他", "value": f"上下文 {index}", "source": "合成"} for index in range(100)
    ]
    full = ReportMetadata.model_validate(metadata(context=context))
    candidate = ReportCandidate(kind="其他", value="新增上下文", reason="测试", evidence_ids=["D1"])
    with pytest.raises(ValueError, match="100 项上限"):
        adopt_candidate(full, candidate, suggestion, "核对原文")

    long_region = ReportMetadata.model_validate(metadata(region="区域" * 1000))
    region_candidate = ReportCandidate(
        kind="区域", value="新增区域", reason="测试", evidence_ids=["D1"]
    )
    with pytest.raises(ValueError, match="长度上限"):
        adopt_candidate(long_region, region_candidate, suggestion, "核对原文")

    filled = ReportMetadata.model_validate(
        metadata(sceneProfile={"coverage": {"value": "人工填写覆盖度", "source": "报告说明"}})
    )
    coverage = ReportCandidate(kind="覆盖度", value="全国", reason="测试", evidence_ids=["D1"])
    with pytest.raises(ValueError, match="已有取值"):
        adopt_candidate(filled, coverage, suggestion, "核对原文")


def test_candidate_check_and_dedup():
    evidence = {"D1": "章节：流域概况；覆盖示例流域"}
    extraction = ReportExtraction.model_validate(
        {
            "summary": "",
            "candidates": [
                {"kind": "区域", "value": "示例流域", "reason": "x", "evidence_ids": ["[D1]"]},
                {"kind": "区域", "value": "示例 流域", "reason": "y", "evidence_ids": ["D1"]},
            ],
        }
    )
    cleaned = clean_extraction(extraction)
    assert len(cleaned.candidates) == 1 and cleaned.candidates[0].evidence_ids == ["D1"]
    assert check_extraction(cleaned, evidence) == ""
    missing = ReportExtraction.model_validate(
        {
            "summary": "",
            "candidates": [
                {"kind": "区域", "value": "示例流域", "reason": "x", "evidence_ids": ["D9"]}
            ],
        }
    )
    assert "不存在的证据" in check_extraction(missing, evidence)


def test_adopt_writes_metadata_and_recomputes_without_changing_grade_directly(client):
    report = make_report(client)
    good = {
        "summary": "抽取完成",
        "candidates": [
            {
                "kind": "关联部门",
                "value": "多个业务部门",
                "reason": "章节写明多个业务部门联合编制",
                "evidence_ids": ["D1"],
            },
            {
                "kind": "精度",
                "value": "监测站点密度较高",
                "reason": "章节描述精度",
                "evidence_ids": ["D1"],
            },
        ],
    }
    use_script(client, good)
    state = client.post(f"/api/reports/{report['id']}/model").json()
    before = client.get(f"/api/reports/{report['id']}").json()
    assert before["conclusion"]["grade"] == 3
    adopted = client.post(
        f"/api/reports/{report['id']}/model/adopt",
        json={
            "version": state["suggestion"]["basisVersion"],
            "candidateIndex": 0,
            "reason": "核对原文",
        },
    )
    assert adopted.status_code == 200, adopted.text
    body = adopted.json()
    assert body["version"] == before["version"] + 1
    item = body["metadata"]["context"][0]
    assert item["kind"] == "关联部门" and item["value"] == "多个业务部门"
    assert (
        "fake-model" in item["source"] and "D1" in item["source"] and "核对原文" in item["source"]
    )
    # 采纳只改元数据，级别由规则重新推导（R2 组合放大）
    assert body["conclusion"]["grade"] == 4
    assert any(item["ruleId"] == "R2" for item in body["conclusion"]["adjustments"])

    # 报告版本已变，旧建议失效
    stale = client.get(f"/api/reports/{report['id']}/model").json()
    assert stale["valid"] is False
    assert (
        client.post(
            f"/api/reports/{report['id']}/model/adopt",
            json={
                "version": state["suggestion"]["basisVersion"],
                "candidateIndex": 1,
                "reason": "x",
            },
        ).status_code
        == 409
    )
    # 重新抽取后可采纳场景画像因子
    use_script(client, good)
    fresh = client.post(f"/api/reports/{report['id']}/model").json()
    adopted_scene = client.post(
        f"/api/reports/{report['id']}/model/adopt",
        json={
            "version": fresh["suggestion"]["basisVersion"],
            "candidateIndex": 1,
            "reason": "核对原文",
        },
    )
    assert adopted_scene.status_code == 200, adopted_scene.text
    factor = adopted_scene.json()["metadata"]["sceneProfile"]["precision"]
    assert factor["value"] == "监测站点密度较高" and "模型建议" in factor["source"]


def test_budget_calls_and_offline_review(client):
    report = make_report(client)
    use_script(
        client,
        {
            "summary": "抽取完成",
            "candidates": [
                {
                    "kind": "区域",
                    "value": "示例流域",
                    "reason": "章节写明",
                    "evidence_ids": ["D1"],
                }
            ],
        },
    )
    assert client.post(f"/api/reports/{report['id']}/model").status_code == 200
    client.put(
        "/api/model/settings",
        json={"budgetEnabled": True, "dailyTokens": 2000, "taskTokens": 1000},
    )
    assert client.get(f"/api/reports/{report['id']}/model").json()["budgetLeft"] == 985
    assert client.get("/api/model").json()["usedToday"] == 15
    client.app.state.store.log_report_call(report["id"], 985, {"model": "fake-model"})
    blocked = client.post(f"/api/reports/{report['id']}/model")
    assert blocked.status_code == 409 and "预算" in blocked.json()["detail"]

    # 断网或未配置模型时仍可回看调用记录与已存建议
    client.app.state.runner.config = None
    offline = client.get(f"/api/reports/{report['id']}/model").json()
    assert offline["configured"] is False and offline["suggestion"]["summary"] == "抽取完成"
    calls = client.get(f"/api/reports/{report['id']}/model/calls").json()
    assert len(calls) == 2 and calls[0]["model"] == "fake-model"
    assert "流域概况" in calls[1]["user"] and calls[1]["reply"]
    assert client.post(f"/api/reports/{report['id']}/model").status_code == 409


def test_service_error_returns_503_and_records_call(client):
    report = make_report(client)
    use_script(client, ServiceError("模型服务网络不可用"))
    response = client.post(f"/api/reports/{report['id']}/model")
    assert response.status_code == 503 and "网络不可用" in response.json()["detail"]
    # 失败调用仍计入用量，便于评估 token
    assert client.get(f"/api/reports/{report['id']}/model").json()["reportUsed"] == 0


def test_errors_for_missing_report_and_invalid_requests(client):
    assert client.get("/api/reports/999/model").status_code == 404
    assert client.post("/api/reports/999/model").status_code == 404
    assert client.get("/api/reports/999/model/outbound").status_code == 404
    assert client.get("/api/reports/999/model/calls").status_code == 404
    assert (
        client.post(
            "/api/reports/999/model/adopt",
            json={"version": 0, "candidateIndex": 0, "reason": "x"},
        ).status_code
        == 404
    )
    report = make_report(client)
    assert (
        client.post(
            f"/api/reports/{report['id']}/model/adopt",
            json={"version": 0, "candidateIndex": 0, "reason": "x"},
        ).status_code
        == 409
    )
