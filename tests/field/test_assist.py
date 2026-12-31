"""模型辅助判定：全部使用假客户端和合成数据，不发出真实请求"""

import json
import time
from io import BytesIO
from urllib.error import HTTPError, URLError

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from backend.app.api import create_app
from backend.app.assist import (
    Skip,
    allowed_paths,
    field_evidence,
    option_path,
    standard_evidence,
    suggest,
)
from backend.app.domain import (
    Candidate,
    Catalog,
    Metadata,
    StandardField,
    StandardReference,
    decide,
)
from backend.app.llm import ChatClient, ModelConfig, ModelError, Reply, ServiceError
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
        self.thinking_disabled = []

    def __call__(self, system, user, thinking_disabled=False):
        self.sent.append(user)
        self.thinking_disabled.append(thinking_disabled)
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
    cat.rules["示例表-水位"] = [
        Candidate(path="业务 / 水文 / 实时", grade=2, source="已核对规则"),
        Candidate(path="业务 / 水文 / 预报", grade=3, source="另一规则"),
    ]
    target = row(cat=cat)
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
    result = suggest(target, cat, [], ModelSettings(), script)
    assert not result.error and result.proposal.path == "业务 / 水文 / 实时"
    assert "不在可选分类路径中" in script.sent[1]
    assert result.candidate is None and result.tokens == 45
    assert script.thinking_disabled == [False, False, False]
    # 审查要求修订时重做一轮，第二轮结论直接保留
    script = Script(
        classify=[{**good, "grade": 2}],
        assess=[
            {"status": "修订", "feedback": "理由不足"},
            {"status": "人工复核", "feedback": "缺规模"},
        ],
    )
    result = suggest(target, cat, [], ModelSettings(), script)
    assert result.rounds == 2 and result.candidate == 0
    assert result.assessment.status == "人工复核" and "理由不足" in script.sent[2]


def test_only_standard_reference_skips_assessment_without_approving():
    proposal = {
        "path": "业务 / 水文 / 实时",
        "grade": 2,
        "classification_reason": "合成依据",
        "grading_reason": "最低参考",
        "evidence_ids": ["S"],
    }
    script = Script(classify=[proposal])
    result = suggest(row(), catalog(), [], ModelSettings(), script, skip_reference_review=True)
    assert not result.error
    assert result.assessment.status == "未审查"
    assert "仅标准参考" in result.assessment.feedback
    assert script.thinking_disabled == [False]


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


def test_term_review_thinking_only_affects_term_stage():
    script = Script(
        term=[{"term": "示例表-测站代码", "reason": "缩写", "evidence_ids": ["F"]}],
        equal=[{"match": "", "reason": ""}],
        assess=[{"status": "通过"}],
    )
    target = row("ST_EX_R", "STCD", term="")
    suggest(target, catalog(), [], ModelSettings(), script, term_review_thinking_disabled=True)
    # 术语建议与等价判断保留推理，只关闭术语审查推理
    assert script.thinking_disabled == [False, False, True]
    script = Script(
        classify=[
            {
                "path": "业务 / 水文 / 实时",
                "grade": 2,
                "classification_reason": "监测",
                "grading_reason": "常用",
                "evidence_ids": ["S"],
            }
        ],
        assess=[{"status": "通过"}],
    )
    suggest(row(), catalog(), [], ModelSettings(), script, term_review_thinking_disabled=True)
    assert script.thinking_disabled == [False, False]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("backend.app.routes.tasks.CATALOG", catalog())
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

        def complete(self, system, user, thinking_disabled=False):
            return script(system, user, thinking_disabled)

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


