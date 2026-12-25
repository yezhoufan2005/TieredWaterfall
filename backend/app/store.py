"""本机 SQLite 存储：任务、目录快照、逐行记录、模型设置、运行与建议、项目扩展规则

启动时执行 Alembic 迁移。每行以版本号做乐观并发控制，版本不符时拒绝写入，
复核历史随行保存，模型建议按行另表保存，进程重启后可恢复
"""

import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from alembic import command
from alembic.config import Config
from pydantic import BaseModel
from sqlalchemy import MetaData, create_engine, func, select
from sqlalchemy.dialects.sqlite import insert

from .catalog import classify
from .domain import (
    Candidate,
    Catalog,
    Metadata,
    ProjectRule,
    RecordRow,
    ReviewRequest,
    revise,
    term_key,
)
from .suggestions import ModelSettings, Suggestion


class Task(BaseModel):
    id: int
    name: str
    catalog: Catalog
    rows: list[RecordRow]
    # 键为来源序号。建议的 basis 与行的复核次数和术语不一致时已失效
    suggestions: dict[int, Suggestion] = {}


class RunState(BaseModel):
    id: int
    taskId: int
    createdAt: datetime
    status: Literal["运行中", "已完成", "已取消", "已中断", "预算用尽"]
    total: int
    done: int = 0
    failed: int = 0
    skipped: int = 0
    tokens: int = 0
    message: str = ""
    disclosure: str
    model: str


