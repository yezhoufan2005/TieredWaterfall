"""模型辅助判定：全部使用假客户端和合成数据，不发出真实请求"""

import json
import time
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from backend.app.api import create_app
from backend.app.assist import Skip, field_evidence, suggest
from backend.app.domain import Candidate, Catalog, Metadata, StandardField, decide
from backend.app.llm import ModelConfig, Reply
from backend.app.runner import Runner
from backend.app.suggestions import PROMPT_VERSION, ModelSettings


def standard(name="水位", table="示例表"):
    return StandardField(
        tableName=table,
        name=name,
        source="合成标准",
        dataType="N(7,3)",
        unit="m",
        description=f"合成{name}定义",
        purpose="合成表用途",
    )


def catalog():
    hydro = Candidate(path="业务 / 水文 / 实时", grade=2, source="表级参考", reference=True)
    return Catalog(
        version="test-v1",
        fields={
            "ST_EX_R.Z": standard(),
            "ST_EX_R.Q": standard("流量"),
            "ST_EX_R.STNO": standard("测站编码"),
        },
        rules={
            "灌区名称": [
                Candidate(path="基础 / 工程 / 灌区", grade=2, source="规则 1"),
                Candidate(path="基础 / 对象 / 取用水户", grade=3, source="规则 2"),
            ],
            "示例表-测站编码": [Candidate(path="基础 / 测站", grade=2, source="规则 3")],
        },
        tableReferences={"ST_EX_R": hydro},
        fieldIndex={"Z": "ST_EX_R.Z"},
    )


class Script:
    """按提示内容返回预设 JSON，记录每次发送的内容"""

    def __init__(self, **answers):
        self.answers = {key: list(value) for key, value in answers.items()}
        self.sent = []

    def __call__(self, system, user):
        self.sent.append(user)
        kind = (
            "assess"
            if "审查员" in system
            else "equal"
            if "含义完全相同" in system
            else "term"
            if "元数据分析" in system
            else "classify"
        )
        queue = self.answers[kind]
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        return Reply(json.dumps(answer, ensure_ascii=False), "fake-model", 10, 5, 1)


def row(table="ST_EX_R", code="Z", note="", term="示例表-水位", cat=None):
    field = Metadata(id=2, table=table, tableNote="", code=code, note=note)
    return decide(field, term, "合成来源", cat or catalog(), [], "")


def test_strict_mode_limits_outbound_content():
    cat = catalog()
    lenient, strict = ModelSettings(), ModelSettings(disclosure="严格")
    target = row(note="委托方的字段描述")
    assert "委托方的字段描述" in field_evidence(target, cat, lenient)["F"]
    sent = field_evidence(target, cat, strict)
    assert "委托方" not in json.dumps(sent, ensure_ascii=False) and "S" in sent
    # 附录 B 字段索引可定位的扩展表字段可以发送，无法定位的跳过
    assert "S" in field_evidence(row("ST_EXT_E", "Z", term=""), cat, strict)
    with pytest.raises(Skip, match="未定义"):
        field_evidence(row("ST_EXT_E", "X", term=""), cat, strict)
    edited = target.model_copy(update={"history": [object()]})
    with pytest.raises(Skip, match="人工修正"):
        field_evidence(edited, cat, strict)


def test_classification_retries_invalid_path_and_revision():
    cat = catalog()
    good = {
        "path": "业务 / 水文 / 实时",
        "grade": 3,
        "classification_reason": "监测数据",
        "grading_reason": "实时水情",
        "evidence_ids": ["S", "C1"],
    }
    script = Script(
        classify=[{**good, "path": "不存在的路径"}, good],
        assess=[{"status": "通过"}],
    )
    result = suggest(row(), cat, [], ModelSettings(), script)
    assert not result.error and result.proposal.path == "业务 / 水文 / 实时"
    assert "不在可选分类路径中" in script.sent[1]
    assert result.candidate is None and result.tokens == 45
    # 审查要求修订时重做一轮，第二轮结论直接保留
    script = Script(
        classify=[{**good, "grade": 2}],
        assess=[
            {"status": "修订", "feedback": "理由不足"},
            {"status": "人工复核", "feedback": "缺规模"},
        ],
    )
    result = suggest(row(), cat, [], ModelSettings(), script)
    assert result.rounds == 2 and result.candidate == 0
    assert result.assessment.status == "人工复核" and "理由不足" in script.sent[2]


def test_invalid_output_and_grade_below_reference_become_errors():
    bad = {
        "path": "业务 / 水文 / 实时",
        "grade": 1,
        "classification_reason": "x",
        "grading_reason": "y",
        "evidence_ids": ["S"],
    }
    result = suggest(row(), catalog(), [], ModelSettings(), Script(classify=[bad]))
    assert "最低 2 级" in result.error and result.proposal is None
    result = suggest(row(), catalog(), [], ModelSettings(), Script(classify=["不是对象"]))
    assert "不符合约定" in result.error


