"""全量流程回归：1,272 行输入经 API 建任务、重启恢复和导出，只输出聚合计数

只读人工表的四列输入，不读标签和历史结果。用于验证流程覆盖，不是一致率评估。
同时记录各步骤耗时（秒），对照路线图第 8 节的性能预算，耗时含进程内 HTTP 与 SQLite 读写
"""

import argparse
import json
import platform
import time
from collections import Counter
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from xlrd import XLRDError

from backend.app.api import create_app
from scripts.audit_materials import MANUAL_FILE, METADATA, manual_rows


def regress(fields: list[dict], catalog: Path | None, database: Path) -> dict:
    timings = {}

    def timed(name: str, action):
        started = time.perf_counter()
        result = action()
        timings[name] = round(time.perf_counter() - started, 3)
        return result

    with TestClient(create_app(database, catalog)) as client:
        response = timed(
            "create",
            lambda: client.post("/api/tasks", json={"name": "全量回归", "fields": fields}),
        )
        if response.status_code != 201:
            raise ValueError(f"建任务失败：{response.status_code} {response.text[:200]}")
        task = response.json()
        content = timed("export", lambda: client.get(f"/api/tasks/{task['id']}/export").content)
        exported = load_workbook(BytesIO(content))
    # 重新启动后读取，验证任务可恢复且与创建时一致
    with TestClient(create_app(database, catalog)) as client:
        reopened = timed("reopen", lambda: client.get(f"/api/tasks/{task['id']}").json())
        listed = client.get("/api/tasks", params={"limit": 1}).json()[0]
    rows = task["rows"]
    problems = []
    if reopened["rows"] != rows:
        problems.append("重启后任务内容不同")
    if [row["id"] for row in rows] != sorted(f["id"] for f in fields):
        problems.append("结果行与输入行不一一对应")
    if exported.active.max_row - 1 != len(rows):
        problems.append("导出行数与任务行数不同")
    statuses = Counter(row["status"] for row in rows)
    if listed["statuses"] != dict(statuses):
        problems.append("任务列表的状态计数与任务内容不同")
    for row in rows:
        # 每行须有结果或明确状态；已匹配必须是唯一的非参考规则
        if row["status"] == "已匹配" and (row["result"] is None or row["result"]["reference"]):
            problems.append(f"第 {row['id']} 行已匹配但没有规则结果")
        if row["status"] == "待复核" and not row["reason"]:
            problems.append(f"第 {row['id']} 行待复核但没有原因")
        if row["status"] == "待确认" and row["term"]:
            problems.append(f"第 {row['id']} 行有术语却待确认")
    return {
        "catalog": task["catalog"]["version"],
        "rows": len(rows),
        "statuses": dict(sorted(statuses.items())),
        "reasons": dict(sorted(Counter(r["reason"] for r in rows if r["reason"]).items())),
        "termSources": dict(sorted(Counter(r["termSource"].split(" · ")[0] for r in rows).items())),
        "problems": problems,
        "seconds": timings,
        "machine": f"{platform.system()} {platform.machine()} · Python {platform.python_version()}",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--materials", type=Path, default=Path("materials"))
    parser.add_argument("--catalog", type=Path, default=Path(".local/catalog.json"))
    parser.add_argument("--baseline", type=Path, help="上次输出的 JSON，列出计数变化")
    args = parser.parse_args()
    try:
        source = manual_rows(args.materials / MANUAL_FILE, METADATA)
        fields = [
            {
                "id": n,
                "table": r["表名"],
                "tableNote": r["表描述"],
                "code": r["字段名"],
                "note": r["字段描述"],
            }
            for n, r in sorted(source.items())
        ]
        with TemporaryDirectory() as folder:
            result = regress(fields, args.catalog, Path(folder) / "regress.sqlite3")
        baseline = json.loads(args.baseline.read_text(encoding="utf-8")) if args.baseline else None
    except (OSError, KeyError, ValueError, XLRDError) as error:
        parser.exit(1, f"全量回归失败：{error}\n")
    if baseline:
        result["changes"] = {
            f"{group}.{key}": [baseline[group].get(key, 0), result[group].get(key, 0)]
            for group in ("statuses", "reasons", "termSources")
            for key in sorted({*baseline[group], *result[group]})
            if baseline[group].get(key, 0) != result[group].get(key, 0)
        }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["problems"]:
        parser.exit(1)


if __name__ == "__main__":
    main()
