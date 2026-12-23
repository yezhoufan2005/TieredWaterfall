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
from scripts.sl323 import parse_standard, read_pages

SLT864_FILE = "SLT864-2026水利数据分类分级规则.pdf"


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


def load_references(path: Path, source: Path) -> dict:
    """读取对照扫描原页录入的 SL/T 864 参考条目，缺失时返回空目录

    条目须绑定原件哈希，防止换版后沿用旧页码和级别
    """
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    actual = hashlib.sha256(source.read_bytes()).hexdigest() if source.is_file() else None
    if actual is None or data.get("_source_sha256") != actual:
        raise ValueError("SL/T 864 参考数据与本机标准 PDF 的 SHA-256 不一致")
    Catalog(version="check", fields={}, rules={}, **{k: v for k, v in data.items() if k[0] != "_"})
    return data


def save(path: Path, content: str) -> None:
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        tmp.write(content)
    Path(tmp.name).replace(path)


def main() -> None:
    base = Path("materials")
    pdf = base / "02 实时雨水情数据库表结构与标识符 SL323-2011.pdf"
    excel = base / RULE_FILE
    fields, tables = parse_standard(dict(read_pages(pdf)))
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
    catalog = Catalog(version="sl323-v1", fields=fields, rules=rules, **reference_data)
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
