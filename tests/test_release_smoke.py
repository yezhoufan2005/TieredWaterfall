"""发布冒烟校验：镜像不含受限内容，断网时外网不可达"""

import socket
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

from scripts.release_smoke import image_check, offline_check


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
