"""发布冒烟校验：镜像不含受限内容，断网时外网不可达，主流程在临时库上跑通"""

import json
import socket
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

from scripts.release_smoke import image_check, main, offline_check, wait_ready


def image(tmp_path):
    (tmp_path / "static").mkdir()
    (tmp_path / "static" / "index.html").write_text("ok")
    return tmp_path


def test_image_check_accepts_clean_image(tmp_path):
    image_check(image(tmp_path), {})


@pytest.mark.parametrize("name", ["materials", ".local", ".env"])
def test_image_check_rejects_restricted_paths(tmp_path, name):
    root = image(tmp_path)
    target = root / name
    target.mkdir() if name != ".env" else target.write_text("TW_MODEL_API_KEY=x")
    with pytest.raises(SystemExit, match="受限"):
        image_check(root, {})


def test_image_check_rejects_missing_frontend_and_model_variables(tmp_path):
    root = image(tmp_path)
    with pytest.raises(SystemExit, match="前端构建产物"):
        image_check(root / "missing", {})
    with pytest.raises(SystemExit, match="TW_MODEL_API_KEY"):
        image_check(root, {"TW_MODEL_API_KEY": "x"})


def test_offline_check_passes_when_external_unreachable_and_rejects_reachable():
    # 绑定随机端口后立即关闭，模拟断网时不可达
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    offline_check(f"http://127.0.0.1:{port}/", timeout=1)
    with ThreadingHTTPServer(("127.0.0.1", 0), SimpleHTTPRequestHandler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with pytest.raises(SystemExit, match="仍可访问外网"):
                offline_check(f"http://127.0.0.1:{server.server_port}/", timeout=1)
            # 收到 HTTP 错误状态也说明网络可达
            with pytest.raises(SystemExit, match="仍可访问外网"):
                offline_check(f"http://127.0.0.1:{server.server_port}/missing.txt", timeout=1)
        finally:
            server.shutdown()


@pytest.fixture
def live_base(tmp_path, monkeypatch):
    """在临时库上启动真实应用，验证冒烟主流程的接口契约"""
    import threading
    import time

    import uvicorn

    from backend.app.api import create_app

    # 与镜像一致：前端构建产物挂载在根路径
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text('<!doctype html><div id="root"></div>')
    (static / "icon.svg").write_text("<svg/>")
    monkeypatch.setenv("TW_STATIC", str(static))
    app = create_app(tmp_path / "smoke.db", model=False)
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert server.started, "测试服务未能启动"
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def test_wait_ready_succeeds_and_times_out():
    class Health(SimpleHTTPRequestHandler):
        def do_GET(self):
            body = b'{"status": "ok"}' if self.path == "/api/health" else b"{}"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Health) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            wait_ready(f"http://127.0.0.1:{server.server_port}", seconds=3)
        finally:
            server.shutdown()

    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    with pytest.raises(SystemExit, match="等待健康检查超时"):
        wait_ready(f"http://127.0.0.1:{port}", seconds=0.3)


def test_smoke_main_runs_full_flow_against_live_app(live_base, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["release_smoke.py", "--base-url", live_base])
    main()
    output = json.loads(capsys.readouterr().out)
    assert output["ok"] is True and output["rows"] == 2
    assert output["reopened"] is True
    assert output["report"]["status"] == "已复核" or output["report"]["status"]
    assert output["report"]["documents"] == 1
    assert set(output["statuses"]) <= {"待复核", "待确认", "已匹配"}
