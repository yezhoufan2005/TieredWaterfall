"""报告级评估：合成基准、消融、人工核对子集与公开结构计数，只使用合成数据"""

import json
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from backend.app.api import create_app
from backend.app.report_assist import ReportCandidate, ReportSuggestion
from backend.app.reporting import report_fingerprint
from scripts.evaluate_reports import (
    evaluate_benchmark,
    evaluate_manual,
    evaluate_templates,
    public_structure,
)
from scripts.sync_report_subset import build_subset


def build_pdf(text: str = "") -> bytes:
    if text:
        lines = text.splitlines()
        parts = [b"BT /F1 12 Tf 72 720 Td "]
        for index, line in enumerate(lines):
            if index:
                parts.append(b"0 -16 Td ")
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            parts.append(f"({escaped}) Tj ".encode())
        parts.append(b"ET")
        stream = b"".join(parts)
    else:
        stream = b""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"
        ),
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, body in enumerate(objects, 1):
        offsets.append(len(output))
        output += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(output)
    output += f"xref\n0 {len(objects) + 1}\n".encode()
    output += b"0000000000 65535 f \n"
    for offset in offsets[1:]:
        output += f"{offset:010d} 00000 n \n".encode()
    output += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(output)


def test_benchmark_full_rules_and_ablation_progression():
    report = evaluate_benchmark()
    metrics = report["metrics"]
    assert metrics["cases"] == 11
    assert metrics["all"] == {"hit": 11, "total": 11}
    assert metrics["grade"] == {"hit": 11, "total": 11}
    assert metrics["status"] == {"hit": 11, "total": 11}
    assert metrics["rules"] == {"hit": 11, "total": 11}
    # 逐级加入上下文、场景、字段关联、项目规则和文档后，命中数单调增加
    hits = [report["ablations"][name]["all"]["hit"] for name in report["ablations"]]
    assert hits == sorted(hits) and hits[-1] == 11 and hits[0] < hits[-1]
    cases = {item["id"]: item for item in report["results"]}
    assert cases["context"]["grade"] == 4 and "R2" in cases["context"]["rules"]
    assert cases["public"]["status"] == "待复核" and "R3" in cases["public"]["rules"]
    assert cases["conflict"]["status"] == "待复核" and "R6" in cases["conflict"]["rules"]
    assert cases["document"]["checks"]["gaps"] is True


