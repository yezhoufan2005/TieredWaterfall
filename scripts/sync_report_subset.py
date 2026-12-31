"""同步报告级人工核对子集：从本机数据库导出已复核报告，供离线评估复算

子集只保存复核结论、规则结论快照、最小输入和模型候选计数，不保存文档章节、表格正文；
公开报告条目只留在本机 .local/，不进入 Git、CI 或 Release
"""

import argparse
import json
import os
from datetime import UTC, datetime
from pathlib import Path

from backend.app.assist import Skip
from backend.app.report_assist import (
    ReportExtraction,
    ReportSuggestion,
    check_extraction,
    report_evidence,
)
from backend.app.reporting import Report, conclude, report_fingerprint
from backend.app.store import Store, Task
from scripts.evaluate_reports import SUBSET_FORMAT

# 采纳区域/时间候选会合并进元数据字段，没有来源标记，无法从快照追溯
UNATTRIBUTABLE_KINDS = {"区域", "时间"}
SCENE_KEYS = {
    "精度": "precision",
    "规模": "scale",
    "覆盖度": "coverage",
    "深度": "depth",
    "重要性": "importance",
}
CONTEXT_KINDS = {"关联部门", "精度", "规模", "深度", "覆盖度", "重要性", "事件场景", "脱敏", "其他"}


def _candidate_valid(candidate, evidence: dict[str, str]) -> bool:
    return not check_extraction(ReportExtraction(candidates=[candidate]), evidence)


def _is_adopted(metadata, candidate) -> bool:
    kind, value = candidate.kind, candidate.value
    scene_key = SCENE_KEYS.get(kind)
    if scene_key:
        factor = getattr(metadata.sceneProfile, scene_key)
        return "模型建议" in factor.source and factor.value == value
    context_kind = kind if kind in CONTEXT_KINDS else "其他"
    context_value = value if context_kind == kind else f"{kind}：{value}"
    return any(
        item.kind == context_kind and item.value == context_value and "模型建议" in item.source
        for item in metadata.context
    )


def model_stats(report: Report, task: Task, store: Store) -> dict:
    """统计报告模型候选的引用有效率和人工采纳数，不记录候选原文"""
    stats = {
        "available": False,
        "error": "",
        "model": "",
        "disclosure": "",
        "promptVersion": "",
        "candidates": 0,
        "validCandidates": 0,
        "attributableCandidates": 0,
        "adoptedCandidates": 0,
    }
    suggestion: ReportSuggestion | None = store.report_suggestion(report.id)
    if suggestion is None:
        return stats
    stats.update(
        available=True,
        error=suggestion.error,
        model=suggestion.model,
        disclosure=suggestion.disclosure,
        promptVersion=suggestion.promptVersion,
        candidates=len(suggestion.candidates),
    )
    if suggestion.error or not suggestion.candidates:
        return stats
    try:
        evidence = report_evidence(report, task.rows, store.model_settings())
    except Skip:  # 无外发证据时无法复核引用，按 0 有效计
        return stats
    valid = [item for item in suggestion.candidates if _candidate_valid(item, evidence)]
    attributable = [item for item in valid if item.kind not in UNATTRIBUTABLE_KINDS]
    stats.update(
        validCandidates=len(valid),
        attributableCandidates=len(attributable),
        adoptedCandidates=sum(_is_adopted(report.metadata, item) for item in attributable),
    )
    return stats


def _rule_conclusion(report: Report, task: Task) -> dict:
    auto = conclude(report.metadata, task.rows, task.id, report.rules, report.documents)
    return {
        "path": auto.path,
        "grade": auto.grade,
        "status": auto.status,
        "rules": sorted({item.ruleId for item in auto.adjustments}),
    }


def _inputs(report: Report, task: Task) -> dict:
    """仅保留复算报告结论所需的输入，不保存字段描述、术语或文档正文"""
    return {
        "metadata": report.metadata.model_dump(mode="json"),
        "rows": [
            {
                "id": row.id,
                "table": row.table,
                "code": row.code,
                "status": row.status,
                "path": row.result.path if row.result else "",
                "grade": row.result.grade if row.result else None,
            }
            for row in task.rows
        ],
        "rules": [rule.model_dump(mode="json") for rule in report.rules],
        "documents": [
            {
                "filename": document.filename,
                "kind": document.kind,
                "status": document.status,
                "method": document.method,
                "pages": document.pages,
                "issues": document.issues,
            }
            for document in report.documents
        ],
    }


def build_subset(
    store: Store, name: str = "报告级人工核对子集", previous: dict | None = None
) -> tuple[dict, dict]:
    """导出最近一次仍有效的人工复核结论。未复核、复核失效或转复核的报告跳过"""
    old = {
        item["id"]: item
        for item in (previous or {}).get("items", [])
        if isinstance(item, dict) and item.get("id")
    }
    items = []
    skipped = {"unreviewed": 0, "invalidated": 0, "needsReview": 0}
    for summary in store.list_reports(100000):
        report = store.get_report(summary.id)
        if report is None:
            continue
        task = store.get_task(report.taskId)
        if task is None:
            continue
        if not report.history:
            skipped["unreviewed"] += 1
            continue
        fingerprint = report_fingerprint(report.metadata, task.rows, report.documents)
        last = report.history[-1]
        if last.fieldFingerprint != fingerprint:
            skipped["invalidated"] += 1
            continue
        if last.decision == "转复核":
            skipped["needsReview"] += 1
            continue
        item_id = f"report-{report.id}"
        prior = old.get(item_id, {})
        items.append(
            {
                "id": item_id,
                "source": prior.get("source") or ("合成" if report.demo else "公开"),
                "inputs": _inputs(report, task),
                "ruleConclusion": _rule_conclusion(report, task),
                # 人工结论只取复核历史，不用规则结论补位
                "review": {
                    "decision": last.decision,
                    "path": last.path,
                    "grade": last.grade,
                    "reason": last.reason,
                    "reviewer": last.reviewer,
                    "time": last.time.isoformat(),
                    "fingerprint": last.fieldFingerprint,
                },
                "model": model_stats(report, task, store),
                # 人工标注的分歧原因跨同步保留
                "differenceReason": prior.get("differenceReason", ""),
            }
        )
    return {
        "format": SUBSET_FORMAT,
        "name": name,
        "updatedAt": datetime.now(UTC).isoformat(timespec="seconds"),
        "items": items,
    }, skipped


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database",
        type=Path,
        default=Path(os.environ.get("TW_DATABASE", ".local/tasks.sqlite3")),
    )
    parser.add_argument(
        "--output", type=Path, default=Path(".local/evaluation/reports/manual-subset.json")
    )
    parser.add_argument("--name", default="报告级人工核对子集")
    args = parser.parse_args()
    if not args.database.is_file():
        parser.exit(1, f"数据库不存在：{args.database}\n")
    previous = None
    if args.output.is_file():
        previous = json.loads(args.output.read_text(encoding="utf-8"))
        if previous.get("format") != SUBSET_FORMAT:
            parser.exit(1, f"已有子集格式不支持：{previous.get('format')}\n")
    store = Store(args.database)
    subset, skipped = build_subset(store, args.name, previous)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(subset, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "items": len(subset["items"]),
                "synthetic": sum(item["source"] == "合成" for item in subset["items"]),
                "public": sum(item["source"] == "公开" for item in subset["items"]),
                "skipped": skipped,
                "output": str(args.output),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
