"""报告级评估：合成报告基准、规则消融、人工核对子集与公开报告结构/证据覆盖

只使用合成字段、人工复核子集和报告结构，不调用模型。公开报告评估只输出聚合计数和状态，
不保存原文或原文片段；人工核对子集与合成基准、公开结构分开统计，规则结论不冒充人工真值；
原始材料留在本机 materials/reports/，结果写入本机 .local/
"""

import argparse
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from backend.app.documents import SUFFIX_KIND, parse_document
from backend.app.domain import Candidate, RecordRow
from backend.app.report_templates import REPORT_TEMPLATES, find_template, template_hints
from backend.app.reporting import (
    ReportDocument,
    ReportMetadata,
    ReportRule,
    SceneProfile,
    conclude,
)

VARIANTS = ("baseline", "context", "scene", "association", "rules", "full")
SUBSET_FORMAT = "report-subset-v1"


def meta(**overrides) -> ReportMetadata:
    base = {
        "title": "合成水资源公报",
        "reportType": "年度水资源公报",
        "issuer": "合成水利局",
        "region": "示例流域",
        "period": "2024年",
        "sharingScope": "内部使用",
        "releaseForm": "原始明细",
        "context": [],
    }
    base.update(overrides)
    return ReportMetadata.model_validate(base)


def row(
    row_id: int,
    table: str,
    code: str,
    grade: int | None,
    path: str = "水利基础数据 / 监测站（点） / 水文测站",
    status: str = "已匹配",
) -> RecordRow:
    result = (
        Candidate(path=path, grade=grade, source="合成基准")
        if grade is not None and status in {"已匹配", "已复核"}
        else None
    )
    return RecordRow(
        id=row_id,
        table=table,
        tableNote="",
        code=code,
        note="",
        original=code,
        term=f"{table}-{code}",
        termSource="合成基准",
        candidates=[result] if result else [],
        result=result,
        status=status,
        history=[],
    )


def rule(
    rule_id: int, name: str, effect: str, factor: str = "关联部门", match: str = "多个业务部门"
):
    return ReportRule(
        id=rule_id,
        name=name,
        factor=factor,
        match=match,
        effect=effect,
        reason=f"合成报告规则：{name}",
        standard="SL/T 864—2026 第 7 章",
        approver="合成审批人",
        approvedAt=datetime(2026, 1, 1, tzinfo=UTC),
        origin="合成报告基准",
        demo=True,
    )


