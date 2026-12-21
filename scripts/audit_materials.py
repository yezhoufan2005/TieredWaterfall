"""只读复核原始工作簿的聚合基线，不输出逐行人工标签。"""

import argparse
import json
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

import xlrd
from openpyxl import load_workbook

RULE_FILE = "水利数据分类分级标准_业务术语.xlsx"
MANUAL_FILE = "雨水情-人工结果.xls"
HISTORICAL_FILE = "雨水情_全量字段分类分级.xlsx"
METADATA = ("表名", "表描述", "字段名", "字段描述")
DASHES = str.maketrans({"—": "-", "–": "-"})
PARENS = str.maketrans({"（": "(", "）": ")"})


def text(value: object) -> str:
    return "" if value is None else str(value).strip()


def term_key(value: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value)).translate(DASHES)


def comparison_key(value: str) -> str:
    # 按论文口径评分，不应用检索时更宽松的术语归一化。
    return re.sub(r"\s+", "", value).translate(PARENS)


def named_rows(
    rows: Iterator[Sequence[object]], header_row: int, required: Sequence[str]
) -> Iterator[tuple[int, dict[str, str]]]:
    header = next((row for number, row in enumerate(rows, 1) if number == header_row), ())
    names = [text(value) for value in header]
    if any(names.count(name) != 1 for name in required):
        raise ValueError(f"第 {header_row} 行缺少或重复必要列：{', '.join(required)}")
    columns = {name: names.index(name) for name in required}
    for number, row in enumerate(rows, header_row + 1):
        if any(text(value) for value in row):
            yield (
                number,
                {
                    name: text(row[index]) if index < len(row) else ""
                    for name, index in columns.items()
                },
            )


@contextmanager
def xlsx_rows(path: Path, sheet: str) -> Iterator[Iterator[Sequence[object]]]:
    workbook = load_workbook(path, data_only=True, read_only=True, keep_links=False)
    try:
        yield iter(workbook[sheet].values)
    finally:
        workbook.close()


def manual_rows(path: Path, columns: Sequence[str]) -> dict[int, dict[str, str]]:
    workbook = xlrd.open_workbook(str(path), on_demand=True)
    try:
        sheet = workbook.sheet_by_name("任务")
        rows = (sheet.row_values(index) for index in range(sheet.nrows))
        return dict(named_rows(rows, 2, columns))
    finally:
        workbook.release_resources()


def audit(directory: Path) -> dict[str, object]:
    labels = ("业务术语", "分类", "分级")
    levels = ("一级分类", "二级分类", "三级分类", "四级分类", "五级分类")
    rule_columns = ("业务术语*", "固定分级*", *levels, "动态分级(XXXX行)", "分级依据")
    rules = defaultdict(set)
    rule_count = dynamic_blank = basis_blank = 0
    with xlsx_rows(directory / RULE_FILE, "业务术语") as rows:
        for number, row in named_rows(rows, 2, rule_columns):
            key = term_key(row["业务术语*"])
            if not key or not row["固定分级*"]:
                raise ValueError(f"规则库第 {number} 行缺少术语或固定分级")
            rules[key].add(tuple(row[name] for name in ("固定分级*", *levels)))
            rule_count += 1
            dynamic_blank += not row["动态分级(XXXX行)"]
            basis_blank += not row["分级依据"]

    manual = manual_rows(directory / MANUAL_FILE, (*METADATA, *labels))

    exact = exact_hits = 0
    source_rows = set()
    statuses: Counter[str] = Counter()
    agreements: Counter[str] = Counter()
    auto_levels = levels[:3]
    columns = (
        "源行号",
        *METADATA,
        "状态",
        "判定来源",
        "匹配到的标准术语",
        *auto_levels,
        "安全级别",
    )
    with xlsx_rows(directory / HISTORICAL_FILE, "分类分级结果") as rows:
        for number, row in named_rows(rows, 4, columns):
            source = int(row["源行号"])
            reference = manual.get(source)
            if (
                source in source_rows
                or reference is None
                or any(row[name] != reference[name] for name in METADATA)
            ):
                raise ValueError(f"历史结果第 {number} 行未能与人工表唯一对齐")
            source_rows.add(source)
            statuses[row["状态"]] += 1
            if row["判定来源"] == "精确匹配":
                exact += 1
                exact_hits += term_key(row["匹配到的标准术语"]) in rules
            if row["状态"] == "完成" and reference["分类"] and reference["分级"]:
                agree_class = comparison_key("-".join(row[name] for name in auto_levels)) == (
                    comparison_key(reference["分类"])
                )
                agree_grade = comparison_key(row["安全级别"]) == comparison_key(reference["分级"])
                agreements.update(
                    completed_labeled=1,
                    classification=int(agree_class),
                    grade=int(agree_grade),
                    joint=int(agree_class and agree_grade),
                )
    if source_rows != manual.keys():
        raise ValueError("历史结果未覆盖人工表的所有源行")
    return {
        "rules": {
            "rows": rule_count,
            "normalized_terms": len(rules),
            "ambiguous_terms": sum(len(values) > 1 for values in rules.values()),
            "multi_grade_terms": sum(len({v[0] for v in values}) > 1 for values in rules.values()),
            "blank_dynamic_grade": dynamic_blank,
            "blank_basis": basis_blank,
        },
        "manual": {
            "rows": len(manual),
            "tables": len({row["表名"] for row in manual.values()}),
            "fully_labeled": sum(all(row[name] for name in labels) for row in manual.values()),
            "no_descriptions": sum(
                all(row[name] in ("", "无") for name in ("表描述", "字段描述"))
                for row in manual.values()
            ),
        },
        "historical": {
            "aligned_rows": len(source_rows),
            "statuses": dict(statuses),
            "exact_rows": exact,
            "exact_term_hits_in_current_library": exact_hits,
            "agreements": dict(agreements),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--materials", type=Path, default=Path("materials"))
    args = parser.parse_args()
    try:
        result = audit(args.materials)
    except (OSError, KeyError, ValueError, xlrd.XLRDError) as error:
        parser.exit(1, f"材料检查失败：{error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