def test_term_suggestion_maps_to_equivalent_rule_term():
    script = Script(
        term=[{"term": "示例表-测站代码", "reason": "STCD 常表示测站编码", "evidence_ids": ["F"]}],
        equal=[{"match": "示例表-测站编码", "reason": "代码与编码同义"}],
        assess=[{"status": "通过"}],
    )
    target = row("ST_EX_R", "STCD", term="")
    result = suggest(target, catalog(), [], ModelSettings(), script)
    assert result.stage == "术语" and result.term.term == "示例表-测站编码"
    # 模型给出列表外的“等价”术语时不采用
    script.answers["equal"] = [{"match": "编造的术语", "reason": ""}]
    assert suggest(target, catalog(), [], ModelSettings(), script).term.term == "示例表-测站代码"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("backend.app.api.CATALOG", catalog())
    app = create_app(tmp_path / "tasks.db", model=False)
    script = Script(
        classify=[
            {
                "path": "业务 / 水文 / 实时",
                "grade": 3,
                "classification_reason": "监测",
                "grading_reason": "实时",
                "evidence_ids": ["S"],
            }
        ],
        assess=[{"status": "通过"}],
        term=[{"term": "示例表-测站编码", "reason": "缩写", "evidence_ids": ["F"]}],
        equal=[{"match": "", "reason": ""}],
    )

    class Fake:
        def __init__(self, config):
            pass

        def complete(self, system, user):
            return script(system, user)

    with TestClient(app) as session:
        config = ModelConfig("https://example.invalid", "test-key", "fake-model")
        app.state.runner = Runner(app.state.store, config, Fake)
        session.script = script
        yield session


def wait(client, task_id):
    for _ in range(100):
        run = client.get(f"/api/tasks/{task_id}/model").json()
        if run["status"] != "运行中":
            return run
        time.sleep(0.02)
    raise AssertionError("批量运行未结束")


def make_task(client):
    fields = [
        {"id": 2, "table": "ST_EX_R", "code": "Z", "tableNote": "", "note": ""},
        {"id": 3, "table": "ST_EX_R", "code": "STCD", "tableNote": "", "note": ""},
        {"id": 4, "table": "ST_EX_R", "code": "STNO", "tableNote": "", "note": ""},
    ]
    response = client.post("/api/tasks", json={"name": "合成", "fields": fields, "demo": True})
    return response.json()


def test_run_adopt_and_stale_suggestions(client):
    task = make_task(client)
    assert client.post(f"/api/tasks/{task['id']}/model", json={}).status_code == 202
    run = wait(client, task["id"])
    assert run["status"] == "已完成" and run["done"] == 2 and run["tokens"] > 0
    assert client.get(f"/api/tasks/{task['id']}/model/usage").json()["used"] == run["tokens"]
    # 再次发起时跳过仍有效的建议，retry 才重做
    client.post(f"/api/tasks/{task['id']}/model", json={})
    assert wait(client, task["id"])["total"] == 0
    client.post(f"/api/tasks/{task['id']}/model", json={"retry": True})
    assert wait(client, task["id"])["total"] == 2
    suggestions = client.get(f"/api/tasks/{task['id']}").json()["suggestions"]
    assert set(suggestions) == {"2", "3"} and suggestions["3"]["stage"] == "术语"
    # 批量只采纳审查通过的建议；采纳后复核记录写明来源
    result = client.post(
        f"/api/tasks/{task['id']}/adopt", json={"rows": [2, 3, 4], "reason": "批量核对"}
    ).json()
    assert {r["id"] for r in result["adopted"]} == {2, 3} and result["skipped"] == {
        "4": "没有有效建议"
    }
    adopted = {r["id"]: r for r in result["adopted"]}
    assert adopted[2]["status"] == "已复核" and adopted[2]["result"]["grade"] == 3
    assert adopted[2]["history"][0]["adopted"] == f"fake-model · {PROMPT_VERSION}"
    assert adopted[3]["term"] == "示例表-测站编码" and adopted[3]["status"] == "已匹配"
    assert "人工采纳模型术语建议" in adopted[3]["termSource"]
    # 行已复核，旧建议失效，不能再次采纳
    again = client.post(f"/api/tasks/{task['id']}/rows/2/adopt", json={"version": 0, "reason": "x"})
    assert again.status_code == 409
    # 导出的复核说明区分采纳模型建议与人工判断
    sheet = load_workbook(BytesIO(client.get(f"/api/tasks/{task['id']}/export").content)).active
    notes = [cell.value for cell in sheet[1]].index("复核说明")
    assert (
        sheet.cell(2, notes + 1).value
        == f"批量核对（采纳模型建议 · fake-model · {PROMPT_VERSION}）"
    )


def test_budget_blocks_new_runs(client):
    task = make_task(client)
    client.post(f"/api/tasks/{task['id']}/model", json={"rows": [2]})
    used = wait(client, task["id"])["tokens"]
    settings = {"budgetEnabled": True, "dailyTokens": 1000, "taskTokens": 1000}
    assert client.put("/api/model/settings", json=settings).status_code == 200
    status = client.get("/api/model").json()
    assert status["settings"]["taskTokens"] == 1000 and status["usedToday"] == used
    assert client.get(f"/api/tasks/{task['id']}/model/usage").json()["left"] == 1000 - used
    client.app.state.store.log_call(0, task["id"], 2, 1000, {})
    blocked = client.post(f"/api/tasks/{task['id']}/model", json={"retry": True})
    assert blocked.status_code == 409 and "预算" in blocked.json()["detail"]
    client.put("/api/model/settings", json={"budgetEnabled": False})
    assert client.post(f"/api/tasks/{task['id']}/model", json={"retry": True}).status_code == 202
    wait(client, task["id"])


def test_outbound_preview_follows_disclosure(client):
    task = make_task(client)
    url = f"/api/tasks/{task['id']}/rows/3/outbound"
    assert "ST_EX_R" in client.get(url).json()["F"]
    client.put("/api/model/settings", json={"disclosure": "严格"})
    assert client.get(url).status_code == 409
    assert client.get("/api/model").json()["configured"] is True
