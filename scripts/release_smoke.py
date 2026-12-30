"""发布制品冒烟校验：等待服务就绪、检查镜像内容、创建合成样例并导出

只用标准库，可在镜像内或本机对已启动实例执行。只读取合成样例，不输出材料内容
`--image-check` 在容器内运行，确认镜像不含原件、派生数据和模型凭据
`--expect-offline` 用于断网演练，额外确认容器无法访问外网
"""

import argparse
import json
import os
import time
import urllib.error
import urllib.request
import zipfile
from collections import Counter
from io import BytesIO
from pathlib import Path

APP = Path("/app")
FORBIDDEN = ("materials", ".local", ".env")
MODEL_VARS = (
    "TW_MODEL_BASE_URL",
    "TW_MODEL_API_KEY",
    "TW_MODEL_NAME",
    "TW_MODEL_PROXY",
    "TW_VISION_BASE_URL",
    "TW_VISION_API_KEY",
    "TW_VISION_NAME",
    "TW_VISION_PROXY",
)
SAMPLE = [
    {"id": 1, "table": "ST_RIVER_R", "tableNote": "河道水情表", "code": "Z", "note": "实时水位"},
    {"id": 2, "table": "DEMO_IRR", "tableNote": "灌区信息", "code": "IRNM", "note": "灌区名称"},
]


def request(
    url: str, payload: dict | None = None, *, body: bytes | None = None, headers: dict | None = None
) -> bytes:
    data = body if body is not None else None if payload is None else json.dumps(payload).encode()
    headers = headers or ({"Content-Type": "application/json"} if data else {})
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"请求失败：{url} 返回 {exc.code} {exc.read()[:200]!r}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise SystemExit(f"请求失败：{url}：{exc}") from exc


def image_check(root: Path = APP, environ=None) -> None:
    env = os.environ if environ is None else environ
    leaked = [name for name in FORBIDDEN if (root / name).exists()]
    if leaked:
        raise SystemExit(f"镜像含受限目录或文件：{', '.join(leaked)}")
    if not (root / "static" / "index.html").is_file():
        raise SystemExit("镜像缺少前端构建产物")
    configured = [name for name in MODEL_VARS if env.get(name)]
    if configured:
        raise SystemExit(f"镜像含模型配置变量：{', '.join(configured)}")


def offline_check(url: str = "https://example.com", timeout: float = 3) -> None:
    try:
        with urllib.request.urlopen(url, timeout=timeout):
            raise SystemExit("断网演练失败：容器仍可访问外网")
    except urllib.error.HTTPError as exc:
        # 收到 HTTP 响应说明网络可达，同样视为断网演练失败
        raise SystemExit("断网演练失败：容器仍可访问外网") from exc
    except (urllib.error.URLError, OSError):
        return


def wait_ready(base: str, seconds: float = 30) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(base + "/api/health", timeout=2) as response:
                if json.loads(response.read()).get("status") == "ok":
                    return
        except (urllib.error.URLError, OSError, ValueError):
            pass
        time.sleep(0.5)
    raise SystemExit("等待健康检查超时")


def smoke(base: str) -> dict:
    wait_ready(base)
    if b'id="root"' not in request(base + "/"):
        raise SystemExit("首页缺少挂载节点")
    request(base + "/icon.svg")
    tendencies = json.loads(request(base + "/api/tendencies"))
    if tendencies["available"]:
        raise SystemExit("干净环境不应带有业务倾向")

    task = json.loads(
        request(base + "/api/tasks", {"name": "发布校验", "demo": True, "fields": SAMPLE})
    )
    rows = task["rows"]
    if [row["id"] for row in rows] != [field["id"] for field in SAMPLE]:
        raise SystemExit("合成样例结果行与输入不一致")
    statuses = Counter(row["status"] for row in rows)
    if set(statuses) - {"待复核", "待确认", "已匹配"}:
        raise SystemExit(f"合成样例出现未知状态：{dict(statuses)}")
    if task["catalog"]["version"] != "demo-v1":
        raise SystemExit("合成样例未使用演示目录")

    content = request(f"{base}/api/tasks/{task['id']}/export")
    with zipfile.ZipFile(BytesIO(content)) as book:
        if "xl/workbook.xml" not in book.namelist():
            raise SystemExit("导出文件不是有效的工作簿")
    report = _report_smoke(base, task["id"])
    return {
        "rows": len(rows),
        "statuses": dict(statuses),
        "reopened": _reopen(base, task["id"]),
        "report": report,
    }


def _upload(url: str, filename: str, content: bytes, content_type: str) -> bytes:
    boundary = "----tiered-waterfall-smoke"
    body = (
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode()
        + content
        + f"\r\n--{boundary}--\r\n".encode()
    )
    return request(
        url,
        body=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )


def _report_smoke(base: str, task_id: int) -> dict:
    report = json.loads(
        request(
            base + "/api/reports",
            {
                "name": "发布校验报告",
                "taskId": task_id,
                "metadata": {
                    "title": "合成水资源公报",
                    "reportType": "年度水资源公报",
                    "sharingScope": "内部使用",
                    "releaseForm": "原始明细",
                    "context": [],
                },
                "demo": True,
            },
        )
    )
    manifest = json.dumps(
        {
            "sections": [{"heading": "1 综述", "page": 2, "text": "全年供水量 120 亿立方米"}],
            "tables": [
                {
                    "caption": "表 1 供水量",
                    "page": 2,
                    "headers": ["指标", "数值"],
                    "rows": [["供水量", "120"]],
                }
            ],
        },
        ensure_ascii=False,
    ).encode()
    uploaded = json.loads(
        _upload(
            f"{base}/api/reports/{report['id']}/documents",
            "report-manifest.json",
            manifest,
            "application/json",
        )
    )
    if uploaded["documents"][-1]["status"] != "已解析":
        raise SystemExit("报告结构化清单解析失败")
    content = request(f"{base}/api/reports/{report['id']}/export")
    with zipfile.ZipFile(BytesIO(content)) as book:
        workbook = book.read("xl/workbook.xml").decode("utf-8")
        if "报告结论" not in workbook or "字段依据" not in workbook:
            raise SystemExit("报告导出缺少工作表")
    model = json.loads(request(f"{base}/api/reports/{report['id']}/model"))
    if model.get("promptVersion") != "report-assist-v1":
        raise SystemExit("报告模型辅助状态异常")
    return {
        "id": report["id"],
        "status": uploaded["conclusion"]["status"],
        "documents": len(uploaded["documents"]),
    }


def _reopen(base: str, task_id: int) -> bool:
    reopened = json.loads(request(f"{base}/api/tasks/{task_id}"))
    return len(reopened["rows"]) == len(SAMPLE)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--image-check", action="store_true")
    parser.add_argument("--expect-offline", action="store_true")
    args = parser.parse_args()
    if args.image_check:
        image_check()
    if args.expect_offline:
        offline_check()
    result = smoke(args.base_url.rstrip("/"))
    if not result["reopened"]:
        raise SystemExit("重新读取任务失败")
    print(json.dumps({"ok": True, **result}, ensure_ascii=False))


if __name__ == "__main__":
    main()
