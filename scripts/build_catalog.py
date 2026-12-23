"""从本地授权的标准和业务术语工作簿构建目录，不读取人工或历史答案"""

import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path
from tempfile import NamedTemporaryFile

from backend.app.catalog import REFERENCES
from backend.app.domain import Candidate, Catalog, term_key
from scripts.audit_materials import LEVELS, RULE_COLUMNS, RULE_FILE, named_rows, xlsx_rows
from scripts.sl323 import field_index, parse_standard, read_pages

SLT864_FILE = "SLT864-2026水利数据分类分级规则.pdf"
# 正式出版的扫描件，没有文本层，用于逐项核对可搜索版
PUBLISHED_FILE = "实时雨水情数据库表结构与标识符.pdf"
# SL/T 864 表 A.1 水文的示例为降水量、水面蒸发量、水位、流量、含沙量、泥沙颗粒级配、水温、
# 冰情、气温、水生态、墒情和分析计算评价结果。只收录主要要素明确属于这些示例的表，
# 子类取 SL 323 所在章：第 6 章实时信息类、第 7 章预报信息类。其余表的取舍见材料文档
HYDROLOGY_TABLES = {
    "SLT864-2026-A1-WATER-HYDROLOGY-REALTIME": (
        "6",
        "第 6 章实时信息类表",
        {
            *("ST_PPTN_R", "ST_STORM_R", "ST_PSTAT_R", "ST_DAYEV_R", "ST_ESTAT_R"),
            *("ST_RIVER_R", "ST_RSVR_R", "ST_WAS_R", "ST_TIDE_R"),
            *("ST_RVAV_R", "ST_RSVRAV_R", "ST_WASAV_R", "ST_TIDEAV_R"),
            *("ST_RVEVS_R", "ST_RSVREVS_R", "ST_WASEVS_R", "ST_TIDEEVS_R"),
            *("ST_SED_R", "ST_TMP_R", "ST_TMPAV_R", "ST_TMPEVS_R"),
            *("ST_QLICEINF_R", "ST_QTICEINF_R", "ST_SOIL_R"),
        },
    ),
    "SLT864-2026-A1-WATER-HYDROLOGY-FORECAST": (
        "7",
        "第 7 章预报信息类表",
        {"ST_FORECAST_F", "ST_TDFR_F", "ST_ASTROTD_F", "ST_SEDFR_F", "ST_ICEFR_F"},
    ),
}


def import_rules(path: Path) -> tuple[dict[str, list[Candidate]], dict]:
    grouped = defaultdict(lambda: defaultdict(list))
    originals = {}
    with xlsx_rows(path, "业务术语") as rows:
        for number, row in named_rows(rows, 2, RULE_COLUMNS):
            term = term_key(row["业务术语*"])
            grade = row["固定分级*"]
            levels = [row[column] for column in LEVELS]
            while levels and not levels[-1]:
                levels.pop()
            if not term or not re.fullmatch("[1-5]级", grade) or not levels or not all(levels):
                raise ValueError(f"规则库第 {number} 行术语、固定分级或分类层级无效")
            if row["动态分级(XXXX行)"]:
                raise ValueError(f"规则库第 {number} 行包含尚未支持的动态分级")
            originals[number] = row
            grouped[term][tuple(levels), int(grade[0])].append(number)
    rules = {}
    for term, outcomes in grouped.items():
        options = []
        for (levels, grade), numbers in outcomes.items():
            sources = "；".join(f"第 {i} 行「{originals[i]['业务术语*']}」" for i in numbers)
            basis = "；".join(
                dict.fromkeys(originals[i]["分级依据"] for i in numbers if originals[i]["分级依据"])
            )
            options.append(
                Candidate(
                    path=" / ".join(levels),
                    grade=grade,
                    source=f"业务术语 · {sources} · {basis or '未填分级依据'}",
                )
            )
        rules[term] = options
    return rules, originals


def bound_json(path: Path, source: Path, label: str) -> dict:
    # 人工录入的核对数据须绑定原件哈希，防止换版后沿用旧页码和结论
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    actual = hashlib.sha256(source.read_bytes()).hexdigest() if source.is_file() else None
    if actual is None or data.get("_source_sha256") != actual:
        raise ValueError(f"{label}与本机标准 PDF 的 SHA-256 不一致")
    return data


def load_references(path: Path, source: Path) -> dict:
    """读取对照扫描原页录入的 SL/T 864 参考条目，缺失时返回空目录"""
    data = bound_json(path, source, "SL/T 864 参考数据")
    Catalog(version="check", fields={}, rules={}, **{k: v for k, v in data.items() if k[0] != "_"})
    return data