def test_public_structure_counts_and_manual_status(tmp_path):
    manifest = {
        "sections": [{"heading": "1 综述", "page": 2, "text": "合成正文"}],
        "tables": [{"caption": "表 1", "page": 2, "headers": ["指标"], "rows": [["供水量"]]}],
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (tmp_path / "scan.pdf").write_bytes(build_pdf())
    (tmp_path / "notes.txt").write_text("忽略不支持的文件", encoding="utf-8")
    result = public_structure(tmp_path)
    assert result["available"] is True
    assert [item["filename"] for item in result["files"]] == ["manifest.json", "scan.pdf"]
    summary = result["summary"]
    assert summary["files"] == 2 and summary["parsed"] == 1 and summary["needsManual"] == 1
    assert summary["sections"] == 1 and summary["tables"] == 1 and summary["locatable"] == 2
    assert summary["locatableRate"] == 1.0 and summary["evidence"] >= 2
    # 只保留聚合结构，不输出原文片段
    assert "合成正文" not in json.dumps(result, ensure_ascii=False)


def test_public_structure_missing_folder():
    result = public_structure(__import__("pathlib").Path("/tmp/not-exists-report-folder"))
    assert result["available"] is False and result["files"] == [] and result["summary"] == {}


def subset_item(
    item_id: str,
    source: str,
    *,
    grade: int = 4,
    review_decision: str = "确认",
    review_grade: int = 4,
    review_path: str = "水利基础数据 / 监测站（点） / 水文测站",
) -> dict:
    path = "水利基础数据 / 监测站（点） / 水文测站"
    return {
        "id": item_id,
        "source": source,
        "inputs": {
            "metadata": {
                "title": "合成核对报告",
                "description": "不应进入评估输出的报告说明",
                "releaseForm": "原始明细",
                "context": [
                    {"kind": "关联部门", "value": "多个业务部门", "source": "报告说明第 2 节"}
                ],
            },
            "rows": [
                {
                    "id": 2,
                    "table": "DEMO_STATION",
                    "code": "STNM",
                    "status": "已匹配",
                    "path": path,
                    "grade": 3,
                }
            ],
            "rules": [],
            "documents": [],
        },
        "ruleConclusion": {
            "path": path,
            "grade": grade,
            "status": "已匹配",
            "rules": ["R2"],
        },
        "review": {
            "decision": review_decision,
            "path": review_path,
            "grade": review_grade,
            "reason": "人工核对结论",
            "reviewer": "核对人",
            "time": "2026-12-29T00:00:00+00:00",
            "fingerprint": "abc",
        },
        "model": {
            "available": True,
            "candidates": 2,
            "validCandidates": 2,
            "attributableCandidates": 2,
            "adoptedCandidates": 1,
        },
    }


def test_manual_subset_recomputes_and_separates_manual_from_rules():
    subset = {
        "format": "report-subset-v1",
        "name": "合成人工核对子集",
        "items": [
            # 人工结论与规则结论不同，命中按人工结论统计
            subset_item("s1", "合成", review_decision="调整", review_grade=5),
            subset_item("s2", "合成"),
            # 公开报告只统计复核分布，不计准确率
            subset_item("p1", "公开", review_grade=3),
        ],
    }
    result = evaluate_manual(subset)
    summary = result["summary"]
    assert summary["items"] == 3
    synthetic = summary["synthetic"]
    assert synthetic["cases"] == 2
    assert synthetic["reproducible"] == {"hit": 2, "total": 2}
    assert synthetic["grade"] == {"hit": 1, "total": 2}
    assert synthetic["path"] == {"hit": 2, "total": 2}
    assert synthetic["joint"] == {"hit": 1, "total": 2}
    assert synthetic["all"] == {"hit": 1, "total": 2}
    assert synthetic["confirmed"] == 1 and synthetic["adjusted"] == 1
    assert synthetic["differences"] == {"级别分歧": 1, "一致": 1}
    public = summary["public"]
    assert public["cases"] == 1 and public["confirmed"] == 1 and public["adjusted"] == 0
    assert public["differences"] == {"级别分歧": 1}
    assert "grade" not in public and "joint" not in public
    model = summary["model"]
    assert model["reports"] == 3 and model["candidates"] == 6
    assert model["validRate"] == 1.0 and model["adoptionRate"] == 0.5
    items = {item["id"]: item for item in result["items"]}
    assert items["s1"]["difference"] == "级别分歧"
    assert items["s1"]["checks"] == {"grade": False, "path": True, "joint": False}
    # 评估结果不含报告说明、字段或正文
    text = json.dumps(result, ensure_ascii=False)
    assert "不应进入评估输出的报告说明" not in text
    assert "报告说明第 2 节" not in text


def test_manual_subset_rejects_rule_output_as_manual_truth():
    missing = subset_item("s1", "合成")
    missing["review"]["decision"] = "转复核"
    with pytest.raises(ValueError, match="缺少有效人工复核结论"):
        evaluate_manual({"format": "report-subset-v1", "items": [missing]})
    broken = subset_item("s1", "合成")
    del broken["review"]
    with pytest.raises(ValueError, match="缺少有效人工复核结论"):
        evaluate_manual({"format": "report-subset-v1", "items": [broken]})
    with pytest.raises(ValueError, match="格式不支持"):
        evaluate_manual({"format": "report-subset-v0", "items": []})


def test_sync_report_subset_exports_reviews_without_body():
    from pathlib import Path
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as folder:
        db = Path(folder) / "tasks.db"
        app = create_app(db, model=False)
        with TestClient(app) as client:

            def make(name, demo=True):
                response = client.post(
                    "/api/reports",
                    json={
                        "name": name,
                        "metadata": {
                            "title": name,
                            "reportType": "年度水资源公报",
                            "sharingScope": "内部使用",
                            "releaseForm": "原始明细",
                            "context": [],
                        },
                        "fields": [
                            {
                                "id": 2,
                                "table": "DEMO_STATION",
                                "tableNote": "",
                                "code": "STNM",
                                "note": "多个业务部门",
                            }
                        ],
                        "demo": demo,
                    },
                )
                assert response.status_code == 201, response.text
                return response.json()

            def review(report, decision, **extra):
                body = {
                    "version": report["version"],
                    "decision": decision,
                    "reason": "人工核对依据",
                    "reviewer": "核对人",
                    **extra,
                }
                response = client.post(f"/api/reports/{report['id']}/reviews", json=body)
                assert response.status_code == 200, response.text
                return response.json()

            confirmed = make("已复核报告")
            review(confirmed, "确认")
            make("未复核报告")
            invalidated = make("复核失效报告")
            review(invalidated, "确认")
            client.put(
                f"/api/reports/{invalidated['id']}/metadata",
                json={
                    "version": 1,
                    "metadata": {
                        **invalidated["metadata"],
                        "region": "更新区域",
                    },
                },
            )
            pending = make("转复核报告")
            review(pending, "转复核")

            subset, skipped = build_subset(client.app.state.store)
            assert skipped == {"unreviewed": 1, "invalidated": 1, "needsReview": 1}
            assert len(subset["items"]) == 1
            item = subset["items"][0]
            assert item["source"] == "合成"
            assert item["review"]["decision"] == "确认"
            assert item["ruleConclusion"]["grade"] == 3
            assert item["inputs"]["rows"] == [
                {
                    "id": 2,
                    "table": "DEMO_STATION",
                    "code": "STNM",
                    "status": "已匹配",
                    "path": "水利基础数据 / 监测站（点） / 水文测站",
                    "grade": 3,
                }
            ]
            assert "note" not in item["inputs"]["rows"][0]
            assert "sections" not in json.dumps(item["inputs"], ensure_ascii=False)
            # 人工标注的分歧原因跨同步保留
            item["differenceReason"] = "业务用途口径"
            again, _ = build_subset(client.app.state.store, previous=subset)
            assert again["items"][0]["differenceReason"] == "业务用途口径"
            # 同步结果可直接复算
            result = evaluate_manual(again)
            assert result["summary"]["synthetic"]["joint"] == {"hit": 1, "total": 1}

            # 模型候选引用校验与人工采纳统计
            report = make("模型采纳报告")
            uploaded = client.post(
                f"/api/reports/{report['id']}/documents",
                files={
                    "file": (
                        "manifest.json",
                        json.dumps(
                            {"sections": [{"heading": "1 综述", "page": 1, "text": "合成正文"}]},
                            ensure_ascii=False,
                        ).encode(),
                        "application/json",
                    )
                },
            )
            assert uploaded.status_code == 201, uploaded.text
            stored = client.app.state.store.get_report(report["id"])
            task = client.app.state.store.get(stored.taskId)
            fingerprint = report_fingerprint(stored.metadata, task.rows, stored.documents)
            suggestion = ReportSuggestion(
                basisVersion=stored.version,
                fingerprint=fingerprint,
                candidates=[
                    ReportCandidate(
                        kind="关联部门",
                        value="多个业务部门",
                        reason="字段描述写明",
                        evidence_ids=["F1"],
                    )
                ],
                model="fake-model",
                disclosure="宽松",
                time=datetime.now(UTC),
            )
            client.app.state.store.save_report_suggestion(report["id"], suggestion)
            adopted = client.post(
                f"/api/reports/{report['id']}/model/adopt",
                json={"version": 1, "candidateIndex": 0, "reason": "核对后采纳"},
            )
            assert adopted.status_code == 200, adopted.text
            review(adopted.json(), "确认")
            subset, _ = build_subset(client.app.state.store)
            item = next(row for row in subset["items"] if row["id"] == f"report-{report['id']}")
            assert item["model"]["available"] is True
            assert item["model"]["candidates"] == 1
            assert item["model"]["validCandidates"] == 1
            assert item["model"]["attributableCandidates"] == 1
            assert item["model"]["adoptedCandidates"] == 1


def test_template_benchmark_matches_types_and_reduces_hints():
    report = evaluate_templates()
    assert report["templates"] == 4
    assert report["metrics"]["matched"] == {"hit": 4, "total": 4}
    assert report["metrics"]["all"] == {"hit": 4, "total": 4}
    for item in report["results"]:
        assert item["matched"] is True
        assert item["hintsWithDocuments"] < item["hintsWithoutDocuments"]
        assert item["conclusionStatus"] == "待复核"
