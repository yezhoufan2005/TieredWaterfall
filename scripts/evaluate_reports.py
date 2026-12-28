"""报告级评估：合成报告基准、规则消融与公开报告结构/证据覆盖

只使用合成字段和报告结构，不调用模型。公开报告评估只输出聚合计数和状态，
不保存原文或原文片段；原始材料留在本机 materials/reports/，结果写入本机 .local/
"""

import argparse
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from backend.app.documents import SUFFIX_KIND, parse_document
from backend.app.domain import Candidate, RecordRow
from backend.app.reporting import (
    ReportDocument,
    ReportMetadata,
    ReportRule,
    SceneProfile,
    conclude,
)

VARIANTS = ("baseline", "context", "scene", "association", "rules", "full")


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
        "rules": set(expected.get("rules", [])) <= rule_ids,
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--materials", type=Path, default=Path("materials/reports"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--skip-public", action="store_true")
    args = parser.parse_args()
    report = {
        "time": datetime.now(UTC).isoformat(timespec="seconds"),
        "benchmark": evaluate_benchmark(),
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
                "public": report["public"].get("summary", {}),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
