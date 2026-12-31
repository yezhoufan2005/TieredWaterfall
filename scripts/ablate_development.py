"""开发集逐级对照：从规则库精确术语开始，逐项加入等价映射、标准派生规则、业务倾向和模型建议

只读开发集和已有模型缓存，不调用模型，不读取留出集。每一级给出自动完成行数和完成行的一致率，
口径同路线图第 8 节：分类、级别、联合一致分别计算，缺标签行不进入分母。
模型建议按“全部采用”和“仅审查通过”两种方式计入，未采用的行视为待人工复核。
术语建议只给出业务术语，不直接产生分类分级，不计为完成。

裁定有两种计法。standard_adjudicated 与 evaluate_model 报告相同：已裁定行用裁定标签，
未裁定行保留原标签。adjudicated_only 只计已裁定行，即 ADR 0007 所说的主分母
"""

import argparse
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from backend.app.domain import Catalog, RecordRow, Tendencies, with_tendencies
from backend.app.suggestions import ModelSettings
from scripts.audit_materials import MANUAL_FILE, METADATA, comparison_key, manual_rows
from scripts.evaluate_model import (
    LABELS,
    adjudicate_label,
    adjudicate_labels,
    grade_of,
    infer,
    path_key,
    rate,
    record_rows,
)


def source_of(row: RecordRow) -> str:
    source = row.result.source if row.result else ""
    if source.startswith("业务倾向"):
        return "业务倾向"
    if source.startswith("标准派生"):
        return "标准派生规则"
    if row.termSource.startswith("等价映射"):
        return "等价映射后规则库"
    return "规则库"


def outcomes(rows: list[RecordRow], items: list[dict], passed_only: bool) -> dict[int, tuple]:
    """每行的系统结果：（来源，路径，级别）。规则已匹配的行用规则结果，其余取模型分类分级建议"""
    done = {
        r.id: (source_of(r), r.result.path, r.result.grade) for r in rows if r.status == "已匹配"
    }
    for item in items:
        s = item.get("suggestion")
        if not s or s["error"] or s["stage"] != "分类分级" or item["id"] in done:
            continue
        if passed_only and (s.get("assessment") or {}).get("status") != "通过":
            continue
        done[item["id"]] = ("模型建议", s["proposal"]["path"], s["proposal"]["grade"])
    return done


def adjudicated_ids(rows: list[RecordRow], labels: dict, catalog: Catalog) -> list[int]:
    # 复用单行裁定结论，避免逐行整表重算。缺标签或不可裁定的行不算已裁定
    minimums = {item.path: item.minimumGrade for item in catalog.standardReferences}
    ids = []
    for row in rows:
        verdict = adjudicate_label(row, labels[row.id], catalog, minimums)
        if verdict and verdict[0] != "未裁定":
            ids.append(row.id)
    return ids


def agreement(done: dict[int, tuple], labels: dict[int, dict[str, str]], ids: list[int]) -> dict:
    labeled = {n for n in ids if labels[n]["分类"] and grade_of(labels[n]["分级"]) is not None}
    hits: Counter[str] = Counter()
    by_source: dict[str, Counter] = {}
    done = {n: v for n, v in done.items() if n in set(ids)}
    for n, (source, path, grade) in done.items():
        if n not in labeled:
            continue
        label = labels[n]
        cls = path_key(path) == path_key(label["分类"])
        level = grade == grade_of(label["分级"])
        flags = {"total": 1, "cls": cls, "grade": level, "joint": cls and level}
        hits.update(flags)
        by_source.setdefault(source, Counter()).update(flags)

    def block(c: Counter) -> dict:
        return {
            "classification": rate(c["cls"], c["total"]),
            "grade": rate(c["grade"], c["total"]),
            "joint": rate(c["joint"], c["total"]),
        }

    return {
        "completed": rate(len(done), len(ids)),
        **block(hits),
        "labeled_joint": rate(hits["joint"], len(labeled)),
        "by_source": {k: block(v) for k, v in sorted(by_source.items())},
    }