def cases() -> list[dict]:
    """合成报告基准。期望结论按 SL/T 864 报告级规则手工登记，与实现分离"""
    scanned = ReportDocument(
        id=1,
        filename="scan.pdf",
        kind="pdf",
        status="需人工补录",
        method="pdfplumber 文本层与表格",
        issues=["PDF 未检测到文本层，需 OCR 或人工补录"],
    )
    return [
        {
            "id": "baseline",
            "name": "单一字段就高基线",
            "metadata": meta(),
            "rows": [row(2, "DEMO_STATION", "STNM", 3)],
            "rules": [],
            "documents": [],
            "expected": {"grade": 3, "status": "已匹配", "rules": []},
        },
        {
            "id": "context",
            "name": "关联部门上下文触发组合放大",
            "metadata": meta(
                context=[{"kind": "关联部门", "value": "多个业务部门", "source": "报告说明第 2 节"}]
            ),
            "rows": [row(2, "DEMO_STATION", "STNM", 3)],
            "rules": [],
            "documents": [],
            "expected": {"grade": 4, "status": "已匹配", "rules": ["R2"]},
        },
        {
            "id": "scene",
            "name": "高精度场景画像触发组合放大",
            "metadata": meta(
                sceneProfile={"precision": {"value": "高精度坐标", "source": "报告说明第 3 节"}}
            ),
            "rows": [row(2, "DEMO_STATION", "STNM", 3)],
            "rules": [],
            "documents": [],
            "expected": {"grade": 4, "status": "已匹配", "rules": ["R2"]},
        },
        {
            "id": "association",
            "name": "跨表字段关联触发组合放大",
            "metadata": meta(
                associations=[
                    {
                        "kind": "跨表关联",
                        "rowIds": [2, 3],
                        "description": "测站与降水按站码关联",
                        "source": "表 1-2 说明",
                    }
                ]
            ),
            "rows": [
                row(2, "DEMO_STATION", "STNM", 3),
                row(3, "DEMO_RAIN", "DRP", 3),
            ],
            "rules": [],
            "documents": [],
            "expected": {"grade": 4, "status": "已匹配", "rules": ["R2"]},
        },
        {
            "id": "public",
            "name": "公开服务与较高基线冲突",
            "metadata": meta(sharingScope="公开服务"),
            "rows": [row(2, "DEMO_STATION", "STNM", 3)],
            "rules": [],
            "documents": [],
            "expected": {"grade": 3, "status": "待复核", "rules": ["R3"]},
        },
        {
            "id": "desensitized",
            "name": "脱敏结果产生降级候选和衍生数据说明",
            "metadata": meta(releaseForm="脱敏结果"),
            "rows": [row(2, "DEMO_STATION", "STNM", 3)],
            "rules": [],
            "documents": [],
            "expected": {"grade": 3, "status": "待复核", "rules": ["R3", "R4"]},
        },
        {
            "id": "pending",
            "name": "待确认字段使报告待复核",
            "metadata": meta(),
            "rows": [
                row(2, "DEMO_STATION", "STNM", 3),
                row(3, "UNKNOWN", "X", None, status="待复核"),
            ],
            "rules": [],
            "documents": [],
            "expected": {
                "grade": 3,
                "status": "待复核",
                "rules": [],
                "gaps": ["待确认或待复核字段"],
            },
        },
        {
            "id": "rule",
            "name": "报告级项目规则提级",
            "metadata": meta(
                context=[{"kind": "关联部门", "value": "多个业务部门", "source": "报告说明第 2 节"}]
            ),
            "rows": [row(2, "DEMO_STATION", "STNM", 3)],
            "rules": [rule(1, "多部门共享提级", "提级")],
            "documents": [],
            "expected": {"grade": 4, "status": "已匹配", "rules": ["R2", "RP-1"]},
        },
        {
            "id": "conflict",
            "name": "项目规则效果冲突转复核",
            "metadata": meta(
                context=[{"kind": "关联部门", "value": "多个业务部门", "source": "报告说明第 2 节"}]
            ),
            "rows": [row(2, "DEMO_STATION", "STNM", 3)],
            "rules": [
                rule(1, "多部门共享提级", "提级"),
                rule(2, "多部门共享转复核", "转复核"),
            ],
            "documents": [],
            "expected": {"grade": 4, "status": "待复核", "rules": ["R2", "R6", "RP-1", "RP-2"]},
        },
        {
            "id": "document",
            "name": "扫描件需人工补录并进入报告缺口",
            "metadata": meta(),
            "rows": [row(2, "DEMO_STATION", "STNM", 3)],
            "rules": [],
            "documents": [scanned],
            "expected": {"grade": 3, "status": "已匹配", "rules": [], "gaps": ["需核对或补录"]},
        },
        {
            "id": "mixed",
            "name": "多分类路径报告保留主路径和混合提示",
            "metadata": meta(),
            "rows": [
                row(2, "DEMO_STATION", "STNM", 3),
                row(3, "DEMO_RAIN", "DRP", 2, "水利业务数据 / 水文 / 降水"),
            ],
            "rules": [],
            "documents": [],
            "expected": {
                "grade": 3,
                "status": "已匹配",
                "rules": [],
                "mixed": True,
                "gaps": ["多个分类路径"],
            },
        },
    ]


def variant_case(case: dict, variant: str) -> tuple[ReportMetadata, list, list[ReportDocument]]:
    """按消融级别保留上下文、场景、关联、项目规则和文档"""
    metadata = case["metadata"].model_copy(deep=True)
    if variant == "baseline":
        metadata.context = []
        metadata.sceneProfile = SceneProfile()
        metadata.associations = []
    elif variant == "context":
        metadata.sceneProfile = SceneProfile()
        metadata.associations = []
    elif variant == "scene":
        metadata.associations = []
    elif variant == "association":
        pass
    rules = case["rules"] if variant in {"rules", "full"} else []
    documents = case["documents"] if variant == "full" else []
    return metadata, rules, documents


def compare(conclusion, expected: dict) -> dict:
    rule_ids = {item.ruleId for item in conclusion.adjustments}
    gaps = " ".join(conclusion.gaps)
    checks = {
        "grade": conclusion.grade == expected["grade"],
        "status": conclusion.status == expected["status"],
        "rules": set(expected.get("rules", [])) == rule_ids,
        "gaps": all(text in gaps for text in expected.get("gaps", [])),
    }
    if "mixed" in expected:
        checks["mixed"] = conclusion.mixed == expected["mixed"]
    return checks


