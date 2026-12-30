"""测试公共设施：统一使用临时库、关闭模型配置读取，避免用例依赖本机 `.env`

各组目录只保留与自身业务相关的构造辅助；临时库、应用实例与报告请求等跨领域内容放在这里
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.api import create_app


def make_app(tmp_path: Path, name: str = "tasks.db", **kwargs):
    """构造测试应用。默认不读取本机模型配置，需要假模型时显式传入"""
    kwargs.setdefault("model", False)
    return create_app(tmp_path / name, **kwargs)


@pytest.fixture
def client(tmp_path):
    with TestClient(make_app(tmp_path)) as session:
        yield session


@pytest.fixture
def field_meta():
    """四列字段元数据的最小合法形态，编号可按需覆盖"""

    def build(number: int = 2, table: str = "DEMO_IRR", code: str = "IRNM"):
        return {"id": number, "table": table, "tableNote": "", "code": code, "note": ""}

    return build


@pytest.fixture
def report_metadata():
    """报告元数据的最小合法形态，标题和类型可覆盖"""

    def build(title: str = "示例报告", **overrides):
        base = {
            "title": title,
            "reportType": "年度水资源公报",
            "issuer": "示例水利局",
            "region": "示例流域",
            "period": "2024年",
            "sharingScope": "内部使用",
            "releaseForm": "原始明细",
        }
        base.update(overrides)
        return base

    return build
