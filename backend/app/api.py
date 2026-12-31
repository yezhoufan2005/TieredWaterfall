"""HTTP 应用入口：初始化存储、模型与解析队列，挂载按领域拆分的路由

路由在 routes/ 下按 system、tasks、reports、rules、model 分组；判定在 catalog 与 domain，
持久化在 store，模型调用在 runner。任务创建时绑定当前目录快照，之后的判定和复核都使用该快照
"""

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from .catalog import REFERENCES
from .documents import OcrEngine, VisionEngine
from .domain import Catalog, Tendencies
from .llm import ModelConfig, load_config
from .report_parse import ParseQueue
from .routes import ROUTERS
from .runner import Runner
from .store import Store
from .vision import load_vision


class SPAStaticFiles(StaticFiles):
    """前端使用路径路由，构建产物中不存在的页面路径回落到 index.html"""

    async def get_response(self, path: str, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            # 带扩展名的资源缺失仍返回 404，避免把脚本或图片错误地返回成 HTML
            if exc.status_code == 404 and "." not in path.rsplit("/", 1)[-1]:
                return await super().get_response("index.html", scope)
            raise


def load_tendencies(path: Path | None, catalog: Catalog) -> tuple[Tendencies | None, str]:
    if path is None or not path.is_file():
        return None, "未推导业务倾向"
    tendencies = Tendencies.model_validate_json(path.read_bytes())
    if tendencies.baseCatalog != catalog.version:
        return None, f"业务倾向基于目录 {tendencies.baseCatalog}，与当前目录不符，需重新推导"
    return tendencies, ""


def create_app(
    database: Path,
    catalog_path: Path | None = None,
    model: bool = True,
    tendencies_path: Path | None = None,
    ocr: OcrEngine | None = None,
    vision: VisionEngine | None = None,
    parse_timeout: int = 120,
    parse_workers: int = 2,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.catalog = (
            Catalog.model_validate_json(catalog_path.read_bytes()) if catalog_path else REFERENCES
        )
        app.state.tendencies, app.state.tendency_issue = load_tendencies(
            tendencies_path, app.state.catalog
        )
        app.state.store = Store(database)
        saved = app.state.store.model_config()
        stored_config = (
            ModelConfig(
                base_url=saved["baseUrl"],
                api_key=saved["apiKey"],
                model=saved["model"],
                proxy=saved.get("proxy", ""),
            )
            if saved
            else None
        )
        app.state.runner = Runner(
            app.state.store, stored_config or (load_config() if model else None)
        )
        vision_engine = vision if vision is not None else (load_vision() if model else None)
        app.state.vision = vision_engine
        app.state.ocr = ocr
        app.state.parse_timeout = parse_timeout
        app.state.parse_queue = ParseQueue(
            app.state.store,
            ocr,
            vision=vision_engine,
            max_workers=parse_workers,
            timeout_seconds=parse_timeout,
        )
        try:
            yield
        finally:
            app.state.parse_queue.shutdown()
            app.state.store.engine.dispose()

    app = FastAPI(title="TieredWaterfall", lifespan=lifespan)
    for router in ROUTERS:
        app.include_router(router)

    if static := os.getenv("TW_STATIC"):
        app.mount("/", SPAStaticFiles(directory=static, html=True))
    return app


catalog_path = Path(".local/catalog.json")
if configured := os.getenv("TW_CATALOG"):
    catalog_path = Path(configured)
app = create_app(
    Path(os.environ.get("TW_DATABASE", ".local/tasks.sqlite3")),
    catalog_path if configured or catalog_path.is_file() else None,
    tendencies_path=Path(os.environ.get("TW_TENDENCIES", ".local/tendencies.json")),
)
