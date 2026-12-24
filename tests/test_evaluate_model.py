"""开发集评估脚本：合成数据与假模型，不读材料、不发请求"""

from backend.app.domain import Candidate, Catalog, StandardField
from backend.app.llm import Reply
from backend.app.suggestions import ModelSettings
from scripts.evaluate_model import infer, path_key, record_rows, sample, score


def catalog():
    field = StandardField(
        tableName="示例表",
        name="水位",
        source="合成",
        dataType="N",
        unit="m",
        description="合成定义",
        purpose="合成用途",
    )
    return Catalog(
        version="eval-v1",
        fields={"ST_EX_R.Z": field},
        rules={"灌区名称": [Candidate(path="基础数据 / 工程 / 灌区", grade=3, source="规则")]},
        tableReferences={
            "ST_EX_R": Candidate(
                path="水利业务数据 / 水文 / 实时", grade=2, source="参考", reference=True
            )
        },
    )


SOURCE = {
    2: {"表名": "ST_EX_R", "表描述": "", "字段名": "Z", "字段描述": ""},
    3: {"表名": "UNKNOWN_E", "表描述": "", "字段名": "X", "字段描述": ""},
}


def fake(system, user):
    if "审查员" in system:
        content = '{"status": "通过"}'
    elif "规则库术语" in system:
        content = '{"match": "", "reason": ""}'
    elif "元数据分析" in system:
        content = '{"term": "未知表-某字段", "reason": "推断", "evidence_ids": ["F"]}'
    else:
        content = (
            '{"path": "水利业务数据 / 水文 / 实时", "grade": 2, "classification_reason": "水位",'
            ' "grading_reason": "常用", "evidence_ids": ["S"]}'
        )
    return Reply(content, "fake", 10, 5, 1)


def test_infer_caches_and_scores_against_labels(tmp_path):
    data = catalog()
    rows = record_rows(SOURCE, SOURCE, data)
    cache = tmp_path / "cache.jsonl"
    items = infer(rows, rows, data, ModelSettings(), fake, cache)
    assert {i["id"] for i in items} == {2, 3} and len(cache.read_text().splitlines()) == 2
    # 缓存命中时不再调用模型
    assert len(infer(rows, rows, data, ModelSettings(), None, cache)) == 2
    labels = {
        2: {"业务术语": "示例表-水位", "分类": "水利业务数据-水文-实时", "分级": "3级"},
        3: {"业务术语": "注解符号表-ASCII值", "分类": "其他数据-其他数据-其他数据", "分级": "2级"},
    }
    report = score(items, rows, labels, data)
    assert report["classification"]["classification"]["rate"] == 1.0
    assert report["classification"]["grade"]["rate"] == 0.0
    assert report["term"]["agreement"]["total"] == 1
    assert report["tokens"] > 0


def test_path_key_and_sample():
    assert path_key("基础数据 / 监测站(点) / 水文测站", True) == path_key(
        "水利基础数据-监测站 (点)-水文测站"
    )
    assert path_key("行政管理数据-监督-质量监督", True) == path_key(
        "管理数据 / 监督 / 质量监督", True
    )
    data = catalog()
    rows = record_rows(SOURCE, SOURCE, data)
    assert [r.id for r in sample(rows, 1)] == [2, 3]
