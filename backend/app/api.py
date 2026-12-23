import os
from contextlib import asynccontextmanager
from pathlib import Path
from struct import error as StructError
from typing import Annotated
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from fastapi import FastAPI, HTTPException, Query, Response, UploadFile
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from xlrd import XLRDError
from xlrd.compdoc import CompDocError

from .catalog import CATALOG, REFERENCES
from .domain import Catalog, Metadata, RecordRow, Required, ReviewRequest
from .store import Conflict, Store, Task, TaskSummary
from .workbooks import MAX_BYTES, MAX_ROWS, Preview, export_excel, preview_excel


class TaskRequest(BaseModel):
    name: Required
    fields: list[Metadata] = Field(min_length=1, max_length=MAX_ROWS)
    demo: bool = Field(default=False, strict=True)


def create_app(database: Path, catalog_path: Path | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.catalog = (
            Catalog.model_validate_json(catalog_path.read_bytes()) if catalog_path else REFERENCES
        )
        app.state.store = Store(database)
        try:
            yield
        finally:
            app.state.store.engine.dispose()

    app = FastAPI(title="TieredWaterfall", lifespan=lifespan)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/preview")
    def preview(file: UploadFile) -> Preview:
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in {".xls", ".xlsx"}:
            raise HTTPException(415, "仅支持 XLS 和 XLSX")
        content = file.file.read(MAX_BYTES + 1)
        if len(content) > MAX_BYTES:
            raise HTTPException(413, "文件超过 5 MB")
        try:
            return preview_excel(content, suffix)
        except (
            XLRDError,
            CompDocError,
            BadZipFile,
            KeyError,
            IndexError,
            StructError,
            ParseError,
            OSError,
            RuntimeError,
        ) as exc:
            raise HTTPException(422, "工作簿损坏、加密或格式不正确") from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/tasks", status_code=201)
    def create_task(request: TaskRequest) -> Task:
        try:
            catalog = CATALOG if request.demo else app.state.catalog
            return app.state.store.create(request.name, request.fields, catalog)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/tasks")
    def list_tasks(limit: Annotated[int, Query(ge=1, le=100)] = 20) -> list[TaskSummary]:
        return app.state.store.list(limit)

    @app.get("/api/tasks/latest")
    def latest() -> Task | None:
        return app.state.store.get()

    @app.get("/api/tasks/{task_id}")
    def get_task(task_id: int) -> Task:
        task = app.state.store.get(task_id)
        if task is None:
            raise HTTPException(404, "任务不存在")
        return task

    @app.post("/api/tasks/{task_id}/rows/{row_id}/reviews")
    def review(task_id: int, row_id: int, change: ReviewRequest) -> RecordRow:
        try:
            return app.state.store.review(task_id, row_id, change)
        except Conflict as exc:
            raise HTTPException(409, "记录已更新，请刷新后重新核对") from exc
        except LookupError as exc:
            raise HTTPException(404, "未找到该字段") from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/tasks/{task_id}/export", response_class=Response)
    def export(task_id: int) -> Response:
        task = get_task(task_id)
        return Response(
            export_excel(task.rows, task.catalog.version),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="review-{task.id}.xlsx"'},
        )

    if static := os.getenv("TW_STATIC"):
        app.mount("/", StaticFiles(directory=static, html=True))
    return app


catalog_path = Path(".local/catalog.json")
if configured := os.getenv("TW_CATALOG"):
    catalog_path = Path(configured)
app = create_app(
    Path(os.environ.get("TW_DATABASE", ".local/tasks.sqlite3")),
    catalog_path if configured or catalog_path.is_file() else None,
)
