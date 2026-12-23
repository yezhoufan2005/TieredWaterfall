"""在开发集上统计两阶段判定的去向，只读取四列输入元数据，不读取人工标签"""

import argparse
import json
from collections import Counter
from pathlib import Path

from xlrd import XLRDError

from backend.app.catalog import classify
from backend.app.domain import Catalog, Metadata, RecordRow
from scripts.audit_materials import MANUAL_FILE, METADATA, manual_rows


def bucket(row: RecordRow, catalog: Catalog) -> str:
    key = f"{row.table.upper()}.{row.code.upper()}"
    if not row.term:
        if not any(name.startswith(row.table.upper() + ".") for name in catalog.fields):
            return "术语 · 表不在标准目录"
        if key not in catalog.fields:
            return "术语 · 表在目录但字段不在"
        if catalog.fields[key].caution:
            return "术语 · 标准类型或单位待核"
        return "术语 · 描述或业务环节未能确认"
    if row.status == "已匹配":
        return "规则 · 完整术语唯一命中"
    if row.relatedTerm:
        return "规则 · 仅字段名同名候选"
    if row.candidates and all(c.reference for c in row.candidates):
        return "规则 · 仅标准最低参考"
    if row.candidates:
        return "规则 · 完整术语多候选"
    return "规则 · 无适用规则"


def diagnose(rows: dict[int, dict[str, str]], ids: list[int], catalog: Catalog) -> dict:
    counts: Counter[str] = Counter()
    for number in ids:
        source = rows[number]
        field = Metadata(
            id=number,
            table=source["表名"],
            tableNote=source["表描述"],
            code=source["字段名"],
            note=source["字段描述"],
        )
        counts[bucket(classify(field, catalog), catalog)] += 1
    return {"catalog": catalog.version, "rows": len(ids), "buckets": dict(sorted(counts.items()))}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--materials", type=Path, default=Path("materials"))
    parser.add_argument("--split", type=Path, default=Path(".local/evaluation/rainfall-v1.json"))
    parser.add_argument("--catalog", type=Path, default=Path(".local/catalog.json"))
    args = parser.parse_args()
    try:
        split = json.loads(args.split.read_text(encoding="utf-8"))
        catalog = Catalog.model_validate_json(args.catalog.read_text(encoding="utf-8"))
        rows = manual_rows(args.materials / MANUAL_FILE, METADATA)
        result = diagnose(rows, split["partitions"]["development"], catalog)
    except (OSError, KeyError, ValueError, XLRDError) as error:
        parser.exit(1, f"开发集诊断失败：{error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
