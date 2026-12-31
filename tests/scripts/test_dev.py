"""本地开发启动脚本：命令构造、端口配置与进程管理，不实际启动服务"""

import pytest

from scripts import dev


def test_backend_command_enables_reload_and_uses_current_python():
    command = dev.backend_command(9001)
    assert command[0] == dev.sys.executable
    assert command[1:4] == ["-m", "uvicorn", "backend.app.api:app"]
    assert "--reload" in command and "--reload-dir" in command
    assert command[command.index("--reload-dir") + 1] == "backend"
    assert command[command.index("--port") + 1] == "9001"


def test_frontend_command_and_env_point_to_backend(monkeypatch):
    monkeypatch.setattr(dev.shutil, "which", lambda name: "/usr/local/bin/pnpm")
    command = dev.frontend_command(5174)
    assert command == ["/usr/local/bin/pnpm", "dev", "--host", "127.0.0.1", "--port", "5174"]
    env = dev.frontend_env(9001, 5174)
    assert env["TW_API_TARGET"] == "http://127.0.0.1:9001"
    assert env["TW_WEB_PORT"] == "5174"


def test_missing_pnpm_reports_install_hint(monkeypatch):
    monkeypatch.setattr(dev.shutil, "which", lambda name: None)
    try:
        dev.frontend_command(5173)
    except SystemExit as error:
        assert "pnpm" in str(error)
    else:
        raise AssertionError("缺少 pnpm 时应退出")


# 进程管理：依赖安装、后端就绪等待、停止与主循环退出码
class FakeProcess:
    def __init__(self, returncode=None):
        self.returncode = returncode
        self.terminated = False
        self.killed = False
        self.pid = 4242

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode or 0

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.killed = True


def test_ensure_frontend_deps_skips_installed_and_installs_when_missing(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev.shutil, "which", lambda name: "/usr/local/bin/pnpm")
    monkeypatch.setattr(dev.subprocess, "run", lambda *args, **kwargs: calls.append((args, kwargs)))

    # node_modules 存在时直接返回
    (tmp_path / "frontend" / "node_modules").mkdir(parents=True)
    dev.ensure_frontend_deps()
    assert calls == []

    # 缺失时以冻结锁文件安装
    (tmp_path / "frontend" / "node_modules").rmdir()
    dev.ensure_frontend_deps()
    assert len(calls) == 1
    (args, kwargs) = calls[0]
    assert args[0] == ["/usr/local/bin/pnpm", "install", "--frozen-lockfile"]
    assert kwargs["cwd"] == tmp_path / "frontend" and kwargs["check"] is True

    # 缺少 pnpm 时退出并提示
    monkeypatch.setattr(dev.shutil, "which", lambda name: None)
    try:
        dev.ensure_frontend_deps()
    except SystemExit as error:
        assert "pnpm" in str(error)
    else:
        raise AssertionError("缺少 pnpm 时应退出")


def test_wait_backend_reads_health_and_detects_early_exit():
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Health(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Health) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            dev.wait_backend(server.server_port, FakeProcess(), seconds=3)
        finally:
            server.shutdown()

    with pytest.raises(SystemExit, match="后端启动失败，退出码 2"):
        dev.wait_backend(1, FakeProcess(returncode=2), seconds=1)

    import socket

    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    with pytest.raises(SystemExit, match="等待后端健康检查超时"):
        dev.wait_backend(port, FakeProcess(), seconds=0.3)


def test_stop_terminates_running_process_and_skips_finished(monkeypatch):
    signals = []
    monkeypatch.setattr(dev.os, "killpg", lambda pid, sig: signals.append((pid, sig)))
    monkeypatch.setattr(dev.os, "getpgid", lambda pid: pid)

    running = FakeProcess()
    dev.stop(running)
    assert signals == [(4242, dev.signal.SIGTERM)]

    finished = FakeProcess(returncode=0)
    dev.stop(finished)
    dev.stop(None)
    assert signals == [(4242, dev.signal.SIGTERM)]

    tolerant = FakeProcess()
    monkeypatch.setattr(
        dev.os, "killpg", lambda pid, sig: (_ for _ in ()).throw(ProcessLookupError())
    )
    dev.stop(tolerant)
    assert tolerant.terminated is True


def test_run_stops_children_and_reports_exit_codes(monkeypatch):
    stops = []
    monkeypatch.setattr(dev, "ensure_frontend_deps", lambda: None)
    monkeypatch.setattr(dev, "wait_backend", lambda port, process: None)
    monkeypatch.setattr(dev, "stop", stops.append)
    monkeypatch.setattr(dev, "frontend_command", lambda port: ["pnpm"])
    monkeypatch.setattr(dev.time, "sleep", lambda seconds: None)

    def setup(backend_code, frontend_code):
        # 按启动顺序返回：第一次为后端，第二次为前端
        created = [FakeProcess(backend_code), FakeProcess(frontend_code)]
        processes = iter(created)
        monkeypatch.setattr(dev.subprocess, "Popen", lambda *args, **kwargs: next(processes))
        return created

    # 子进程以 0 退出也视为意外结束，返回非零
    created = setup(0, None)
    assert dev.run(8000, 5173, install=False) == 1
    # 退出时先后停止前端与后端
    assert stops == list(reversed(created))
    stops.clear()

    # 子进程失败时透传退出码
    created = setup(None, 3)
    assert dev.run(8000, 5173, install=False) == 3
    assert stops == list(reversed(created))
    stops.clear()

    # Ctrl-C 正常退出并停止子进程
    monkeypatch.setattr(
        dev.time, "sleep", lambda seconds: (_ for _ in ()).throw(KeyboardInterrupt())
    )
    created = setup(None, None)
    assert dev.run(8000, 5173, install=False) == 0
    assert stops == list(reversed(created))
