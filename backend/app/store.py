import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from pydantic import BaseModel
from sqlalchemy import MetaData, create_engine, func, select
from sqlalchemy.dialects.sqlite import insert

from .catalog import classify
from .domain import Catalog, Metadata, RecordRow, ReviewRequest, revise


class Task(BaseModel):
    id: int
    name: str
    catalog: Catalog
    rows: list[RecordRow]


class TaskSummary(BaseModel):
    id: int
    name: str
    catalogVersion: str
    createdAt: datetime | None
    rows: int
    statuses: dict[str, int]


class Conflict(Exception):
    pass


def snapshot_digest(catalog: dict) -> str:
    # 与迁移 0002 一致，按规范化 JSON 计算
    text = json.dumps(catalog, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def payload(row: RecordRow) -> dict:
    # 待复核原因由候选推导，不写库，避免与判定结果不一致
    return row.model_dump(mode="json", exclude={"reason"})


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
        metadata.reflect(bind=self.engine, only=["catalogs", "tasks", "records"])
        self.catalogs = metadata.tables["catalogs"]
        self.tasks = metadata.tables["tasks"]
        self.records = metadata.tables["records"]

    def create(self, name: str, fields: list[Metadata], catalog: Catalog) -> Task:
        if len({f.id for f in fields}) != len(fields):
            raise ValueError("来源序号重复")
        rows = [classify(field, catalog) for field in sorted(fields, key=lambda item: item.id)]
        snapshot = catalog.model_dump(mode="json")
        digest = snapshot_digest(snapshot)
        with self.engine.begin() as conn:
            conn.execute(
                insert(self.catalogs)
                .values(digest=digest, payload=snapshot)
                .on_conflict_do_nothing()
            )
            result = conn.execute(
                self.tasks.insert().values(
                    name=name, catalog_digest=digest, created_at=datetime.now(UTC)
                )
            )
            task_id = result.inserted_primary_key[0]
            conn.execute(
                self.records.insert(),
                [
                    {
                        "task_id": task_id,
                        "source_row": row.id,
                        "version": 0,
                        "payload": payload(row),
                    }
                    for row in rows
                ],
            )
        return Task(id=task_id, name=name, catalog=catalog, rows=rows)

    def get(self, task_id: int | None = None) -> Task | None:
        query = (
            select(self.tasks.c.id, self.tasks.c.name, self.catalogs.c.payload.label("catalog"))
            .join(self.catalogs)
            .order_by(self.tasks.c.id.desc())
            .limit(1)
        )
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

    def list(self, limit: int) -> list[TaskSummary]:
        """最近的任务及各状态行数，供重新打开历史任务"""
        tasks, records = self.tasks, self.records
        status = func.json_extract(records.c.payload, "$.status")
        with self.engine.connect() as conn:
            recent = conn.execute(
                select(
                    tasks.c.id,
                    tasks.c.name,
                    tasks.c.created_at,
                    func.json_extract(self.catalogs.c.payload, "$.version").label("version"),
                )
                .join(self.catalogs)
                .order_by(tasks.c.id.desc())
                .limit(limit)
            ).all()
            counts: dict[int, Counter[str]] = {task.id: Counter() for task in recent}
            for task_id, value, total in conn.execute(
                select(records.c.task_id, status, func.count())
                .where(records.c.task_id.in_(counts))
                .group_by(records.c.task_id, status)
            ):
                counts[task_id][value] = total
        return [
            TaskSummary(
                id=task.id,
                name=task.name,
                catalogVersion=task.version,
                # SQLite 不保存时区，写入时统一为 UTC
                createdAt=task.created_at and task.created_at.replace(tzinfo=UTC),
                rows=sum(counts[task.id].values()),
                statuses=dict(counts[task.id]),
            )
            for task in recent
        ]

    def review(self, task_id: int, source_row: int, change: ReviewRequest) -> RecordRow:
        records = self.records
        key = (records.c.task_id == task_id) & (records.c.source_row == source_row)
        with self.engine.begin() as conn:
            data = conn.execute(
                select(
                    records.c.payload, records.c.version, self.catalogs.c.payload.label("catalog")
                )
                .select_from(records.join(self.tasks).join(self.catalogs))
                .where(key)
            ).first()
            if not data:
                raise LookupError
            if data.version != change.version:
                raise Conflict
            updated = revise(
                RecordRow.model_validate(data.payload), change, Catalog.model_validate(data.catalog)
            )
            # 写入时再次比较版本，避免两个标签页丢失彼此的复核记录
            result = conn.execute(
                records.update()
                .where(key, records.c.version == change.version)
                .values(payload=payload(updated), version=change.version + 1)
            )
            if not result.rowcount:
                raise Conflict
            return updated
