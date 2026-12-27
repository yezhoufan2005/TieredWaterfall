"""模型评估脚本：合成数据与假模型，不读材料、不发请求"""

import pytest

from backend.app.domain import Candidate, Catalog, StandardField
from backend.app.llm import Reply
from backend.app.suggestions import ModelSettings
from scripts import evaluate_model
from scripts.evaluate_model import (
    adjudicate_labels,
    cache_key,
    check_freeze,
    infer,
    path_key,
    pipeline,
    record_rows,
    sample,
    score,
)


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


def fake(system, user, thinking_disabled=False):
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


def test_cache_key_separates_speed_variants():
    data = catalog()
    settings = ModelSettings()
    variants = {
        cache_key(2, settings, data, False, False, False),
        cache_key(2, settings, data, True, False, False),
        cache_key(2, settings, data, False, True, False),
        cache_key(2, settings, data, False, False, True),
        cache_key(2, settings, data, True, True, True),
        cache_key(2, settings, data, term_review_thinking_disabled=True),
    }
    assert len(variants) == 6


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


def test_source_adjudication_applies_only_explicit_standard_decisions():
    data = catalog()
    data.fieldRules["ST_EX_R.Z"] = Candidate(
        path="水利业务数据 / 水文 / 实时", grade=3, source="标准派生 · 合成证据"
    )
    rows = record_rows(SOURCE, SOURCE, data)
    labels = {
        2: {"业务术语": "示例表-水位", "分类": "水利基础数据-水利工程-水库", "分级": "3级"},
        3: {"业务术语": "未知", "分类": "水利业务数据-水资源-水域岸线", "分级": "3级"},
    }
    reviewed, counts = adjudicate_labels(rows, labels, data)
    assert reviewed[2]["分类"] == "水利业务数据 / 水文 / 实时"
    assert reviewed[2]["分级"] == "3级"
    assert reviewed[3]["分类"] == "水利业务数据 / 河湖管理 / 水域岸线"
    assert counts == {"字段级标准证据裁定": 1, "末级名称对应表 A.1": 1}
    assert labels[2]["分类"] == "水利基础数据-水利工程-水库"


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


def test_pipeline_metrics_follow_roadmap_denominators():
    data = catalog()
    data.rules["示例表-水位"] = [
        Candidate(path="水利业务数据 / 水文 / 实时", grade=2, source="规则")
    ]
    source = {**SOURCE, 4: {"表名": "ST_EX_R", "表描述": "", "字段名": "Z", "字段描述": ""}}
    rows = record_rows(source, source, data)
    labels = {
        2: {"业务术语": "示例表-水位", "分类": "水利业务数据-水文-实时", "分级": "2级"},
        3: {"业务术语": "", "分类": "", "分级": ""},
        4: {"业务术语": "其他", "分类": "", "分级": ""},
    }
    report = pipeline(rows, labels)
    assert report["term_confirmed"] == {"hit": 2, "total": 3, "rate": 0.6667}
    assert report["term_agreement"]["hit"] == 1 and report["term_agreement"]["total"] == 2
    assert report["stage2_completed"]["hit"] == 2 and report["coverage"]["total"] == 3
    # 缺标签的行不进入一致率分母
    assert report["completed_joint"] == {"hit": 1, "total": 1, "rate": 1.0}
    assert report["labeled_joint"]["total"] == 1
    assert report["pending"] == {"待确认": 1}


def test_holdout_requires_matching_freeze(monkeypatch):
    frozen = {
        "commit": "a",
        "catalog": "c1",
        "promptVersion": "p1",
        "model": "m",
        "endpointFingerprint": "e1",
        "split": "s",
    }
    check_freeze(frozen, dict(frozen))
    with pytest.raises(ValueError, match="catalog"):
        check_freeze(frozen, {**frozen, "catalog": "c2"})
    with pytest.raises(ValueError, match="endpointFingerprint"):
        check_freeze(frozen, {**frozen, "endpointFingerprint": "e2"})
    # 提交前进时只要推断代码未改即可
    monkeypatch.setattr(evaluate_model, "git", lambda *args: "")
    check_freeze(frozen, {**frozen, "commit": "b"})
    monkeypatch.setattr(evaluate_model, "git", lambda *args: "backend/app/assist.py")
    with pytest.raises(ValueError, match="assist.py"):
        check_freeze(frozen, {**frozen, "commit": "b"})
    # 不启用倾向的对照组总是允许；启用的倾向须与冻结记录一致，旧记录不含倾向即拒绝
    check_freeze(frozen, {**frozen, "tendencies": None})
    with pytest.raises(ValueError, match="业务倾向"):
        check_freeze(frozen, {**frozen, "tendencies": "t1"})
    check_freeze({**frozen, "tendencies": "t1"}, {**frozen, "tendencies": "t1"})
    with pytest.raises(ValueError, match="业务倾向"):
        check_freeze({**frozen, "tendencies": "t1"}, {**frozen, "tendencies": "t2"})