def test_empty_rows_filters_out_all_and_active_run_blocks_delete(client):
    import threading

    task = make_task(client)
    assert client.post(f"/api/tasks/{task['id']}/model", json={"rows": []}).status_code == 202
    assert wait(client, task["id"])["total"] == 0
    # 运行中的批次阻止删除任务，避免后台线程写入已删除任务
    client.app.state.runner.active[task["id"]] = threading.Event()
    try:
        blocked = client.delete(f"/api/tasks/{task['id']}")
        assert blocked.status_code == 409
    finally:
        client.app.state.runner.active.pop(task["id"], None)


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
    # 调用记录留存实际发送内容和原始返回，模型不可用时也能回看
    client.app.state.runner.config = None
    calls = client.get(f"/api/tasks/{task['id']}/rows/2/calls").json()
    assert len(calls) >= 2 and all(c["model"] == "fake-model" and c["reply"] for c in calls)
    run_ids = {c["runId"] for c in calls}
    assert len(run_ids) >= 2 and "ST_EX_R" in calls[0]["user"]
    # 批量只采纳审查通过的建议；采纳后复核记录写明来源
    result = client.post(
        f"/api/tasks/{task['id']}/adopt", json={"rows": [2, 3, 4], "reason": "批量核对"}
    ).json()
    assert {r["id"] for r in result["adopted"]} == {2, 3} and result["skipped"] == {
        "4": "没有有效建议"
    }
    adopted = {r["id"]: r for r in result["adopted"]}
    assert (
        client.get(f"/api/tasks/{task['id']}").json()["suggestions"]["2"]["assessment"]["status"]
        == "通过"
    )
    assert adopted[2]["status"] == "已复核" and adopted[2]["result"]["grade"] == 3
    assert adopted[2]["history"][0]["adopted"] == f"fake-model · {PROMPT_VERSION}"
    assert adopted[3]["term"] == "示例表-测站编码" and adopted[3]["status"] == "已匹配"
    assert "人工采纳模型术语建议" in adopted[3]["termSource"]
    # 行已复核，旧建议失效，不能再次采纳
    again = client.post(f"/api/tasks/{task['id']}/rows/3/adopt", json={"version": 0, "reason": "x"})
    assert again.status_code == 409
    # 导出的复核说明区分采纳模型建议与人工判断
    sheet = load_workbook(BytesIO(client.get(f"/api/tasks/{task['id']}/export").content)).active
    notes = [cell.value for cell in sheet[1]].index("复核说明")
    assert (
        sheet.cell(3, notes + 1).value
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


def test_service_error_stops_batch(client):
    task = make_task(client)

    class Down:
        def __init__(self, config):
            pass

        def complete(self, system, user, thinking_disabled=False):
            raise ServiceError("模型服务网络不可用")

    app = client.app
    app.state.runner = Runner(app.state.store, app.state.runner.config, Down)
    client.post(f"/api/tasks/{task['id']}/model", json={})
    run = wait(client, task["id"])
    assert run["status"] == "已中断" and "网络不可用" in run["message"]
    # 不为任何行记录失败建议，恢复后重新发起即可继续
    assert run["done"] == 0 and client.get(f"/api/tasks/{task['id']}").json()["suggestions"] == {}


@pytest.mark.parametrize(
    ("error", "kind", "text"),
    [
        (HTTPError("u", 401, "", {}, None), ServiceError, "请检查密钥"),
        (HTTPError("u", 400, "", {}, None), ModelError, "HTTP 400"),
        (HTTPError("u", 503, "", {}, None), ServiceError, "暂不可用"),
        (URLError("refused"), ServiceError, "网络不可用"),
        (TimeoutError(), ServiceError, "超时"),
    ],
)
def test_client_error_kinds(monkeypatch, error, kind, text):
    monkeypatch.setattr("backend.app.llm.time.sleep", lambda _: None)
    chat = ChatClient(ModelConfig("https://example.invalid", "test-key", "fake-model"))
    calls = []

    def fail(request, timeout):
        calls.append(request)
        raise error

    monkeypatch.setattr(chat.opener, "open", fail)
    with pytest.raises(ModelError, match=text) as caught:
        chat.complete("s", "u")
    assert type(caught.value) is kind and "test-key" not in str(caught.value)
    # 鉴权和请求格式错误不重试，其余重试到上限
    assert len(calls) == (1 if getattr(error, "code", 0) in (400, 401) else 3)


def test_client_only_disables_thinking_when_requested(monkeypatch):
    chat = ChatClient(ModelConfig("https://example.invalid", "test-key", "fake-model"))
    payloads = []

    class Response(BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.close()

    def respond(request, timeout):
        payloads.append(json.loads(request.data))
        return Response(
            b'{"choices":[{"message":{"content":"{}"}}],"usage":{"prompt_tokens_details":{"cached_tokens":12}}}'
        )

    monkeypatch.setattr(chat.opener, "open", respond)
    default = chat.complete("s", "u")
    disabled = chat.complete("s", "u", thinking_disabled=True)
    assert default.cached_prompt_tokens == disabled.cached_prompt_tokens == 12
    assert "thinking" not in payloads[0]
    assert payloads[1]["thinking"] == {"type": "disabled"}


def test_allowed_paths_floor_and_usual_grade():
    data = catalog()
    data.rules["灌区面积"] = [Candidate(path="基础 / 工程 / 灌区", grade=3, source="规则 4")] * 2
    paths = allowed_paths(data)
    # 规则库出现最多的级别作常用级别，最低级别只来自标准参考
    assert paths["基础 / 工程 / 灌区"] == (1, 3)
    assert paths["业务 / 水文 / 实时"] == (2, 2)
    data.adoptedGrades["业务 / 水文 / 实时"] = Candidate(
        path="业务 / 水文 / 实时", grade=3, source="采信人工"
    )
    assert allowed_paths(data)["业务 / 水文 / 实时"] == (2, 3)
    assert option_path("基础 / 工程 / 灌区（最低 1 级）") == "基础 / 工程 / 灌区"
    assert option_path("基础 / 工程 / 灌区 | 常用 3 级，最低 1 级") == "基础 / 工程 / 灌区"


def test_bracketed_evidence_ids_are_accepted():
    target = row()
    script = Script(
        classify=[
            {
                "path": "业务 / 水文 / 实时 | 常用 2 级，最低 2 级",
                "grade": 2,
                "classification_reason": "监测",
                "grading_reason": "常用",
                "evidence_ids": ["[S]", "[C1]"],
            }
        ],
        assess=[{"status": "通过"}],
    )
    result = suggest(target, catalog(), [], ModelSettings(), script)
    assert result.error == "" and result.proposal.evidence_ids == ["S", "C1"]
    assert result.proposal.path == "业务 / 水文 / 实时"


def test_standard_evidence_lists_related_groups_with_stable_ids():
    cat = catalog()
    paths = [
        "基础 / 工程 / 灌区",
        "基础 / 工程 / 堤防",
        "管理 / 监督 / 质量",
        "水利业务数据 / 水文 / 实时",
    ]
    cat.standardReferences = [
        StandardReference(id=str(i), path=p, minimumGrade=3, note="", source="A.1")
        for i, p in enumerate(paths, 1)
    ]
    # 只列候选所在二级类和水文条目，编号沿用表内顺序
    assert list(standard_evidence(cat, {"基础 / 工程 / 灌区"})) == ["R1", "R2", "R4"]
    assert list(standard_evidence(cat, set())) == ["R4"]
