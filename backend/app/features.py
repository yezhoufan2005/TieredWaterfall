"""产品功能开关。默认值只控制入口和展示，不改变已有数据、规则结论和导出格式"""

import os
from pathlib import Path

from pydantic import BaseModel


class Features(BaseModel):
    evaluationCenter: bool
    commandPalette: bool


def env_file_values(path: Path = Path(".env")) -> dict[str, str]:
    """读取仓库根目录 .env 的键值，供环境变量未设置时回退"""
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and not key.lstrip().startswith("#"):
            values[key.strip()] = value.strip()
    return values


def load_features() -> Features:
    """环境变量优先，其次读取 .env；空值、0、false、off、no 均视为关闭"""
    defaults = {
        "TW_FEATURE_EVALUATION_CENTER": ("evaluationCenter", True),
        "TW_FEATURE_COMMAND_PALETTE": ("commandPalette", False),
    }
    file_values = env_file_values()
    values = {}
    for name, (field, default) in defaults.items():
        raw = os.environ.get(name)
        if raw is None:
            raw = file_values.get(name)
        values[field] = (
            default if raw is None else raw.strip().lower() not in {"", "0", "false", "off", "no"}
        )
    return Features(**values)