def summarize(results: list[dict]) -> dict:
    counts: Counter[str] = Counter()
    for item in results:
        for key, value in item["checks"].items():
            counts[f"{key}_total"] += 1
            counts[f"{key}_hit"] += int(value)
        counts["cases"] += 1
        counts["all_hit"] += int(all(item["checks"].values()))
    metrics = {
        "cases": counts["cases"],
        "all": {"hit": counts["all_hit"], "total": counts["cases"]},
    }
    for key in ("grade", "status", "rules", "gaps", "mixed"):
        total = counts[f"{key}_total"]
        if total:
            metrics[key] = {"hit": counts[f"{key}_hit"], "total": total}
    return metrics


def evaluate_benchmark(items: list[dict] | None = None) -> dict:
    """运行合成报告基准，并比较各消融级别相对完整规则的指标"""
    benchmark = items if items is not None else cases()
    ablations = {}
    for variant in VARIANTS:
        results = []
        for case in benchmark:
            metadata, rules, documents = variant_case(case, variant)
            conclusion = conclude(
                metadata, case["rows"], task_id=1, rules=rules, documents=documents
            )
            results.append(
                {
                    "id": case["id"],
                    "name": case["name"],
                    "checks": compare(conclusion, case["expected"]),
                    "grade": conclusion.grade,
                    "status": conclusion.status,
                    "rules": sorted({item.ruleId for item in conclusion.adjustments}),
                }
            )
        ablations[variant] = {"metrics": summarize(results), "cases": results}
    full = ablations["full"]
    return {
        "cases": len(benchmark),
        "metrics": full["metrics"],
        "results": full["cases"],
        "ablations": {name: data["metrics"] for name, data in ablations.items()},
        "ablationCases": {name: data["cases"] for name, data in ablations.items()},
    }


def public_structure(folder: Path) -> dict:
    """解析本机公开报告样本，只输出结构、状态和可定位证据计数"""
    files = []
    if not folder.is_dir():
        return {"available": False, "folder": str(folder), "files": [], "summary": {}}
    for path in sorted(folder.iterdir()):
        if not path.is_file() or path.suffix.lower() not in SUFFIX_KIND:
            continue
        try:
            document = parse_document(path.name, path.read_bytes())
        except (OSError, ValueError) as exc:
            files.append(
                {
                    "filename": path.name,
                    "kind": SUFFIX_KIND.get(path.suffix.lower(), ""),
                    "status": "解析失败",
                    "pages": 0,
                    "sections": 0,
                    "tables": 0,
                    "locatableSections": 0,
                    "locatableTables": 0,
                    "evidence": 0,
                    "issues": [str(exc)],
                }
            )
            continue
        sections = document.sections
        tables = document.tables
        files.append(
            {
                "filename": path.name,
                "kind": document.kind,
                "status": document.status,
                "pages": document.pages,
                "sections": len(sections),
                "tables": len(tables),
                "locatableSections": sum(1 for item in sections if item.page or item.source),
                "locatableTables": sum(1 for item in tables if item.page or item.source),
                "evidence": len(document_evidence(document)),
                "issues": document.issues,
            }
        )
    total_sections = sum(item["sections"] for item in files)
    total_tables = sum(item["tables"] for item in files)
    locatable = sum(item["locatableSections"] + item["locatableTables"] for item in files)
    structure_total = total_sections + total_tables
    return {
        "available": True,
        "folder": str(folder),
        "files": files,
        "summary": {
            "files": len(files),
            "parsed": sum(item["status"] in {"已解析", "部分解析"} for item in files),
            "needsManual": sum(item["status"] == "需人工补录" for item in files),
            "failed": sum(item["status"] == "解析失败" for item in files),
            "pages": sum(item["pages"] for item in files),
            "sections": total_sections,
            "tables": total_tables,
            "locatable": locatable,
            "structure": structure_total,
            "locatableRate": locatable / structure_total if structure_total else 0,
            "evidence": sum(item["evidence"] for item in files),
        },
    }


def document_evidence(document: ReportDocument) -> list:
    from backend.app.documents import document_evidence as build

    return build(document)


