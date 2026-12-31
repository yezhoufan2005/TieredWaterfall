"""从开发集人工结果推导业务倾向，见 ADR 0008

人工结果不作为正确标准，但其系统性做法代表业务倾向：在与 SL 323、SL/T 864 不冲突时采信。
只读开发集，留出集标签不参与。倾向分四类，均须达到最少行数和一致比例：

- 表倾向：标准表的业务字段在人工结果中归同一路径，整表字段沿用
- 辅助字段倾向：编码、时间、标志、备注随表主体归类，按种类核对人工是否确有此倾向
- 术语倾向：按字段索引等价映射得到的术语在人工结果中归同一路径
- 级别倾向：表 A.1 路径上人工多取的级别，不低于最低参考时作为常用级别

与标准冲突的候选不采用，连同原因写入证据。倾向和逐表证据含人工结果派生内容，只写入本机 .local/
"""

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from backend.app.assist import allowed_paths
from backend.app.domain import (
    Candidate,
    Catalog,
    RecordRow,
    Tendencies,
    field_kind,
    term_key,
    with_tendencies,
)
from scripts.audit_materials import MANUAL_FILE, METADATA, manual_rows
from scripts.build_catalog import ELEMENTS, standard_levels
from scripts.evaluate_model import ADJUDICATED_ALIASES, LABELS, grade_of, path_key, record_rows

MIN_ROWS = 3
MIN_SHARE = 0.8
HYDROLOGY = "水利业务数据 / 水文 / "
# SL 323 第 6–8 章为实时、预报、统计信息类。其中含表 A.1 水文示例要素的字段，标准按数据内容归水文，
# 人工按监测对象的归类与此冲突，见 ADR 0003、0008
OBSERVATION_CHAPTERS = {"6", "7", "8"}
# 第 5 章中内容属水文分析计算或测验成果的表，学生确认不采信人工的对象归类
STANDARD_CONTENT = {
    "ST_FRAPAR_B": "洪水频率分析参数属表 A.1 水文示例的分析计算评价结果",
    "ST_RVSECT_B": "大断面测验成果属水文测验数据，不是险工险段的属性",
}
FOLDS = 5


def label_path(raw: str) -> str:
    """人工分类写成表 A.1 的路径写法，已核对的末级别名按 ADR 0007 对应"""
    alias = ADJUDICATED_ALIASES.get(path_key(raw, True))
    if alias:
        return alias
    # 人工写法如“监测站 (点)”，去掉层级内空白后再统一括号，与表 A.1 写法比较
    parts = ["".join(part.split()) for part in raw.split("-") if part.strip()]
    return " / ".join(standard_levels(parts))


def chapter(field_source: str) -> str:
    found = re.search(r"第 (\d+)\.", field_source)
    return found.group(1) if found else ""


def element(name: str) -> str:
    return next((e for word, e in ELEMENTS if word in name), "")


def top(counts: Counter) -> tuple[tuple[str, int], int, int] | None:
    """最多的（路径、级别）及其行数和总行数；行数或比例不足时为空"""
    total = sum(counts.values())
    if total < MIN_ROWS:
        return None
    best, hit = counts.most_common(1)[0]
    return (best, hit, total) if hit / total >= MIN_SHARE else None


