"""本地开发启动：同时运行后端热重载和前端 Vite HMR

一条命令替代两个终端，不重建镜像；后端默认数据库在 .local/tasks.sqlite3。
前端开发服务器把 /api 转发到本机后端，修改前后端代码后自动刷新
"""

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def backend_command(port: int) -> list[str]:
    # 复用当前 uv 环境的解释器，避免再次启动 uv 带来的开销
    return [
        sys.executable,
        "-m",
        "uvicorn",
        "backend.app.api:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--reload",
        "--reload-dir",
        "backend",
    ]


def frontend_command(port: int) -> list[str]:
    pnpm = shutil.which("pnpm")
    if pnpm is None:
        raise SystemExit("未找到 pnpm，请先安装 Node.js 24 和 pnpm 11.15.1")
    return [pnpm, "dev", "--host", "127.0.0.1", "--port", str(port)]


def frontend_env(api_port: int, web_port: int) -> dict[str, str]:
    env = os.environ.copy()
    env["TW_API_TARGET"] = f"http://127.0.0.1:{api_port}"
    env["TW_WEB_PORT"] = str(web_port)
    return env


def ensure_frontend_deps() -> None:
    if (ROOT / "frontend" / "node_modules").is_dir():
        return
    pnpm = shutil.which("pnpm")
    if pnpm is None:
        raise SystemExit("未找到 pnpm，请先安装 Node.js 24 和 pnpm 11.15.1")
    print("首次运行，安装前端依赖……", flush=True)
    subprocess.run([pnpm, "install", "--frozen-lockfile"], cwd=ROOT / "frontend", check=True)


def wait_backend(port: int, process: subprocess.Popen, seconds: float = 30) -> None:
    deadline = time.monotonic() + seconds
    url = f"http://127.0.0.1:{port}/api/health"
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise SystemExit(f"后端启动失败，退出码 {process.returncode}")
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except (urllib.error.URLError, OSError):
            time.sleep(0.2)
    raise SystemExit("等待后端健康检查超时")


def stop(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(process.pid), signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()


def run(api_port: int, web_port: int, install: bool = True) -> int:
    if install:
        ensure_frontend_deps()
    backend = subprocess.Popen(
        backend_command(api_port),
        cwd=ROOT,
        start_new_session=True,
    )
    frontend = None
    try:
        wait_backend(api_port, backend)
        frontend = subprocess.Popen(
            frontend_command(web_port),
            cwd=ROOT / "frontend",
            env=frontend_env(api_port, web_port),
            start_new_session=True,
        )
        print(f"后端 http://127.0.0.1:{api_port} （修改 backend 后自动重载）", flush=True)
        print(f"前端 http://127.0.0.1:{web_port} （修改 frontend 后热更新）", flush=True)
        print("按 Ctrl-C 同时停止前后端", flush=True)
        while True:
            for name, process in (("后端", backend), ("前端", frontend)):
                if process.poll() is not None:
                    # 子进程在脚本主动停止前退出，即使退出码为 0 也按异常结束处理
                    code = process.returncode
                    if code == 0:
                        print(f"{name}进程意外退出", flush=True)
                        return 1
                    return code
            time.sleep(0.3)
    except KeyboardInterrupt:
        return 0
    finally:
        stop(frontend)
        stop(backend)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-port", type=int, default=int(os.environ.get("TW_API_PORT", "8000")))
    parser.add_argument("--web-port", type=int, default=int(os.environ.get("TW_WEB_PORT", "5173")))
    args = parser.parse_args()
    raise SystemExit(run(args.api_port, args.web_port))


if __name__ == "__main__":
    main()