def _row_from_input(item: dict) -> RecordRow:
    grade = item.get("grade")
    status = item.get("status", "")
    result = (
        Candidate(path=item["path"], grade=grade, source="人工核对子集")
        if grade is not None and status in {"已匹配", "已复核"}
        else None
    )
    return RecordRow(
        id=item["id"],
        table=item["table"],
        tableNote="",
        code=item["code"],
        note="",
        original=item["code"],
        term="",
        termSource="人工核对子集",
        candidates=[result] if result else [],
        result=result,
        status=status,
        history=[],
    )


def _document_from_input(item: dict) -> ReportDocument:
    # 子集不保存正文，只用文档状态判断是否进入报告缺口
    return ReportDocument(
        filename=item["filename"],
        kind=item["kind"],
        status=item["status"],
        method=item.get("method", ""),
        pages=item.get("pages", 0),
        issues=item.get("issues", []),
    )


def _difference(checks: dict[str, bool]) -> str:
    if checks["path"] and checks["grade"]:
        return "一致"
    if checks["path"]:
        return "级别分歧"
    if checks["grade"]:
        return "分类分歧"
    return "分类与级别均分歧"


def _manual_summary(results: list[dict]) -> dict:
    synthetic = [item for item in results if item["source"] == "合成"]
    public = [item for item in results if item["source"] == "公开"]

    def counts(items: list[dict]) -> dict:
        decisions = Counter(item["decision"] for item in items)
        differences = Counter(item["difference"] for item in items)
        return {
            "cases": len(items),
            "reproducible": {
                "hit": sum(item["reproducible"] for item in items),
                "total": len(items),
            },
            "confirmed": decisions["确认"],
            "adjusted": decisions["调整"],
            "rulePending": sum(item["rulePending"] for item in items),
            "differences": dict(differences),
        }

    synthetic_counts = counts(synthetic)
    for key in ("grade", "path", "joint"):
        hit = sum(item["checks"][key] for item in synthetic)
        synthetic_counts[key] = {"hit": hit, "total": len(synthetic)}
    synthetic_counts["all"] = {
        "hit": sum(item["reproducible"] and item["checks"]["joint"] for item in synthetic),
        "total": len(synthetic),
    }
    models = [item["model"] for item in results if item["model"].get("available")]
    candidate = {
        "reports": len(models),
        "candidates": sum(item.get("candidates", 0) for item in models),
        "validCandidates": sum(item.get("validCandidates", 0) for item in models),
        "attributableCandidates": sum(item.get("attributableCandidates", 0) for item in models),
        "adoptedCandidates": sum(item.get("adoptedCandidates", 0) for item in models),
    }
    candidate["validRate"] = (
        candidate["validCandidates"] / candidate["candidates"] if candidate["candidates"] else 0
    )
    candidate["adoptionRate"] = (
        candidate["adoptedCandidates"] / candidate["attributableCandidates"]
        if candidate["attributableCandidates"]
        else 0
    )
    return {
        "items": len(results),
        "synthetic": synthetic_counts,
        # 公开报告只记录复核和分歧分布，不计算报告级准确率
        "public": counts(public),
        "model": candidate,
    }


def evaluate_manual(subset: dict) -> dict:
    """复算人工核对子集：规则结论从输入重算，人工结论只取复核记录，两者分开统计"""
    if subset.get("format") != SUBSET_FORMAT:
        raise ValueError("人工核对子集格式不支持")
    results = []
    for raw in subset.get("items", []):
        if not isinstance(raw, dict) or not raw.get("id"):
            raise ValueError("人工核对子集条目缺少 id")
        source = raw.get("source")
        if source not in {"合成", "公开"}:
            raise ValueError(f"条目 {raw['id']} 来源应为合成或公开")
        review = raw.get("review")
        if not isinstance(review, dict) or review.get("decision") not in {"确认", "调整"}:
            # 缺失或转复核的条目不能把规则结论当作人工真值
            raise ValueError(f"条目 {raw['id']} 缺少有效人工复核结论")
        inputs = raw.get("inputs")
        if not isinstance(inputs, dict):
            raise TypeError(f"条目 {raw['id']} 缺少复算输入")
        snapshot = raw.get("ruleConclusion")
        if not isinstance(snapshot, dict):
            raise TypeError(f"条目 {raw['id']} 缺少规则结论快照")
        if not isinstance(inputs.get("metadata"), dict):
            raise TypeError(f"条目 {raw['id']} 缺少 metadata")
        metadata = ReportMetadata.model_validate(inputs["metadata"])
        rows = [_row_from_input(item) for item in inputs.get("rows", [])]
        rules = [ReportRule.model_validate(item) for item in inputs.get("rules", [])]
        documents = [_document_from_input(item) for item in inputs.get("documents", [])]
        conclusion = conclude(metadata, rows, task_id=0, rules=rules, documents=documents)
        rules_hit = sorted({item.ruleId for item in conclusion.adjustments})
        reproducible = (
            conclusion.path == snapshot.get("path")
            and conclusion.grade == snapshot.get("grade")
            and conclusion.status == snapshot.get("status")
            and rules_hit == sorted(snapshot.get("rules", []))
        )
        checks = {
            "grade": conclusion.grade == review.get("grade"),
            "path": conclusion.path == review.get("path", ""),
        }
        checks["joint"] = checks["grade"] and checks["path"]
        results.append(
            {
                "id": raw["id"],
                "source": source,
                "decision": review["decision"],
                "reproducible": reproducible,
                "rulePending": conclusion.status == "待复核",
                "checks": checks,
                "difference": _difference(checks),
                "differenceReason": raw.get("differenceReason", ""),
                "model": raw.get("model", {}),
            }
        )
    return {
        "available": True,
        "format": subset.get("format"),
        "name": subset.get("name", ""),
        "items": results,
        "summary": _manual_summary(results),
    }