class Derivation:
    def __init__(self, catalog: Catalog, rows: list[RecordRow], labels: dict[int, dict[str, str]]):
        self.catalog = catalog
        self.paths = allowed_paths(catalog)
        self.accepted: list[dict] = []
        self.rejected: list[dict] = []
        self.own: dict[str, list[tuple[RecordRow, str, int]]] = defaultdict(list)
        self.mapped: dict[str, list[tuple[RecordRow, str, int]]] = defaultdict(list)
        self.by_path: dict[str, Counter[int]] = defaultdict(Counter)
        for row in rows:
            label = labels.get(row.id, {})
            grade = grade_of(label.get("分级", ""))
            if not row.term or not label.get("分类") or grade is None:
                continue
            path = label_path(label["分类"])
            self.by_path[path][grade] += 1
            key = f"{row.table}.{row.code}".upper()
            standard = catalog.fields.get(key)
            if standard and term_key(row.term) == term_key(f"{standard.tableName}-{standard.name}"):
                self.own[key.split(".")[0]].append((row, path, grade))
            elif row.termSource.startswith("等价映射"):
                self.mapped[term_key(row.term)].append((row, path, grade))

    def conflict(self, path: str, grade: int, table: str, names: list[str]) -> str:
        """倾向与标准冲突时返回原因。names 是倾向要覆盖的业务字段名"""
        option = self.paths.get(path)
        if option is None:
            return "路径不在 SL/T 864 表 A.1 或规则库"
        if grade < option.minimum:
            return f"低于表 A.1 最低参考 {option.minimum} 级"
        # 表级参考来自 SL 323 表类，人工的水文子类与之不同也算冲突，如实时表标为预报
        stage = self.catalog.tableReferences.get(table)
        if stage and stage.path != path:
            return f"与按所属表推定的标准参考 {stage.path} 冲突"
        if path.startswith(HYDROLOGY):
            return ""
        if table in STANDARD_CONTENT:
            return STANDARD_CONTENT[table]
        fields = [f for k, f in self.catalog.fields.items() if k.split(".")[0] == table]
        if fields and chapter(fields[0].source) in OBSERVATION_CHAPTERS:
            found = sorted({e for name in names if (e := element(name))})
            if found:
                return f"SL 323 第 {chapter(fields[0].source)} 章观测表含表 A.1 水文要素：{'、'.join(found)}"
        return ""

    def candidate(self, path: str, grade: int, basis: str, hit: int, total: int) -> Candidate:
        source = f"业务倾向 · {basis} · 开发集人工 {hit}/{total} 行 · 未与 SL 323、SL/T 864 冲突 · ADR 0008"
        return Candidate(path=path, grade=grade, source=source)

    def record(self, kind: str, subject: str, best, hit: int, total: int, reason: str) -> None:
        item = {"kind": kind, "subject": subject, "path": best[0], "grade": best[1], "hit": hit}
        item["total"] = total
        if reason:
            self.rejected.append({**item, "reason": reason})
        else:
            self.accepted.append(item)

    def table_tendencies(self) -> dict[str, tuple[str, int, int, int]]:
        result = {}
        for table, items in sorted(self.own.items()):
            content = [(r, p, g) for r, p, g in items if not field_kind(self.name(r))]
            found = top(Counter((p, g) for _, p, g in content))
            if found is None:
                continue
            best, hit, total = found
            names = [f.name for k, f in self.catalog.fields.items() if k.split(".")[0] == table]
            reason = self.conflict(*best, table, [n for n in names if not field_kind(n)])
            self.record("表", table, best, hit, total, reason)
            if not reason:
                result[table] = (*best, hit, total)
        return result

    def name(self, row: RecordRow) -> str:
        return self.catalog.fields[f"{row.table}.{row.code}".upper()].name

    def auxiliary_kinds(self) -> dict[str, tuple[int, int]]:
        """按种类核对人工是否让辅助字段随表内业务字段的主要路径"""
        counts: dict[str, Counter] = defaultdict(Counter)
        for items in self.own.values():
            content = Counter(p for r, p, _ in items if not field_kind(self.name(r)))
            if not content:
                continue
            main = content.most_common(1)[0][0]
            for row, path, _ in items:
                if kind := field_kind(self.name(row)):
                    counts[kind][path == main] += 1
        result = {}
        for kind, c in sorted(counts.items()):
            hit, total = c[True], c[True] + c[False]
            item = {"kind": "辅助字段", "subject": kind, "hit": hit, "total": total}
            if total >= MIN_ROWS and hit / total >= MIN_SHARE:
                self.accepted.append(item)
                result[kind] = (hit, total)
            else:
                self.rejected.append({**item, "reason": f"随表主体的比例未达 {MIN_SHARE:.0%}"})
        return result

    def derive(self) -> Tendencies:
        fields: dict[str, Candidate] = {}
        tables = self.table_tendencies()
        for key, field in self.catalog.fields.items():
            table = key.split(".")[0]
            if key in self.catalog.fieldRules or field.caution or table not in tables:
                continue
            path, grade, hit, total = tables[table]
            fields[key] = self.candidate(path, grade, f"{field.tableName}整表归类", hit, total)
        kinds = self.auxiliary_kinds()
        for key, field in self.catalog.fields.items():
            table = key.split(".")[0]
            kind = field_kind(field.name)
            if (
                kind not in kinds
                or key in fields
                or key in self.catalog.fieldRules
                or field.caution
            ):
                continue
            # 主体路径由标准决定：表级标准参考在先，其次为已采纳的表倾向
            stage = self.catalog.tableReferences.get(table)
            if stage is None:
                continue
            hit, total = kinds[kind]
            grade = self.paths[stage.path].usual
            basis = f"{kind}字段随表主体，主体取 {field.tableName}的表级标准参考"
            fields[key] = self.candidate(stage.path, grade, basis, hit, total)
        terms: dict[str, Candidate] = {}
        for term, items in sorted(self.mapped.items()):
            found = top(Counter((p, g) for _, p, g in items))
            if found is None:
                continue
            best, hit, total = found
            owner = self.catalog.fieldIndex.get(items[0][0].code.upper(), "")
            table = owner.split(".")[0]
            name = self.catalog.fields[owner].name if owner else ""
            reason = self.conflict(*best, table, [name] if not field_kind(name) else [])
            self.record("术语", term, best, hit, total, reason)
            if not reason:
                terms[term] = self.candidate(*best, f"等价映射术语「{term}」", hit, total)
        grades: dict[str, Candidate] = {}
        references = {r.path: r for r in self.catalog.standardReferences}
        for path, counts in sorted(self.by_path.items()):
            found = top(Counter({(path, g): n for g, n in counts.items()}))
            if path not in references or found is None:
                continue
            (_, grade), hit, total = found
            option = self.paths[path]
            if grade == option.usual:
                continue
            reason = "" if grade >= option.minimum else f"低于表 A.1 最低参考 {option.minimum} 级"
            if path in self.catalog.adoptedGrades:
                reason = "已有依据标准和学生决定的采信级别，见 ADR 0007"
            self.record("级别", path, (path, grade), hit, total, reason)
            if not reason:
                grades[path] = self.candidate(path, grade, "表 A.1 路径常用级别", hit, total)
        body = {
            "fields": {k: v.model_dump() for k, v in fields.items()},
            "terms": {k: v.model_dump() for k, v in terms.items()},
            "grades": {k: v.model_dump() for k, v in grades.items()},
        }
        digest = hashlib.sha256(
            json.dumps([self.catalog.version, body], ensure_ascii=False, sort_keys=True).encode()
        ).hexdigest()
        return Tendencies(
            version=f"tendency-v1-{digest[:12]}",
            baseCatalog=self.catalog.version,
            fields=fields,
            terms=terms,
            grades=grades,
        )


