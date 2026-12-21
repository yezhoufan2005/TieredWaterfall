"""在本地冻结按来源表分组的内部留出清单，不读取人工标签列。"""

import argparse
import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

from xlrd import XLRDError

from scripts.audit_materials import MANUAL_FILE, manual_rows

SPLIT_VERSION = "rainfall-internal-v1"
COLUMNS = ("表名", "字段名", "字段描述")
# 前期已逐行看过的例子和拟用于原型的样例，不进入留出评估。
DEVELOPMENT_TABLES = frozenset(
    {
        "ST_FORECAST_F",
        "ST_PDMMYAV_S",
        "ST_PMEVS_R",
        "ST_RIVER_R",
        "ST_SEDFR_F",
        "ST_SED_R",
        "ST_TEMP_E",
        "ST_WGRW_R",
    }
)


def identifier(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip().upper()


def table_family(table: str) -> str:
    # 仅合并标准命名中前缀、主体相同而类别后缀不同的表；不猜测业务异名。
    return re.sub(r"^(ST_[A-Z0-9_]+)_[BRFSED]$", r"\1", table)


def make_split(rows: dict[int, dict[str, str]], development_tables: frozenset[str]) -> dict:
    groups: dict[str, list[int]] = defaultdict(list)
    table_by_row: dict[int, str] = {}
    for number, row in sorted(rows.items()):
        table = identifier(row["表名"])
        if not table or not identifier(row["字段名"]):
            raise ValueError(f"源行 {number} 缺少表名或字段名")
        groups[table_family(table)].append(number)
        table_by_row[number] = table

    forced = {table_family(table) for table in development_tables}
    if missing := development_tables - set(table_by_row.values()):
        raise ValueError(f"找不到登记的开发表：{', '.join(sorted(missing))}")
    candidates = sorted(
        groups.keys() - forced,
        key=lambda group: (hashlib.sha256(f"{SPLIT_VERSION}:{group}".encode()).digest(), group),
    )
    holdout_size = min(len(candidates), max(1, len(groups) // 4), len(groups) - 1)
    if holdout_size < 1:
        raise ValueError("来源表分组不足，无法生成非空的开发集和留出集")
    holdout = set(candidates[:holdout_size])
    partitions = {
        "development": sorted(r for group in groups.keys() - holdout for r in groups[group]),
        "holdout": sorted(r for group in holdout for r in groups[group]),
    }
    summaries = {}
    fields = {}
    described_fields = {}
    for name, ids in partitions.items():
        fields[name] = {identifier(rows[r]["字段名"]) for r in ids}
        descriptions = {
            (identifier(rows[r]["字段名"]), "".join(identifier(rows[r]["字段描述"]).split()))
            for r in ids
        }
        described_fields[name] = {item for item in descriptions if item[1] not in {"", "无"}}
        tables = {table_by_row[r] for r in ids}
        summaries[name] = {
            "rows": len(ids),
            "tables": len(tables),
            "table_families": len({table_family(table) for table in tables}),
        }
    return {
        "partitions": partitions,
        "summary": summaries,
        "overlap": {
            "field_identifiers": len(fields["development"] & fields["holdout"]),
            "field_and_nonempty_description": len(
                described_fields["development"] & described_fields["holdout"]
            ),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--materials", type=Path, default=Path("materials"))
    parser.add_argument("--output", type=Path, default=Path(".local/evaluation/rainfall-v1.json"))
    args = parser.parse_args()
    source = args.materials / MANUAL_FILE
    if args.output.suffix != ".json" or args.output.resolve().is_relative_to(
        args.materials.resolve()
    ):
        parser.exit(1, "请将 JSON 清单保存到材料目录之外。\n")
    try:
        with source.open("rb") as stream:
            source_hash = hashlib.file_digest(stream, "sha256").hexdigest()
        split = make_split(manual_rows(source, COLUMNS), DEVELOPMENT_TABLES)
        manifest = {"version": SPLIT_VERSION, "source_sha256": source_hash, **split}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    except FileExistsError:
        parser.exit(1, "清单已存在，未覆盖。复算时请另选输出路径。\n")
    except (OSError, KeyError, ValueError, XLRDError) as error:
        parser.exit(1, f"冻结评估清单失败：{error}\n")
    print(json.dumps({"summary": split["summary"], "overlap": split["overlap"]}, indent=2))


if __name__ == "__main__":
    main()
