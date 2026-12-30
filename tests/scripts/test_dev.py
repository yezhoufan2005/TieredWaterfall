"""本地开发启动脚本：命令构造与端口配置，不实际启动服务"""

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