def ladder(
    source: dict[int, dict[str, str]],
    ids: list[int],
    catalog: Catalog,
    tendencies: Tendencies,
    labels: dict[int, dict[str, str]],
    cache: Path,
) -> dict:
    settings = ModelSettings(disclosure="宽松")
    exact = catalog.model_copy(update={"fieldIndex": {}, "fieldRules": {}})
    mapped = catalog.model_copy(update={"fieldRules": {}})
    tended = with_tendencies(catalog, tendencies)
    full_rows = record_rows(source, ids, catalog)
    reviewed, adjudication = adjudicate_labels(full_rows, labels, catalog)
    strict = adjudicated_ids(full_rows, labels, catalog)
    steps = {}

    def add(name: str, rows: list[RecordRow], items: list[dict] | None, passed_only=False):
        done = outcomes(rows, items or [], passed_only)
        used = [i for i in items or [] if "suggestion" in i]
        steps[name] = {
            "term_confirmed": rate(sum(bool(r.term) for r in rows), len(rows)),
            "term_agreement": rate(
                sum(
                    comparison_key(r.term) == comparison_key(labels[r.id]["业务术语"])
                    for r in rows
                    if r.term and labels[r.id]["业务术语"]
                ),
                sum(bool(r.term and labels[r.id]["业务术语"]) for r in rows),
            ),
            "model_rows": len(used),
            # 这些行生成建议时实际消耗的 token，倾向组复用缓存，不是新增开销
            "tokens": sum(i["suggestion"]["tokens"] for i in used),
            "original": agreement(done, labels, ids),
            "standard_adjudicated": agreement(done, reviewed, ids),
            "adjudicated_only": agreement(done, reviewed, strict),
        }

    add("R0 规则库精确术语", record_rows(source, ids, exact), None)
    add("R1 加字段标识等价映射", record_rows(source, ids, mapped), None)
    add("R2 加标准派生字段规则", full_rows, None)
    add("R3 加业务倾向", tended_rows := record_rows(source, ids, tended), None)
    model = infer(full_rows, full_rows, catalog, settings, None, cache)
    add("R2 + 模型建议（全部采用）", full_rows, model)
    add("R2 + 模型建议（仅审查通过）", full_rows, model, True)
    tended_model = infer(tended_rows, tended_rows, tended, settings, None, cache)
    add("R3 + 模型建议（全部采用）", tended_rows, tended_model)
    add("R3 + 模型建议（仅审查通过）", tended_rows, tended_model, True)
    missing = sum(r.status in ("待确认", "待复核") for r in full_rows) - len(model)
    return {
        "catalog": catalog.version,
        "tendencies": tendencies.version,
        "rows": len(ids),
        "source_adjudication": adjudication,
        "adjudicated_rows": len(strict),
        # 缓存缺失的待处理行，非零时模型各级的完成数偏低
        "model_cache_missing": missing,
        "steps": steps,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--materials", type=Path, default=Path("materials"))
    parser.add_argument("--split", type=Path, default=Path(".local/evaluation/rainfall-v1.json"))
    parser.add_argument("--catalog", type=Path, default=Path(".local/catalog.json"))
    parser.add_argument("--tendencies", type=Path, default=Path(".local/tendencies.json"))
    parser.add_argument(
        "--cache", type=Path, default=Path(".local/evaluation/model-dev-v6-baseline.jsonl")
    )
    args = parser.parse_args()
    split = json.loads(args.split.read_text(encoding="utf-8"))
    catalog = Catalog.model_validate_json(args.catalog.read_text(encoding="utf-8"))
    tendencies = Tendencies.model_validate_json(args.tendencies.read_text(encoding="utf-8"))
    ids = split["partitions"]["development"]
    source = manual_rows(args.materials / MANUAL_FILE, METADATA)
    labels = manual_rows(args.materials / MANUAL_FILE, ("表名", "字段名", *LABELS))
    report = ladder(source, ids, catalog, tendencies, labels, args.cache)
    report.update(split=split["version"], time=datetime.now(UTC).isoformat(timespec="seconds"))
    text = json.dumps(report, ensure_ascii=False, indent=2)
    stamp = report["time"].replace(":", "").replace("-", "")[:15]
    folder = args.cache.parent / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{stamp}-dev-ladder.json").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
