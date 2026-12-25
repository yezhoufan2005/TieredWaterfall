"""模型建议评估：推断与评分分开，推断只读四列输入，评分单独读取人工标签

推断结果逐行写入本机 JSONL，按（行号、外发模式、提示版本、目录版本）缓存，中断后重跑只补缺失行。
报告同时给出不含模型的规则流程指标。留出集只能在写入冻结记录后运行，推断代码、目录、
提示或模型与冻结记录不符时拒绝，见 docs/evaluation.md
"""

import argparse
import hashlib
import json
import subprocess
import sys
import threading
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from xlrd import XLRDError

from backend.app.assist import Skip, allowed_paths, suggest
from backend.app.catalog import classify
from backend.app.domain import Catalog, Metadata, RecordRow
from backend.app.llm import ChatClient, ServiceError, load_config
from backend.app.suggestions import PROMPT_VERSION, ModelSettings
from scripts.audit_materials import MANUAL_FILE, METADATA, comparison_key, manual_rows

LABELS = ("业务术语", "分类", "分级")
# 影响推断结果的代码，冻结后这些路径不得再有改动
INFERENCE_PATHS = ("backend/app", "scripts/evaluate_model.py", "scripts/audit_materials.py")
# 映射口径：两侧一级类名按 SL/T 864 第 5.1 节统一后比较，人工标签沿用“行政管理数据”等旧称。
# 只作单列的诊断口径，论文主指标仍按原文比较
PREFIXES = {"基础数据": "水利基础数据", "业务数据": "水利业务数据", "行政管理数据": "管理数据"}


def record_rows(source: dict[int, dict[str, str]], ids: Iterable[int], catalog: Catalog):
    return [
        classify(
            Metadata(
                id=n,
                table=source[n]["表名"],
                tableNote=source[n]["表描述"],
                code=source[n]["字段名"],
                note=source[n]["字段描述"],
            ),
            catalog,
        )
        for n in ids
    ]


