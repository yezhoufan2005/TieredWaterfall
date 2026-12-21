from pathlib import Path

from alembic import command
from alembic.config import Config
from pydantic import BaseModel
from sqlalchemy import MetaData, create_engine, select

from .catalog import classify
from .domain import Catalog, Metadata, RecordRow, ReviewRequest, revise


class Task(BaseModel):
    id: int
    name: str
    catalog: Catalog
    rows: list[RecordRow]


class Conflict(Exception):
    pass


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(f"sqlite:///{path}")
        config = Config()
        config.set_main_option("script_location", str(Path(__file__).parents[1] / "migrations"))
        with self.engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        metadata = MetaData()
        metadata.reflect(bind=self.engine, only=["tasks", "records"])
        self.tasks = metadata.tables["tasks"]
        self.records = metadata.tables["records"]

    def create(self, name: str, fields: list[Metadata], catalog: Catalog) -> Task:
        if len({f.id for f in fields}) != len(fields):
            raise ValueError("来源序号重复")
        rows = [classify(field, catalog) for field in sorted(fields, key=lambda item: item.id)]
        with self.engine.begin() as conn:
            result = conn.execute(
                self.tasks.insert().values(name=name, catalog=catalog.model_dump())
            )
            task_id = result.inserted_primary_key[0]
            conn.execute(
                self.records.insert(),
                [
                    {
                        "task_id": task_id,
                        "source_row": row.id,
                        "version": 0,
                        "payload": row.model_dump(mode="json"),
                    }
                    for row in rows
                ],
            )
        return Task(id=task_id, name=name, catalog=catalog, rows=rows)

    def get(self, task_id: int | None = None) -> Task | None:
        query = select(self.tasks).order_by(self.tasks.c.id.desc()).limit(1)
        if task_id is not None:
            query = query.where(self.tasks.c.id == task_id)
        with self.engine.connect() as conn:
            task = conn.execute(query).mappings().first()
            if not task:
                return None
            rows = conn.scalars(
                select(self.records.c.payload)
                .where(self.records.c.task_id == task["id"])
                .order_by(self.records.c.source_row)
            ).all()
            return Task(**task, rows=rows)

    def review(self, task_id: int, source_row: int, change: ReviewRequest) -> RecordRow:
        records = self.records
        key = (records.c.task_id == task_id) & (records.c.source_row == source_row)
        with self.engine.begin() as conn:
            data = conn.execute(
                select(records.c.payload, records.c.version, self.tasks.c.catalog)
                .join(self.tasks)
                .where(key)
            ).first()
            if not data:
                raise LookupError
            if data.version != change.version:
                raise Conflict
            updated = revise(
                RecordRow.model_validate(data.payload), change, Catalog.model_validate(data.catalog)
            )
            # 写入时再次比较版本，避免两个标签页丢失彼此的复核记录。
            result = conn.execute(
                records.update()
                .where(key, records.c.version == change.version)
                .values(payload=updated.model_dump(mode="json"), version=change.version + 1)
            )
            if not result.rowcount:
                raise Conflict
            return updated