class CallRecord(BaseModel):
    """一次模型调用的留存记录，回看时直接读取，不重新调用模型"""

    runId: int
    createdAt: datetime
    tokens: int
    model: str
    latencyMs: int
    system: str
    user: str
    reply: str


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
        # 批量运行在后台线程写库，等待锁而不是立即报错
        self.engine = create_engine(f"sqlite:///{path}", connect_args={"timeout": 30})
        config = Config()
        config.set_main_option("script_location", str(Path(__file__).parents[1] / "migrations"))
        with self.engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        metadata = MetaData()
        names = ["catalogs", "tasks", "records", "settings", "model_runs", "model_calls"]
        metadata.reflect(bind=self.engine, only=[*names, "suggestions", "project_rules"])
        self.catalogs, self.tasks, self.records, self.settings_table, self.runs, self.calls = (
            metadata.tables[name] for name in names
        )
        self.suggestion_table = metadata.tables["suggestions"]
        self.rule_table = metadata.tables["project_rules"]
        # 上次进程退出时仍在运行的批次无法继续，标记为中断，可从界面重新发起
        with self.engine.begin() as conn:
            for run_id, payload in conn.execute(
                select(self.runs.c.id, self.runs.c.payload).where(self.runs.c.status == "运行中")
            ):
                conn.execute(
                    self.runs.update()
                    .where(self.runs.c.id == run_id)
                    .values(status="已中断", payload={**payload, "status": "已中断"})
                )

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
            suggestions = dict(
                conn.execute(
                    select(
                        self.suggestion_table.c.source_row, self.suggestion_table.c.payload
                    ).where(self.suggestion_table.c.task_id == task["id"])
                ).all()
            )
            return Task(**task, rows=rows, suggestions=suggestions)

    def add_rule(self, rule: dict) -> ProjectRule:
        """写入一条人工批准的项目规则。同一术语已有生效规则时拒绝，须先停用旧规则"""
        table, key = self.rule_table, term_key(rule["term"])
        with self.engine.begin() as conn:
            active = conn.scalar(
                select(table.c.id).where(
                    table.c.term_key == key,
                    table.c.demo == rule["demo"],
                    table.c.disabled_at.is_(None),
                )
            )
            if active:
                raise Conflict(f"该术语已有生效的项目规则 #{active}，请先停用")
            now = datetime.now(UTC)
            rule_id = conn.execute(
                table.insert().values(term_key=key, demo=rule["demo"], approved_at=now, payload={})
            ).inserted_primary_key[0]
            saved = ProjectRule(id=rule_id, approvedAt=now, **rule)
            conn.execute(
                table.update()
                .where(table.c.id == rule_id)
                .values(payload=saved.model_dump(mode="json"))
            )
        return saved

    def rules(self, demo: bool) -> list[ProjectRule]:
        with self.engine.connect() as conn:
            payloads = conn.scalars(
                select(self.rule_table.c.payload)
                .where(self.rule_table.c.demo == demo)
                .order_by(self.rule_table.c.id.desc())
            ).all()
        return [ProjectRule.model_validate(p) for p in payloads]

    def active_rules(self, demo: bool) -> tuple[list[ProjectRule], int]:
        """生效规则和规则库修订号。每次批准或停用修订号加一，任务快照据此标注版本"""
        rules = self.rules(demo)
        revision = len(rules) + sum(r.disabledAt is not None for r in rules)
        return [r for r in rules if r.disabledAt is None], revision

    def disable_rule(self, rule_id: int, by: str, reason: str) -> ProjectRule:
        table = self.rule_table
        with self.engine.begin() as conn:
            payload = conn.scalar(select(table.c.payload).where(table.c.id == rule_id))
            if payload is None:
                raise LookupError
            rule = ProjectRule.model_validate(payload)
            if rule.disabledAt:
                raise Conflict("该规则已停用")
            now = datetime.now(UTC)
            rule = rule.model_copy(
                update={"disabledAt": now, "disabledBy": by, "disabledReason": reason}
            )
            conn.execute(
                table.update()
                .where(table.c.id == rule_id, table.c.disabled_at.is_(None))
                .values(disabled_at=now, payload=rule.model_dump(mode="json"))
            )
        return rule

    def calls_for(self, task_id: int, source_row: int) -> list[CallRecord]:
        calls = self.calls
        with self.engine.connect() as conn:
            found = conn.execute(
                select(calls.c.run_id, calls.c.created_at, calls.c.tokens, calls.c.payload)
                .where(calls.c.task_id == task_id, calls.c.source_row == source_row)
                .order_by(calls.c.id)
            ).all()
        return [
            CallRecord(
                runId=c.run_id,
                createdAt=c.created_at.replace(tzinfo=UTC),
                tokens=c.tokens,
                model=c.payload.get("model", ""),
                latencyMs=c.payload.get("latencyMs", 0),
                system=c.payload.get("system", ""),
                user=c.payload.get("user", ""),
                reply=c.payload.get("reply", ""),
            )
            for c in found
        ]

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

    def review(
        self,
        task_id: int,
        source_row: int,
        change: ReviewRequest,
        proposed: Candidate | None = None,
        adopted: str = "",
    ) -> RecordRow:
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
                RecordRow.model_validate(data.payload),
                change,
                Catalog.model_validate(data.catalog),
                proposed,
                adopted,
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

    def model_settings(self) -> ModelSettings:
        with self.engine.connect() as conn:
            value = conn.scalar(
                select(self.settings_table.c.value).where(self.settings_table.c.key == "model")
            )
        return ModelSettings.model_validate(value or {})

    def save_settings(self, settings: ModelSettings) -> ModelSettings:
        with self.engine.begin() as conn:
            conn.execute(
                insert(self.settings_table)
                .values(key="model", value=settings.model_dump())
                .on_conflict_do_update(
                    index_elements=["key"], set_={"value": settings.model_dump()}
                )
            )
        return settings

    def save_suggestion(self, task_id: int, source_row: int, suggestion: Suggestion) -> None:
        value = suggestion.model_dump(mode="json")
        with self.engine.begin() as conn:
            conn.execute(
                insert(self.suggestion_table)
                .values(task_id=task_id, source_row=source_row, payload=value)
                .on_conflict_do_update(
                    index_elements=["task_id", "source_row"], set_={"payload": value}
                )
            )

    def log_call(self, run_id: int, task_id: int, source_row: int, tokens: int, record: dict):
        with self.engine.begin() as conn:
            conn.execute(
                self.calls.insert().values(
                    run_id=run_id,
                    task_id=task_id,
                    source_row=source_row,
                    created_at=datetime.now(UTC),
                    tokens=tokens,
                    payload=record,
                )
            )

    def usage(self, task_id: int | None = None, since: datetime | None = None) -> int:
        query = select(func.coalesce(func.sum(self.calls.c.tokens), 0))
        if task_id is not None:
            query = query.where(self.calls.c.task_id == task_id)
        if since is not None:
            query = query.where(self.calls.c.created_at >= since.astimezone(UTC))
        with self.engine.connect() as conn:
            return conn.scalar(query)

    def create_run(self, state: dict) -> RunState:
        now = datetime.now(UTC)
        with self.engine.begin() as conn:
            run_id = conn.execute(
                self.runs.insert().values(
                    task_id=state["taskId"], created_at=now, status=state["status"], payload={}
                )
            ).inserted_primary_key[0]
        run = RunState(id=run_id, createdAt=now, **state)
        self.save_run(run)
        return run

    def save_run(self, run: RunState) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                self.runs.update()
                .where(self.runs.c.id == run.id)
                .values(status=run.status, payload=run.model_dump(mode="json"))
            )

    def latest_run(self, task_id: int) -> RunState | None:
        with self.engine.connect() as conn:
            payload = conn.scalar(
                select(self.runs.c.payload)
                .where(self.runs.c.task_id == task_id)
                .order_by(self.runs.c.id.desc())
                .limit(1)
            )
        return RunState.model_validate(payload) if payload else None