def apply_published_review(fields: dict, tables: list[dict], review: dict) -> None:
    """按 SL 323 发布版扫描件逐项核对的结果修订可搜索版字段

    可搜索版是印刷前的 Word 转档，字段名以发布版为准。正文与附录 B 的同表差异
    只有发布版能消解时才放行，两版印刷相同且字段说明无法判定的保留并写明原因
    """
    issues = {item["table"]: item["issues"] for item in tables}
    for key, entry in review["fields"].items():
        field = fields.get(key)
        if field is None:
            raise ValueError(f"发布版核对条目不在目录：{key}")
        if "name" in entry:
            field.name = entry["name"]
        elif not field.caution:
            # 类型结论只针对解析时标出的差异，差异消失说明核对数据已过期
            raise ValueError(f"发布版核对条目没有待核差异：{key}")
        else:
            field.caution = entry.get("caution", "")
        note = entry.get("note") or entry["caution"]
        field.source += f" · 发布版核对：{note}"
        issues[key.split(".")[0]].append(f"{key} 发布版核对：{note}")


def table_references(tables: list[dict], references: list[dict]) -> dict[str, Candidate]:
    """按表所属业务环节生成 SL/T 864 最低参考，未录入对应参考条目时不生成"""
    chapters = {item["table"]: item["chapter"].split(".")[0] for item in tables}
    entries = {item["id"]: item for item in references}
    result = {}
    for key, (chapter, label, names) in HYDROLOGY_TABLES.items():
        if key not in entries:
            continue
        if any(chapters.get(name) != chapter for name in names):
            raise ValueError(f"业务环节映射与 SL 323 {label}不符")
        item = entries[key]
        source = f"{item['source']} · 按所属表推定：SL 323—2011 {label}，未核对字段本身"
        for name in names:
            result[name] = Candidate(
                path=item["path"], grade=item["minimumGrade"], source=source, reference=True
            )
    return result


def save(path: Path, content: str) -> None:
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        tmp.write(content)
    Path(tmp.name).replace(path)


def main() -> None:
    base = Path("materials")
    pdf = base / "02 实时雨水情数据库表结构与标识符 SL323-2011.pdf"
    excel = base / RULE_FILE
    pages = dict(read_pages(pdf))
    fields, tables = parse_standard(pages)
    index = field_index(pages)
    if not set(index.values()) <= set(fields):
        raise ValueError("附录 B 字段索引指向的标准字段不在目录")
    review = bound_json(
        Path(".local/sl323-published-review.json"), base / PUBLISHED_FILE, "SL 323 发布版核对数据"
    )
    if review:
        apply_published_review(fields, tables, review)
    rules, originals = import_rules(excel)
    counts = {
        "rows": len(originals),
        "terms": len(rules),
        "ambiguous": sum(len(v) > 1 for v in rules.values()),
        "multi_grade": sum(len({c.grade for c in v}) > 1 for v in rules.values()),
    }
    if counts != {"rows": 4351, "terms": 2344, "ambiguous": 647, "multi_grade": 229}:
        raise ValueError(f"当前规则库与已核验基线不符：{counts}")
    # 仅附加逐项核验过的最低参考，不能用合成映射填补真实规则空白
    for term, candidates in REFERENCES.rules.items():
        rules.setdefault(term_key(term), candidates)
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (pdf, excel)}
    reference_data = load_references(Path(".local/slt864-reference-data.json"), base / SLT864_FILE)
    if reference_data:
        hashes[SLT864_FILE] = reference_data.pop("_source_sha256")
    if review:
        hashes[PUBLISHED_FILE] = review["_source_sha256"]
    stages = table_references(tables, reference_data.get("standardReferences", []))
    catalog = Catalog(
        version="sl323-v1",
        fields=fields,
        rules=rules,
        tableReferences=stages,
        fieldIndex=index,
        **reference_data,
    )
    digest = hashlib.sha256((catalog.model_dump_json() + json.dumps(hashes)).encode()).hexdigest()
    catalog.version += "-" + digest[:16]
    report = {
        "version": catalog.version,
        "sha256": hashes,
        "tables": tables,
        "counts": counts,
        "rules": originals,
        "standardReferences": [item.model_dump() for item in catalog.standardReferences],
        "gradeFactors": [item.model_dump() for item in catalog.gradeFactors],
        "importanceReferences": [item.model_dump() for item in catalog.importanceReferences],
    }
    output = Path(".local")
    output.mkdir(exist_ok=True)
    save(output / f"{catalog.version}.json", json.dumps(report, ensure_ascii=False, indent=2))
    save(output / "catalog.json", catalog.model_dump_json())
    print(catalog.version, len(tables), "张表", len(fields), "个字段", counts)


if __name__ == "__main__":
    main()