def evaluate_manual_file(path: Path) -> dict:
    if not path.is_file():
        return {"available": False, "subset": str(path)}
    return evaluate_manual(json.loads(path.read_text(encoding="utf-8")))


def evaluate_templates() -> dict:
    """检查报告类型模板匹配与缺失项提示：只作核对清单，不改变报告结论"""
    results = []
    for template in REPORT_TEMPLATES:
        report_type = template.reportTypes[0]
        matched = find_template(None, report_type)
        metadata = meta(reportType=report_type)
        without_docs = template_hints(template, metadata, [])
        document = ReportDocument(
            id=1,
            filename="synthetic.json",
            kind="json",
            status="已解析",
            method="合成基准",
            sections=[
                {
                    "id": f"s{index}",
                    "heading": item.label,
                    "level": 1,
                    "page": index + 1,
                    "text": "",
                }
                for index, item in enumerate(template.expectedSections)
            ],
            tables=[
                {
                    "id": f"t{index}",
                    "caption": item.label,
                    "page": index + 1,
                    "headers": [],
                    "rows": [],
                }
                for index, item in enumerate(template.expectedTables)
            ],
        )
        with_docs = template_hints(template, metadata, [document])
        conclusion = conclude(metadata, [], task_id=1)
        results.append(
            {
                "id": template.id,
                "name": template.name,
                "version": template.version,
                "matched": bool(matched and matched.id == template.id),
                "hintsWithoutDocuments": len(without_docs),
                "hintsWithDocuments": len(with_docs),
                "conclusionStatus": conclusion.status,
                "checks": {
                    "template": bool(matched and matched.id == template.id),
                    "hintsReduceWithDocuments": len(with_docs) < len(without_docs),
                    "noAutoConclude": conclusion.grade is None and conclusion.status == "待复核",
                },
            }
        )
    total = len(results)
    return {
        "templates": total,
        "metrics": {
            "all": {"hit": sum(all(item["checks"].values()) for item in results), "total": total},
            "matched": {"hit": sum(item["matched"] for item in results), "total": total},
        },
        "results": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--materials", type=Path, default=Path("materials/reports"))
    parser.add_argument(
        "--subset", type=Path, default=Path(".local/evaluation/reports/manual-subset.json")
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--skip-public", action="store_true")
    parser.add_argument("--skip-manual", action="store_true")
    args = parser.parse_args()
    manual = {"available": False} if args.skip_manual else evaluate_manual_file(args.subset)
    report = {
        "time": datetime.now(UTC).isoformat(timespec="seconds"),
        "benchmark": evaluate_benchmark(),
        "templates": evaluate_templates(),
        "manual": manual,
        "public": {"available": False} if args.skip_public else public_structure(args.materials),
    }
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    else:
        stamp = report["time"].replace(":", "").replace("-", "")[:15]
        folder = Path(".local/evaluation/reports")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{stamp}-report-eval.json").write_text(text, encoding="utf-8")
    print(
        json.dumps(
            {
                "benchmark": report["benchmark"]["metrics"],
                "ablations": report["benchmark"]["ablations"],
                "templates": report["templates"]["metrics"],
                "manual": report["manual"].get("summary", {}),
                "public": report["public"].get("summary", {}),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