def fold_of(table: str) -> int:
    group = re.sub(r"_COPY\d+$", "", table.upper())
    return int(hashlib.sha256(group.encode()).hexdigest(), 16) % FOLDS


def matched(rows: list[RecordRow], labels: dict[int, dict[str, str]]) -> Counter:
    """按倾向自动完成的行与人工的一致情况。分类按一级类名统一后比较，同评估脚本的映射口径"""
    c: Counter = Counter()
    for row in rows:
        if row.status != "已匹配" or not row.result.source.startswith("业务倾向"):
            continue
        label = labels.get(row.id, {})
        grade = grade_of(label.get("分级", ""))
        if not label.get("分类") or grade is None:
            continue
        cls = path_key(row.result.path, True) == path_key(label_path(label["分类"]), True)
        level = row.result.grade == grade
        c.update(total=1, classification=cls, grade=level, joint=cls and level)
    return c


def cross_validate(
    source: dict[int, dict[str, str]],
    context: list[RecordRow],
    labels: dict[int, dict[str, str]],
    catalog: Catalog,
) -> dict:
    """按来源表组分 5 折：用其余各折推导，在留下的一折上检验，估计对未见过的表的泛化"""
    total: Counter = Counter()
    for fold in range(FOLDS):
        train = [r for r in context if fold_of(r.table) != fold]
        test_ids = [r.id for r in context if fold_of(r.table) == fold]
        tendencies = Derivation(catalog, train, labels).derive()
        rows = record_rows(source, test_ids, with_tendencies(catalog, tendencies))
        total.update(matched(rows, labels))
        total.update(rows=len(rows))
    return dict(total)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--materials", type=Path, default=Path("materials"))
    parser.add_argument("--split", type=Path, default=Path(".local/evaluation/rainfall-v1.json"))
    parser.add_argument("--catalog", type=Path, default=Path(".local/catalog.json"))
    parser.add_argument("--output", type=Path, default=Path(".local/tendencies.json"))
    parser.add_argument("--archive", type=Path, default=Path(".local/evaluation/tendencies"))
    args = parser.parse_args()
    split = json.loads(args.split.read_text(encoding="utf-8"))
    catalog = Catalog.model_validate_json(args.catalog.read_text(encoding="utf-8"))
    ids = split["partitions"]["development"]
    source = manual_rows(args.materials / MANUAL_FILE, METADATA)
    context = record_rows(source, ids, catalog)
    everything = manual_rows(args.materials / MANUAL_FILE, ("表名", "字段名", *LABELS))
    # 只保留开发集标签，留出集不进入推导
    labels = {i: everything[i] for i in ids}
    derivation = Derivation(catalog, context, labels)
    tendencies = derivation.derive()
    applied = record_rows(source, ids, with_tendencies(catalog, tendencies))
    before = Counter(r.status for r in context)
    after = Counter(r.status for r in applied)
    summary = {
        "version": tendencies.version,
        "baseCatalog": catalog.version,
        "split": split["version"],
        "counts": {k: len(getattr(tendencies, k)) for k in ("fields", "terms", "grades")},
        "accepted": dict(Counter(i["kind"] for i in derivation.accepted)),
        "rejected": dict(Counter(i["kind"] for i in derivation.rejected)),
        "development": {
            "status_before": dict(before),
            "status_after": dict(after),
            # 倾向由开发集标签推导，这是拟合程度，不是泛化准确率
            "in_sample": dict(matched(applied, labels)),
            "cross_validated": cross_validate(source, context, labels, catalog),
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(tendencies.model_dump_json(indent=2), encoding="utf-8")
    # 按版本留存倾向、逐项证据和摘要，作为实验原始数据，见 docs/experiments
    archive = args.archive / tendencies.version
    archive.parent.mkdir(parents=True, exist_ok=True)
    evidence = {
        **summary,
        "thresholds": {"minRows": MIN_ROWS, "minShare": MIN_SHARE},
        "acceptedItems": derivation.accepted,
        "rejectedItems": derivation.rejected,
    }
    archive.with_suffix(".json").write_text(tendencies.model_dump_json(indent=2), "utf-8")
    Path(f"{archive}-evidence.json").write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
