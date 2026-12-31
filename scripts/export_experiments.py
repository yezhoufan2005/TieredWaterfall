"""把本机评估报告整理为可公开的实验记录，供实验报告和论文附录引用

只输出聚合指标和版本信息：不含逐字段标签、字段明细或模型输出。逐行缓存和完整报告留在本机
.local/evaluation/，用 manifest.json 的 SHA-256 与本记录对应，见 docs/experiments/README.md
"""

import argparse
import csv
import hashlib
import json
from pathlib import Path

# 进入公开记录的指标，键为 CSV 列名，值为报告中的路径
METRICS = {
    "术语确认": ("pipeline", "term_confirmed"),
    "规则自动完成": ("pipeline", "stage2_completed"),
    "规则覆盖全体": ("pipeline", "coverage"),
    "规则完成-分类一致": ("pipeline", "completed_classification"),
    "规则完成-分类一致（一级类名统一后）": ("pipeline", "completed_classification_mapped"),
    "规则完成-级别一致": ("pipeline", "completed_grade"),
    "规则完成-联合一致": ("pipeline", "completed_joint"),
    "规则完成-裁定联合一致": ("pipeline_standard_adjudicated", "completed_joint"),
    "模型-分类一致": ("classification", "classification"),
    "模型-分类一致（一级类名统一后）": ("classification", "classification_mapped"),
    "模型-级别一致": ("classification", "grade"),
    "模型-联合一致": ("classification", "joint"),
    "模型-审查通过": ("classification", "passed"),
    "模型-裁定后标签可达": ("source_adjudicated_model", "classification", "label_reachable_mapped"),
}


def pick(report: dict, path: tuple[str, ...]) -> dict | None:
    value = report
    for key in path:
        if not isinstance(value, dict) or key not in value:
            return None
        value = value[key]
    return value


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def summarise(path: Path) -> dict:
    report = json.loads(path.read_text(encoding="utf-8"))
    # 早期报告未记录变体，从归档文件名补全，如 report-dev-v6-skip-only.json
    variant = report.get("variant") or path.stem.split("-v6-")[-1] if "-v6-" in path.stem else ""
    row = {
        "报告": path.name,
        "报告SHA256": sha256(path)[:16],
        "区间": report.get("partition") or "development",
        "外发": report.get("disclosure", ""),
        "变体": report.get("variant") or variant,
        "提示": report.get("promptVersion", ""),
        "目录": report.get("catalog", ""),
        "业务倾向": report.get("tendencies") or "",
        "提交": (report.get("commit") or "")[:7],
        "代码未提交": "是" if report.get("dirty") else "",
        "模型行数": report.get("rows", ""),
        "失败": sum(v for k, v in report.get("outcomes", {}).items() if k.endswith("失败")),
        "token": report.get("tokens", ""),
        "缓存token": report.get("cached_prompt_tokens", ""),
        "调用次数": report.get("calls", ""),
        # 仅缓存评分的运行没有推断耗时
        "耗时秒": report.get("duration_seconds", "")
        if report.get("duration_seconds", 0) > 1
        else "",
    }
    for name, location in METRICS.items():
        value = pick(report, location)
        row[name] = f"{value['hit']}/{value['total']}" if value else ""
    return row


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=Path(".local/evaluation/reports"))
    parser.add_argument("--output", type=Path, default=Path("docs/experiments/runs.csv"))
    args = parser.parse_args()
    rows = []
    for path in sorted(args.reports.glob("*.json")):
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            parser.exit(1, f"报告无法读取：{path}（{exc}）\n")
        if isinstance(report, dict) and {"classification", "pipeline"} & set(report):
            rows.append(summarise(path))
    if not rows:
        parser.exit(1, f"没有报告：{args.reports}\n")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} 份报告 → {args.output}")


if __name__ == "__main__":
    main()