def sample(rows: list[RecordRow], size: int) -> list[RecordRow]:
    """按状态和原因分层，组内按行号等步长抽取，结果可复现。同表字段仍从完整行集合中取"""
    groups: dict[str, list[RecordRow]] = {}
    for row in rows:
        groups.setdefault(f"{row.status}{row.reason}", []).append(row)
    picked = []
    for group in groups.values():
        step = max(1, len(group) // size)
        picked += group[::step][:size]
    return sorted(picked, key=lambda r: r.id)


def cache_key(row_id: int, settings: ModelSettings, catalog: Catalog) -> str:
    return f"{row_id}|{settings.disclosure}|{PROMPT_VERSION}|{catalog.version}"


def infer(
    rows: list[RecordRow],
    context: list[RecordRow],
    catalog: Catalog,
    settings: ModelSettings,
    call,
    cache: Path,
    concurrency: int = 4,
) -> list[dict]:
    """逐行生成建议并追加到缓存。call 为 None 时只读缓存。服务不可用时停止，已完成的行保留"""
    done = {}
    if cache.is_file():
        for line in cache.read_text(encoding="utf-8").splitlines():
            item = json.loads(line)
            done[item["key"]] = item
    todo = [
        r
        for r in rows
        if call is not None
        and r.status in ("待确认", "待复核")
        and cache_key(r.id, settings, catalog) not in done
    ]
    lock = threading.Lock()
    stop = threading.Event()

    def one(row: RecordRow) -> None:
        if stop.is_set():
            return
        item = {
            "key": cache_key(row.id, settings, catalog),
            "id": row.id,
            "status": row.status,
            "reason": row.reason,
        }
        try:
            item["suggestion"] = suggest(row, catalog, context, settings, call).model_dump(
                mode="json"
            )
        except Skip as skip:
            item["skip"] = str(skip)
        except ServiceError as error:
            stop.set()
            print(f"停止：{error}", file=sys.stderr, flush=True)
            return
        with lock:
            done[item["key"]] = item
            with cache.open("a", encoding="utf-8") as file:
                file.write(json.dumps(item, ensure_ascii=False) + "\n")
            if len(done) % 25 == 0:
                print(f"{len(done)} 行已完成", file=sys.stderr, flush=True)

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        list(pool.map(one, todo))
    keys = {cache_key(r.id, settings, catalog) for r in rows}
    return [item for key, item in done.items() if key in keys]


def path_key(path: str, mapped: bool = False) -> str:
    parts = [p.strip() for p in path.replace(" / ", "-").split("-")]
    if mapped and parts:
        parts[0] = PREFIXES.get(parts[0], parts[0])
    return comparison_key("-".join(parts))


def grade_of(label: str) -> int | None:
    digits = label.strip().removesuffix("级")
    return int(digits) if digits.isdigit() else None


def rate(hit: int, total: int) -> dict:
    return {"hit": hit, "total": total, "rate": round(hit / total, 4) if total else None}


def score(
    items: list[dict], rows: list[RecordRow], labels: dict[int, dict[str, str]], catalog: Catalog
) -> dict:
    """按行号关联人工标签。缺分类或分级的行不进入对应分母"""
    by_id = {r.id: r for r in rows}
    reachable = {path_key(p) for p in allowed_paths(catalog)}
    reachable_mapped = {path_key(p, True) for p in allowed_paths(catalog)}
    outcome: Counter[str] = Counter()
    tokens = 0
    term = Counter()
    stage2 = Counter()
    by_reason: dict[str, Counter] = {}
    baseline = Counter()
    # 分类不一致时按两级路径聚合，区分口径差异（如人工按监测对象归类）与模型选错类别
    confusion: Counter[str] = Counter()
    for item in items:
        label = labels[item["id"]]
        row = by_id[item["id"]]
        if "skip" in item:
            outcome[f"{item['status']} · 跳过"] += 1
            continue
        s = item["suggestion"]
        tokens += s["tokens"]
        if s["error"]:
            outcome[f"{item['status']} · 失败"] += 1
            continue
        status = (s.get("assessment") or {}).get("status", "无审查")
        outcome[f"{item['status']} · 审查{status}"] += 1
        passed = status == "通过"
        if s["stage"] == "术语":
            if not label["业务术语"]:
                continue
            hit = comparison_key(s["term"]["term"]) == comparison_key(label["业务术语"])
            term.update(total=1, hit=hit, passed=passed, passed_hit=passed and hit)
            continue
        if not label["分类"] or grade_of(label["分级"]) is None:
            continue
        proposal = s["proposal"]
        want, grade = label["分类"], grade_of(label["分级"])
        cls = path_key(proposal["path"]) == path_key(want)
        mapped = path_key(proposal["path"], True) == path_key(want, True)
        level = proposal["grade"] == grade
        flags = {
            "total": 1,
            "class": cls,
            "mapped": mapped,
            "grade": level,
            "joint": cls and level,
            "reachable": path_key(want) in reachable,
            "reachable_mapped": path_key(want, True) in reachable_mapped,
            "passed": passed,
            "passed_joint": passed and cls and level,
            "passed_mapped_joint": passed and mapped and level,
        }
        stage2.update(flags)
        if not mapped:
            two = "-".join(path_key(proposal["path"], True).split("-")[:2])
            confusion[f"{two} → 人工 {'-'.join(path_key(want, True).split('-')[:2])}"] += 1
        by_reason.setdefault(item["reason"], Counter()).update(flags)
        # 对照：只有一个候选时直接沿用该候选
        if len(row.candidates) == 1:
            c = row.candidates[0]
            baseline.update(
                total=1,
                class_=path_key(c.path) == path_key(want),
                grade=c.grade == grade,
                model_class=cls,
                model_grade=level,
            )

    def stage2_report(c: Counter) -> dict:
        return {
            "rows": c["total"],
            "classification": rate(c["class"], c["total"]),
            "classification_mapped": rate(c["mapped"], c["total"]),
            "grade": rate(c["grade"], c["total"]),
            "joint": rate(c["joint"], c["total"]),
            "label_reachable": rate(c["reachable"], c["total"]),
            "label_reachable_mapped": rate(c["reachable_mapped"], c["total"]),
            "passed": rate(c["passed"], c["total"]),
            "passed_joint": rate(c["passed_joint"], c["passed"]),
            "passed_mapped_joint": rate(c["passed_mapped_joint"], c["passed"]),
        }

    return {
        "rows": len(items),
        "tokens": tokens,
        "outcomes": dict(sorted(outcome.items())),
        "term": {
            "agreement": rate(term["hit"], term["total"]),
            "passed": rate(term["passed"], term["total"]),
            "passed_agreement": rate(term["passed_hit"], term["passed"]),
        },
        "classification": stage2_report(stage2),
        "by_reason": {k: stage2_report(v) for k, v in sorted(by_reason.items())},
        "classification_disagreements": dict(confusion.most_common(12)),
        "single_candidate_baseline": {
            "rows": baseline["total"],
            "candidate_classification": rate(baseline["class_"], baseline["total"]),
            "candidate_grade": rate(baseline["grade"], baseline["total"]),
            "model_classification": rate(baseline["model_class"], baseline["total"]),
            "model_grade": rate(baseline["model_grade"], baseline["total"]),
        },
    }


def pipeline(rows: list[RecordRow], labels: dict[int, dict[str, str]]) -> dict:
    """不含模型的规则流程指标，口径同路线图第 8 节。缺分类或分级的行不进入一致率分母"""
    termed = [r for r in rows if r.term]
    done = [r for r in termed if r.status == "已匹配"]
    named = [r for r in termed if labels[r.id]["业务术语"]]

    def labeled(r: RecordRow) -> bool:
        return bool(labels[r.id]["分类"]) and grade_of(labels[r.id]["分级"]) is not None

    hits = Counter()
    for r in done:
        if not labeled(r):
            continue
        want = labels[r.id]
        cls = path_key(r.result.path) == path_key(want["分类"])
        mapped = path_key(r.result.path, True) == path_key(want["分类"], True)
        level = r.result.grade == grade_of(want["分级"])
        hits.update(total=1, cls=cls, mapped=mapped, grade=level, joint=cls and level)
    term_hits = sum(
        comparison_key(r.term) == comparison_key(labels[r.id]["业务术语"]) for r in named
    )
    return {
        "rows": len(rows),
        "term_confirmed": rate(len(termed), len(rows)),
        "term_agreement": rate(term_hits, len(named)),
        "stage2_completed": rate(len(done), len(termed)),
        "coverage": rate(len(done), len(rows)),
        "completed_classification": rate(hits["cls"], hits["total"]),
        "completed_classification_mapped": rate(hits["mapped"], hits["total"]),
        "completed_grade": rate(hits["grade"], hits["total"]),
        "completed_joint": rate(hits["joint"], hits["total"]),
        "labeled_joint": rate(hits["joint"], sum(labeled(r) for r in rows)),
        "pending": dict(
            Counter(
                f"{r.status}{' · ' + r.reason if r.reason else ''}"
                for r in rows
                if r.status != "已匹配"
            )
        ),
    }


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout.strip()


def freeze_state(catalog: Catalog, split: dict, model: str, base_url: str) -> dict:
    """当前推断条件。推断代码有未提交改动时拒绝，冻结记录须对应已提交版本"""
    if git("status", "--porcelain", "--untracked-files=no", "--", *INFERENCE_PATHS):
        raise ValueError("推断代码有未提交的改动")
    return {
        "commit": git("rev-parse", "HEAD"),
        "catalog": catalog.version,
        "promptVersion": PROMPT_VERSION,
        "model": model,
        # 不保存可能含内网主机名的地址，只固定地址摘要以识别服务切换
        "endpointFingerprint": hashlib.sha256(base_url.encode()).hexdigest(),
        "split": split["version"],
    }


def check_freeze(frozen: dict, current: dict) -> None:
    """推断条件须与冻结记录一致。提交可以前进，但推断代码相对冻结提交不得改动"""
    changed = [
        k
        for k in ("catalog", "promptVersion", "model", "endpointFingerprint", "split")
        if frozen[k] != current[k]
    ]
    if changed:
        raise ValueError(f"与冻结记录不一致：{', '.join(changed)}")
    if frozen["commit"] != current["commit"]:
        diff = git(
            "diff", "--name-only", frozen["commit"], current["commit"], "--", *INFERENCE_PATHS
        )
        if diff:
            raise ValueError(f"冻结后推断代码有改动：{diff.replace(chr(10), ', ')}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--materials", type=Path, default=Path("materials"))
    parser.add_argument("--split", type=Path, default=Path(".local/evaluation/rainfall-v1.json"))
    parser.add_argument("--catalog", type=Path, default=Path(".local/catalog.json"))
    parser.add_argument("--partition", choices=("development", "holdout"), default="development")
    parser.add_argument("--cache", type=Path, help="默认按区间写入 .local/evaluation/model-*.jsonl")
    parser.add_argument("--freeze", type=Path, default=Path(".local/evaluation/freeze-v1.json"))
    parser.add_argument(
        "--write-freeze", action="store_true", help="按当前代码、目录、提示和模型写入冻结记录后退出"
    )
    parser.add_argument("--disclosure", choices=("宽松", "严格"), default="宽松")
    parser.add_argument("--concurrency", type=int, default=6)
    parser.add_argument("--score-only", action="store_true", help="只对缓存评分，不调用模型")
    parser.add_argument("--sample", type=int, default=0, help="每个待处理类别按行号步长抽取的行数")
    args = parser.parse_args()
    holdout = args.partition == "holdout"
    if holdout and args.sample:
        parser.exit(1, "留出集不抽样\n")
    name = {"development": "dev", "holdout": "holdout"}[args.partition]
    cache = args.cache or Path(f".local/evaluation/model-{name}.jsonl")
    try:
        split = json.loads(args.split.read_text(encoding="utf-8"))
        catalog = Catalog.model_validate_json(args.catalog.read_text(encoding="utf-8"))
        config = None if args.score_only else load_config()
        if not args.score_only and config is None:
            parser.exit(1, "未配置模型服务\n")
        if args.write_freeze:
            if args.freeze.exists():
                parser.exit(1, f"冻结记录已存在，不覆盖：{args.freeze}\n")
            if config is None:
                parser.exit(1, "写入冻结记录需要模型配置\n")
            state = freeze_state(catalog, split, config.model, config.base_url)
            state["time"] = datetime.now(UTC).isoformat(timespec="seconds")
            args.freeze.write_text(json.dumps(state, ensure_ascii=False, indent=2), "utf-8")
            print(json.dumps(state, ensure_ascii=False, indent=2))
            return
        frozen = None
        if holdout:
            if not args.freeze.is_file():
                parser.exit(1, "留出集须先用 --write-freeze 写入冻结记录\n")
            frozen = json.loads(args.freeze.read_text(encoding="utf-8"))
            if config is not None:
                check_freeze(frozen, freeze_state(catalog, split, config.model, config.base_url))
        ids = split["partitions"][args.partition]
        context = record_rows(manual_rows(args.materials / MANUAL_FILE, METADATA), ids, catalog)
        rows = sample(context, args.sample) if args.sample else context
        settings = ModelSettings(disclosure=args.disclosure)
        call = None if config is None else ChatClient(config).complete
        items = infer(rows, context, catalog, settings, call, cache, args.concurrency)
        # 推断完成后才读取标签
        labels = manual_rows(args.materials / MANUAL_FILE, ("表名", "字段名", *LABELS))
        report = {"pipeline": pipeline(context, labels), **score(items, rows, labels, catalog)}
    except (OSError, KeyError, ValueError, XLRDError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"评估失败：{error}\n")
    report.update(
        partition=args.partition,
        disclosure=args.disclosure,
        promptVersion=PROMPT_VERSION,
        catalog=catalog.version,
        split=split["version"],
        freeze=frozen,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
