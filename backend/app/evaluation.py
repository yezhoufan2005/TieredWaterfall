"""本地评估脚本摘要的读取与展示结构，只暴露指标和运行时间"""

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class EvaluationBenchmark(BaseModel):
    cases: int = 0
    metrics: dict[str, dict[str, Any]] = Field(default_factory=dict)
    ablations: dict[str, dict[str, dict[str, Any]]] = Field(default_factory=dict)


class EvaluationTemplates(BaseModel):
    metrics: dict[str, dict[str, Any]] = Field(default_factory=dict)


class EvaluationManual(BaseModel):
    available: bool = False
    summary: dict[str, Any] = Field(default_factory=dict)


class EvaluationPublic(BaseModel):
    available: bool = False
    summary: dict[str, Any] = Field(default_factory=dict)


class EvaluationRun(BaseModel):
    time: str
    benchmark: EvaluationBenchmark | None = None
    templates: EvaluationTemplates | None = None
    manual: EvaluationManual | None = None
    public: EvaluationPublic | None = None


class EvaluationState(BaseModel):
    available: bool
    latest: EvaluationRun | None = None
    runs: list[EvaluationRun] = Field(default_factory=list)


def metrics_dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def load_evaluation(folder: Path, limit: int = 5) -> EvaluationState:
    """读取本地评估脚本摘要，只保留指标和运行时间，不暴露原始材料与案例明细"""
    if not folder.is_dir():
        return EvaluationState(available=False)
    runs: list[EvaluationRun] = []
    for path in folder.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or not isinstance(data.get("benchmark"), dict):
            continue
        benchmark = data["benchmark"]
        metrics = benchmark.get("metrics")
        ablations = benchmark.get("ablations")
        if not isinstance(metrics, dict):
            continue
        if not isinstance(ablations, dict):
            ablations = {}
        try:
            runs.append(
                EvaluationRun(
                    time=str(data.get("time", "")),
                    benchmark=EvaluationBenchmark(
                        cases=int(benchmark.get("cases", 0)),
                        metrics={
                            key: metric
                            for key, metric in metrics.items()
                            if isinstance(metric, dict)
                        },
                        ablations={
                            name: {
                                key: metric
                                for key, metric in (value.get("metrics", value)).items()
                                if isinstance(metric, dict)
                            }
                            for name, value in (ablations or {}).items()
                            if isinstance(value, dict)
                        },
                    ),
                    templates=(
                        EvaluationTemplates(metrics=metrics_dict(data["templates"].get("metrics")))
                        if isinstance(data.get("templates"), dict)
                        else None
                    ),
                    manual=(
                        EvaluationManual(
                            available=bool(data["manual"].get("available", False)),
                            summary=metrics_dict(data["manual"].get("summary")),
                        )
                        if isinstance(data.get("manual"), dict)
                        else None
                    ),
                    public=(
                        EvaluationPublic(
                            available=bool(data["public"].get("available", False)),
                            summary=metrics_dict(data["public"].get("summary")),
                        )
                        if isinstance(data.get("public"), dict)
                        else None
                    ),
                )
            )
        except (TypeError, ValueError):
            continue
    runs.sort(key=lambda item: item.time, reverse=True)
    return EvaluationState(
        available=bool(runs),
        latest=runs[0] if runs else None,
        runs=runs[:limit],
    )
