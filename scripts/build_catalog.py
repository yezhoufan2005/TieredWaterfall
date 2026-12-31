"""从本地授权的标准和业务术语工作簿构建目录，不读取人工或历史答案"""

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import NamedTemporaryFile

from backend.app.assist import allowed_paths
from backend.app.catalog import REFERENCES
from backend.app.domain import Candidate, Catalog, term_key
from scripts.audit_materials import LEVELS, RULE_COLUMNS, named_rows, xlsx_rows
from scripts.sl323 import field_index, parse_standard, read_pages

SLT864_FILE = "SLT864-2026水利数据分类分级规则.pdf"
# 论文使用的合并去重规则库，含原业务术语规则库的全部条目及“表名-字段名”级条目，见 ADR 0010
MERGED_RULE_FILE = "业务术语_合并去重.xlsx"
# 正式出版的扫描件，没有文本层，用于逐项核对可搜索版
PUBLISHED_FILE = "实时雨水情数据库表结构与标识符.pdf"
# 表级参考只说明表的业务环节，每项为 SL/T 864 表 A.1 路径、SL 323 所在章、来源说明和表集合
# 水文子类按 SL 323 表 2 的表编号一级码区分：第 6 章实时信息类、第 7 章预报信息类。
# 第 8 章统计信息类由实时数据统计而来，SL/T 864 未定义整编，按第 5.3 条 c 款沿用实时，见 ADR 0007。
# 第 5 章只收录测站基本属性表，其字段与表 A.1 水文测站的示例一致。
# 主要要素不在表 A.1 水文示例内或三级分类不唯一的表不收录，取舍见材料文档
TABLE_PATHS = (
    (
        "水利业务数据 / 水文 / 实时",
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
    (
        "水利业务数据 / 水文 / 预报",
        "7",
        "第 7 章预报信息类表",
        {"ST_FORECAST_F", "ST_TDFR_F", "ST_ASTROTD_F", "ST_SEDFR_F", "ST_ICEFR_F"},
    ),
    (
        "水利业务数据 / 水文 / 实时",
        "8",
        "第 8 章统计信息类表，由实时数据统计而来，按 SL/T 864 第 5.3 条 c 款沿用实时",
        {
            *("ST_PDDMYAV_S", "ST_PDMMYSQ_S", "ST_PDMMYAV_S"),
            *("ST_RVDAYMYAV_S", "ST_RVDMMYSQ_S", "ST_RVDMMYAV_S"),
            *("ST_RVDMEVSQ_S", "ST_RVYEVSQ_S", "ST_RSVRMYAV_S"),
        },
    ),
    ("水利基础数据 / 监测站（点） / 水文测站", "5", "第 5 章测站基本属性表", {"ST_STBPRP_B"}),
)
# 标准只给最低参考、未明确具体级别时采信人工，值为级别和依据，见 ADR 0007。
# 人工计数只取开发集，留出集不参与策展
ADOPTED_GRADES = {
    "水利业务数据 / 水文 / 实时": (
        3,
        (
            "表 A.1 只给最低参考 2 级，附录 A 允许按实际调整，第 6.2 节未明确具体级别；"
            "开发集人工标为实时的 150 行中 149 行为 3 级，采信人工"
        ),
    ),
}
# 字段名中的关键字对应 SL/T 864 表 A.1 水文的示例要素，按顺序取第一个命中项。
# 墒情在 SL 323 墒情表中记为各深度含水率，冰情要素先于水位、流量匹配，如“冰流量”
ELEMENTS = (
    ("冰", "冰情"),
    ("含沙", "含沙量"),
    ("颗粒", "泥沙颗粒级配"),
    ("降水", "降水量"),
    ("蒸发", "水面蒸发量"),
    ("水温", "水温"),
    ("气温", "气温"),
    ("含水率", "墒情"),
    ("水位", "水位"),
    ("流量", "流量"),
)
STATION = "水利基础数据 / 监测站（点） / 水文测站"
# 规则库一级类沿用旧称，按 SL/T 864 第 5.1 节改为标准名称，原值保留在构建报告
TOP_LEVELS = {"基础数据": "水利基础数据", "业务数据": "水利业务数据", "行政管理数据": "管理数据"}
BRACKETS = str.maketrans("()", "（）")


def standard_levels(levels: list[str]) -> tuple[str, ...]:
    """统一为 SL/T 864 表 A.1 的写法：标准一级类名、全角括号并去掉层级内空白

    合并去重表存在“监测站 (点)”“供 （取） 水量监测点”等带空格的写法，去掉空白后与表 A.1 一致
    """
    first, *rest = ("".join(level.split()).translate(BRACKETS) for level in levels)
    return TOP_LEVELS.get(first, first), *rest


def import_rules(
    path: Path, minimums: dict[str, int] | None = None
) -> tuple[dict[str, list[Candidate]], dict, list[dict]]:
    """导入业务术语规则，路径按标准写法统一

    给出 SL/T 864 最低参考时，低于最低级别的规则按标准提级，规则行与原级别记入冲突清单。
    不传最低参考时保持规则库原级别，用于核对规则库基线
    """
    minimums = minimums or {}
    grouped = defaultdict(lambda: defaultdict(list))
    originals = {}
    raised = []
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
            levels = standard_levels(levels)
            grade = int(grade[0])
            floor = minimums.get(" / ".join(levels), 0)
            if grade < floor:
                raised.append(
                    {"row": number, "path": " / ".join(levels), "grade": grade, "minimum": floor}
                )
                grade = floor
            grouped[term][levels, grade].append(number)
    original = {item["row"]: item["grade"] for item in raised}
    rules = {}
    for term, outcomes in grouped.items():
        options = []
        for (levels, grade), numbers in outcomes.items():
            sources = "；".join(
                f"第 {i} 行「{originals[i]['业务术语*']}」"
                + (f"原 {original[i]} 级" if i in original else "")
                for i in numbers
            )
            basis = "；".join(
                dict.fromkeys(originals[i]["分级依据"] for i in numbers if originals[i]["分级依据"])
            )
            source = f"业务术语 · {sources} · {basis or '未填分级依据'}"
            if any(i in original for i in numbers):
                source += f" · 低于 SL/T 864 表 A.1 最低参考，按标准取 {grade} 级"
            options.append(Candidate(path=" / ".join(levels), grade=grade, source=source))
        rules[term] = options
    return rules, originals, raised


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
    entries = {item["path"]: item for item in references}
    result = {}
    for path, chapter, label, names in TABLE_PATHS:
        if path not in entries:
            continue
        if any(chapters.get(name) != chapter for name in names):
            raise ValueError(f"业务环节映射与 SL 323 {label}不符")
        item = entries[path]
        source = f"{item['source']} · 按所属表推定：SL 323—2011 {label}，未核对字段本身"
        for name in names:
            result[name] = Candidate(
                path=item["path"], grade=item["minimumGrade"], source=source, reference=True
            )
    return result


def field_rules(catalog: Catalog) -> dict[str, Candidate]:
    """从两份标准派生字段级规则，键为标准字段键，见 ADR 0006

    水文表中名称含表 A.1 示例要素的字段，以及测站基本属性表的全部字段，按所属表的表级参考路径
    取常用级别：有采信级别时取采信级别，其次取规则库同路径常用级别，都没有时取最低参考。
    编码、时间、标志等其余字段不派生，仍待复核
    """
    paths = allowed_paths(catalog)
    ruled = {c.path for options in catalog.rules.values() for c in options if not c.reference}
    result = {}
    for key, field in catalog.fields.items():
        stage = catalog.tableReferences.get(key.split(".")[0])
        if stage is None or field.caution:
            continue
        if stage.path == STATION:
            basis = "测站基本属性表字段，对应表 A.1 水文测站的示例"
        else:
            element = next((e for word, e in ELEMENTS if word in field.name), None)
            if element is None:
                continue
            basis = f"字段名含表 A.1 水文示例要素「{element}」"
        grade = paths[stage.path].usual
        if stage.path in catalog.adoptedGrades:
            how = "采信人工级别，见 ADR 0007"
        elif stage.path in ruled:
            how = "规则库同路径常用级别"
        else:
            how = "规则库无该路径，取最低参考"
        reference = stage.source.split(" · 按所属表推定")[0]
        source = f"标准派生 · {field.tableName}-{field.name}：{basis} · {reference} · 取 {grade} 级（{how}）"
        result[key] = Candidate(path=stage.path, grade=grade, source=source)
    return result


def save(path: Path, content: str) -> None:
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        tmp.write(content)
    Path(tmp.name).replace(path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--materials", type=Path, default=Path("materials"))
    base = parser.parse_args().materials
    pdf = base / "02 实时雨水情数据库表结构与标识符 SL323-2011.pdf"
    excel = base / MERGED_RULE_FILE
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
    raw, originals, _ = import_rules(excel)
    counts = {
        "rows": len(originals),
        "terms": len(raw),
        "ambiguous": sum(len(v) > 1 for v in raw.values()),
        "multi_grade": sum(len({c.grade for c in v}) > 1 for v in raw.values()),
    }
    if counts != {"rows": 20071, "terms": 16855, "ambiguous": 893, "multi_grade": 309}:
        raise ValueError(f"当前规则库与已核验基线不符：{counts}")
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (pdf, excel)}
    reference_data = load_references(Path(".local/slt864-reference-data.json"), base / SLT864_FILE)
    if reference_data:
        hashes[SLT864_FILE] = reference_data.pop("_source_sha256")
    if review:
        hashes[PUBLISHED_FILE] = review["_source_sha256"]
    references = reference_data.get("standardReferences", [])
    minimums = {item["path"]: item["minimumGrade"] for item in references}
    rules, _, raised = import_rules(excel, minimums)
    # 表 A.1 未列的路径按第 5.3 节视为扩展分类项，保留规则库原值
    extensions = (
        sorted({c.path for v in rules.values() for c in v} - set(minimums)) if minimums else []
    )
    # 仅附加逐项核验过的最低参考，不能用合成映射填补真实规则空白
    for term, candidates in REFERENCES.rules.items():
        rules.setdefault(term_key(term), candidates)
    stages = table_references(tables, references)
    catalog = Catalog(
        version="sl323-v4",
        fields=fields,
        rules=rules,
        tableReferences=stages,
        fieldIndex=index,
        adoptedGrades={
            path: Candidate(path=path, grade=grade, source=f"采信人工 · {basis}")
            for path, (grade, basis) in ADOPTED_GRADES.items()
            if path in minimums
        },
        **reference_data,
    )
    catalog.fieldRules = field_rules(catalog)
    # 内置最低参考与派生规则依据相同，字段已有派生规则时不再保留参考
    derived = {term_key(f"{fields[k].tableName}-{fields[k].name}") for k in catalog.fieldRules}
    for term in REFERENCES.rules:
        if term_key(term) in derived and catalog.rules[term_key(term)] == REFERENCES.rules[term]:
            del catalog.rules[term_key(term)]
    digest = hashlib.sha256((catalog.model_dump_json() + json.dumps(hashes)).encode()).hexdigest()
    catalog.version += "-" + digest[:16]
    report = {
        "version": catalog.version,
        "sha256": hashes,
        "tables": tables,
        "counts": counts,
        "rules": originals,
        "raisedRules": raised,
        "extensionPaths": extensions,
        "fieldRules": dict(Counter(c.path for c in catalog.fieldRules.values())),
        "standardReferences": [item.model_dump() for item in catalog.standardReferences],
        "gradeFactors": [item.model_dump() for item in catalog.gradeFactors],
        "importanceReferences": [item.model_dump() for item in catalog.importanceReferences],
        "adoptedGrades": {path: item.model_dump() for path, item in catalog.adoptedGrades.items()},
    }
    output = Path(".local")
    output.mkdir(exist_ok=True)
    save(output / f"{catalog.version}.json", json.dumps(report, ensure_ascii=False, indent=2))
    save(output / "catalog.json", catalog.model_dump_json())
    # 按版本留存目录快照。评估缓存按目录版本区分，缺快照时无法对旧缓存重新评分
    (output / "catalogs").mkdir(exist_ok=True)
    save(output / "catalogs" / f"{catalog.version}.json", catalog.model_dump_json())
    print(catalog.version, len(tables), "张表", len(fields), "个字段", counts)
    print(
        "采信级别",
        len(catalog.adoptedGrades),
        "条，按标准提级",
        len(raised),
        "行，扩展分类项",
        len(extensions),
        "条",
    )


if __name__ == "__main__":
    main()
