"""系统接口：版本信息与 pyproject 保持一致"""

import tomllib
from pathlib import Path

from backend.app import __version__


def test_version_matches_pyproject(client):
    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    assert __version__ == project["project"]["version"]
    response = client.get("/api/version")
    assert response.status_code == 200
    assert response.json() == {"version": project["project"]["version"]}
