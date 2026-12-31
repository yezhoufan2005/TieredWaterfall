"""本机 SQLite 存储：任务、目录快照、逐行记录、模型设置、运行与建议、项目扩展规则

启动时执行 Alembic 迁移。每行以版本号做乐观并发控制，版本不符时拒绝写入，
复核历史随行保存，模型建议按行另表保存，进程重启后可恢复
"""

import hashlib
import json
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from alembic import command
from alembic.config import Config
from pydantic import BaseModel
from sqlalchemy import MetaData, create_engine, func, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import IntegrityError

from .catalog import classify
from .documents import DocumentKind, ParseJob, ReportDocument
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
from .report_assist import ReportCallRecord, ReportSuggestion
from .report_templates import find_template, template_hints
from .reporting import (
    Report,
    ReportMetadata,
    ReportReview,
    ReportReviewRequest,
    ReportRule,
    ReportRuleDisableRequest,
    ReportRuleRequest,
    ReportSummary,
    ReportTemplate,
    apply_review,
    conclude,
    make_review,
    report_fingerprint,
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
        metadata.reflect(
            bind=self.engine,
            only=[
                *names,
                "suggestions",
                "project_rules",
                "reports",
                "report_rules",
                "report_documents",
                "report_suggestions",
                "report_model_calls",
                "report_parse_jobs",
            ],
        )
        self.catalogs, self.tasks, self.records, self.settings_table, self.runs, self.calls = (
            metadata.tables[name] for name in names
        )
        self.suggestion_table = metadata.tables["suggestions"]
        self.rule_table = metadata.tables["project_rules"]
        self.reports = metadata.tables["reports"]
        self.report_rule_table = metadata.tables["report_rules"]
        self.report_document_table = metadata.tables["report_documents"]
        self.report_suggestion_table = metadata.tables["report_suggestions"]
        self.report_call_table = metadata.tables["report_model_calls"]
        self.report_parse_job_table = metadata.tables["report_parse_jobs"]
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
            # 后台解析原文件只在内存，进程退出后无法继续；明确标记中断并提示重新上传
            now = datetime.now(UTC)
            for job_id, payload in conn.execute(
                select(
                    self.report_parse_job_table.c.id, self.report_parse_job_table.c.payload
                ).where(self.report_parse_job_table.c.status.in_(("排队中", "解析中")))
            ):
                job = ParseJob.model_validate(payload)
                job = job.model_copy(
                    update={
                        "status": "已中断",
                        "message": "服务重启，解析任务已中断，请重新上传文件",
                        "retryable": False,
                        "finishedAt": now,
                    }
                )
                conn.execute(
                    self.report_parse_job_table.update()
                    .where(self.report_parse_job_table.c.id == job_id)
                    .values(status="已中断", payload=job.model_dump(mode="json"))
                )

    def create_task(self, name: str, fields: list[Metadata], catalog: Catalog) -> Task:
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

    def delete_task(self, task_id: int) -> None:
        """删除字段任务及其行记录、建议和模型运行记录；被报告任务引用时拒绝删除"""
        with self.engine.begin() as conn:
            exists = conn.scalar(select(self.tasks.c.id).where(self.tasks.c.id == task_id))
            if exists is None:
                raise LookupError("任务不存在")
            referenced = conn.scalar(
                select(func.count())
                .select_from(self.reports)
                .where(self.reports.c.task_id == task_id)
            )
            if referenced:
                raise Conflict("该字段任务已被报告任务引用，无法删除")
            run_ids = list(
                conn.scalars(select(self.runs.c.id).where(self.runs.c.task_id == task_id))
            )
            if run_ids:
                conn.execute(self.calls.delete().where(self.calls.c.run_id.in_(run_ids)))
                conn.execute(self.runs.delete().where(self.runs.c.id.in_(run_ids)))
            conn.execute(self.calls.delete().where(self.calls.c.task_id == task_id))
            conn.execute(
                self.suggestion_table.delete().where(self.suggestion_table.c.task_id == task_id)
            )
            conn.execute(self.records.delete().where(self.records.c.task_id == task_id))
            conn.execute(self.tasks.delete().where(self.tasks.c.id == task_id))

    def delete_report(self, report_id: int) -> None:
        """删除报告任务及其文档、建议、模型调用和解析任务记录"""
        with self.engine.begin() as conn:
            exists = conn.scalar(select(self.reports.c.id).where(self.reports.c.id == report_id))
            if exists is None:
                raise LookupError("报告不存在")
            for table in (
                self.report_document_table,
                self.report_suggestion_table,
                self.report_call_table,
                self.report_parse_job_table,
            ):
                conn.execute(table.delete().where(table.c.report_id == report_id))
            conn.execute(self.reports.delete().where(self.reports.c.id == report_id))

    def get_task(self, task_id: int) -> Task | None:
        query = (
            select(self.tasks.c.id, self.tasks.c.name, self.catalogs.c.payload.label("catalog"))
            .join(self.catalogs)
            .where(self.tasks.c.id == task_id)
        )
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

    def create_report(
        self,
        name: str,
        metadata: ReportMetadata,
        task_id: int,
        demo: bool,
        template_id: str | None = None,
    ) -> Report:
        """创建报告任务。冻结当前生效的报告级项目规则和报告类型模板，结论实时推导"""
        task = self.get_task(task_id)
        if task is None:
            raise LookupError("字段任务不存在")
        template = find_template(template_id, metadata.reportType)
        if template_id is not None and template is None:
            raise ValueError("报告类型模板不存在")
        rules, revision = self.active_report_rules(demo)
        now = datetime.now(UTC)
        payload = {
            "metadata": metadata.model_dump(mode="json"),
            "history": [],
            "rulesVersion": f"report-v1+r{revision}",
            "rules": [rule.model_dump(mode="json") for rule in rules],
            "template": template.model_dump(mode="json") if template else None,
        }
        with self.engine.begin() as conn:
            report_id = conn.execute(
                self.reports.insert().values(
                    name=name,
                    task_id=task_id,
                    demo=demo,
                    created_at=now,
                    version=0,
                    payload=payload,
                )
            ).inserted_primary_key[0]
        return self._require_report(report_id)

    def _documents(self, report_id: int, conn=None) -> list[ReportDocument]:
        table = self.report_document_table
        query = select(table.c.payload).where(table.c.report_id == report_id).order_by(table.c.id)
        if conn is not None:
            payloads = conn.scalars(query).all()
        else:
            with self.engine.connect() as own:
                payloads = own.scalars(query).all()
        return [ReportDocument.model_validate(payload) for payload in payloads]

    def _parse_jobs(self, report_id: int, conn=None) -> list[ParseJob]:
        table = self.report_parse_job_table
        query = (
            select(table.c.payload)
            .where(table.c.report_id == report_id)
            .order_by(table.c.id.desc())
            .limit(20)
        )
        if conn is not None:
            payloads = conn.scalars(query).all()
        else:
            with self.engine.connect() as own:
                payloads = own.scalars(query).all()
        return [ParseJob.model_validate(payload) for payload in payloads]

    def _report_from_row(self, row, task: Task, documents=(), parse_jobs=()) -> Report:
        metadata = ReportMetadata.model_validate(row.payload.get("metadata", {}))
        history = [ReportReview.model_validate(item) for item in row.payload.get("history", [])]
        rules = [ReportRule.model_validate(item) for item in row.payload.get("rules", [])]
        documents = list(documents)
        auto = conclude(metadata, task.rows, task.id, rules, documents)
        fingerprint = report_fingerprint(metadata, task.rows, documents)
        conclusion = apply_review(auto, history, fingerprint)
        raw_template = row.payload.get("template")
        template = ReportTemplate.model_validate(raw_template) if raw_template else None
        hints = template_hints(template, metadata, documents) if template else []
        return Report(
            id=row.id,
            name=row.name,
            metadata=metadata,
            taskId=task.id,
            catalogVersion=task.catalog.version,
            rulesVersion=row.payload.get("rulesVersion", "report-v1"),
            rules=rules,
            demo=bool(row.demo),
            version=row.version,
            createdAt=row.created_at.replace(tzinfo=UTC) if row.created_at else datetime.now(UTC),
            conclusion=conclusion,
            history=history,
            documents=documents,
            parseJobs=list(parse_jobs),
            template=template,
            templateHints=hints,
        )

    def _require_report(self, report_id: int) -> Report:
        """写操作后重新读取报告；并发删除时显式报不存在，避免把 None 返回给接口层"""
        report = self.get_report(report_id)
        if report is None:
            raise LookupError("报告不存在")
        return report

    def get_report(self, report_id: int) -> Report | None:
        # 报告行、文档和解析任务在同一个读事务中取，避免任务刚完成时读到旧版本号
        with self.engine.connect() as conn:
            row = (
                conn.execute(
                    select(
                        self.reports.c.id,
                        self.reports.c.name,
                        self.reports.c.task_id,
                        self.reports.c.demo,
                        self.reports.c.created_at,
                        self.reports.c.version,
                        self.reports.c.payload,
                    ).where(self.reports.c.id == report_id)
                )
                .mappings()
                .first()
            )
            if not row:
                return None
            documents = self._documents(row.id, conn)
            parse_jobs = self._parse_jobs(row.id, conn)
        task = self.get_task(row.task_id)
        if task is None:
            return None
        return self._report_from_row(row, task, documents, parse_jobs)

    def list_reports(self, limit: int) -> list[ReportSummary]:
        with self.engine.connect() as conn:
            rows = (
                conn.execute(
                    select(
                        self.reports.c.id,
                        self.reports.c.name,
                        self.reports.c.task_id,
                        self.reports.c.demo,
                        self.reports.c.created_at,
                        self.reports.c.version,
                        self.reports.c.payload,
                    )
                    .order_by(self.reports.c.id.desc())
                    .limit(limit)
                )
                .mappings()
                .all()
            )
        summaries = []
        for row in rows:
            task = self.get_task(row.task_id)
            if task is None:
                continue
            report = self._report_from_row(
                row, task, self._documents(row.id), self._parse_jobs(row.id)
            )
            summaries.append(
                ReportSummary(
                    id=report.id,
                    name=report.name,
                    reportType=report.metadata.reportType,
                    taskId=report.taskId,
                    catalogVersion=report.catalogVersion,
                    demo=report.demo,
                    status=report.conclusion.status,
                    grade=report.conclusion.grade,
                    gradeLevel=report.conclusion.gradeLevel,
                    path=report.conclusion.path,
                    version=report.version,
                    pendingRows=sum(1 for row in task.rows if row.status in {"待确认", "待复核"}),
                    createdAt=report.createdAt,
                )
            )
        return summaries

    def update_report_metadata(
        self, report_id: int, version: int, metadata: ReportMetadata
    ) -> Report:
        """更新报告上下文或场景信息，重新推导结论并使旧复核失效"""
        with self.engine.begin() as conn:
            row = (
                conn.execute(
                    select(
                        self.reports.c.version,
                        self.reports.c.payload,
                    ).where(self.reports.c.id == report_id)
                )
                .mappings()
                .first()
            )
            if not row:
                raise LookupError
            if row.version != version:
                raise Conflict
            payload = {
                **row.payload,
                "metadata": metadata.model_dump(mode="json"),
            }
            result = conn.execute(
                self.reports.update()
                .where(self.reports.c.id == report_id, self.reports.c.version == version)
                .values(version=version + 1, payload=payload)
            )
            if not result.rowcount:
                raise Conflict
        return self._require_report(report_id)

    def review_report(self, report_id: int, request: ReportReviewRequest) -> Report:
        with self.engine.begin() as conn:
            row = (
                conn.execute(
                    select(
                        self.reports.c.task_id,
                        self.reports.c.version,
                        self.reports.c.payload,
                    ).where(self.reports.c.id == report_id)
                )
                .mappings()
                .first()
            )
            if not row:
                raise LookupError
            if row.version != request.version:
                raise Conflict
            task = self.get_task(row.task_id)
            if task is None:
                raise LookupError
            metadata = ReportMetadata.model_validate(row.payload.get("metadata", {}))
            history = [ReportReview.model_validate(item) for item in row.payload.get("history", [])]
            rules = [ReportRule.model_validate(item) for item in row.payload.get("rules", [])]
            documents = self._documents(report_id, conn)
            auto = conclude(metadata, task.rows, task.id, rules, documents)
            fingerprint = report_fingerprint(metadata, task.rows, documents)
            current = apply_review(auto, history, fingerprint)
            review = make_review(request, current, fingerprint)
            updated_history = [*history, review]
            # 保留创建时冻结的规则快照和规则版本，复核只追加历史
            updated_payload = {
                **row.payload,
                "metadata": metadata.model_dump(mode="json"),
                "history": [item.model_dump(mode="json") for item in updated_history],
            }
            result = conn.execute(
                self.reports.update()
                .where(self.reports.c.id == report_id, self.reports.c.version == request.version)
                .values(version=request.version + 1, payload=updated_payload)
            )
            if not result.rowcount:
                raise Conflict
        return self._require_report(report_id)

    def create_parse_job(
        self, report_id: int, filename: str, kind: DocumentKind, timeout_seconds: int
    ) -> ParseJob:
        """排队一个后台解析任务，原文件内容由调用方保留在内存"""
        now = datetime.now(UTC)
        job = ParseJob(
            reportId=report_id,
            filename=filename,
            kind=kind,
            status="排队中",
            timeoutSeconds=timeout_seconds,
            createdAt=now,
        )
        with self.engine.begin() as conn:
            exists = conn.scalar(select(self.reports.c.id).where(self.reports.c.id == report_id))
            if not exists:
                raise LookupError
            job_id = conn.execute(
                self.report_parse_job_table.insert().values(
                    report_id=report_id,
                    created_at=now,
                    status="排队中",
                    payload=job.model_dump(mode="json"),
                )
            ).inserted_primary_key[0]
            saved = job.model_copy(update={"id": job_id})
            conn.execute(
                self.report_parse_job_table.update()
                .where(self.report_parse_job_table.c.id == job_id)
                .values(payload=saved.model_dump(mode="json"))
            )
        return saved

    def get_parse_job(self, job_id: int) -> ParseJob | None:
        with self.engine.connect() as conn:
            payload = conn.scalar(
                select(self.report_parse_job_table.c.payload).where(
                    self.report_parse_job_table.c.id == job_id
                )
            )
        return ParseJob.model_validate(payload) if payload else None

    def update_parse_job(
        self,
        job_id: int,
        expected: str | None = None,
        expected_attempts: int | None = None,
        **changes,
    ) -> ParseJob | None:
        """更新后台任务状态。给 expected/expected_attempts 时以条件 UPDATE 原子提交，
        只有当前状态和尝试次数均匹配才写入，避免超时、重试与迟到结果互相覆盖"""
        table = self.report_parse_job_table
        with self.engine.begin() as conn:
            row = (
                conn.execute(select(table.c.status, table.c.payload).where(table.c.id == job_id))
                .mappings()
                .first()
            )
            if not row:
                return None
            current = ParseJob.model_validate(row.payload)
            if expected is not None and row.status != expected:
                return None
            if expected_attempts is not None and current.attempts != expected_attempts:
                return None
            job = current.model_copy(update=changes)
            result = conn.execute(
                table.update()
                .where(
                    table.c.id == job_id,
                    table.c.status == row.status,
                    table.c.payload == row.payload,
                )
                .values(status=job.status, payload=job.model_dump(mode="json"))
            )
            if not result.rowcount:
                return None
        return job

    def add_report_document(
        self, report_id: int, document: ReportDocument
    ) -> tuple[Report, ReportDocument]:
        """保存解析后的报告文档，并推进报告版本以使旧复核失效，返回报告和写入后的文档"""
        with self.engine.begin() as conn:
            row = (
                conn.execute(select(self.reports.c.version).where(self.reports.c.id == report_id))
                .mappings()
                .first()
            )
            if not row:
                raise LookupError
            result = conn.execute(
                self.report_document_table.insert().values(
                    report_id=report_id,
                    filename=document.filename,
                    kind=document.kind,
                    created_at=document.createdAt or datetime.now(UTC),
                    payload={},
                )
            )
            document_id = result.inserted_primary_key[0]
            saved = document.model_copy(update={"id": document_id})
            conn.execute(
                self.report_document_table.update()
                .where(self.report_document_table.c.id == document_id)
                .values(payload=saved.model_dump(mode="json"))
            )
            conn.execute(
                self.reports.update()
                .where(self.reports.c.id == report_id)
                .values(version=self.reports.c.version + 1)
            )
        return self._require_report(report_id), saved

    def report_rules(self, demo: bool) -> list[ReportRule]:
        with self.engine.connect() as conn:
            payloads = conn.scalars(
                select(self.report_rule_table.c.payload)
                .where(self.report_rule_table.c.demo == demo)
                .order_by(self.report_rule_table.c.id.desc())
            ).all()
        return [ReportRule.model_validate(p) for p in payloads]

    def active_report_rules(self, demo: bool) -> tuple[list[ReportRule], int]:
        """生效的报告级项目规则和修订号，创建报告时冻结规则快照"""
        rules = self.report_rules(demo)
        revision = len(rules) + sum(r.disabledAt is not None for r in rules)
        return [r for r in rules if r.disabledAt is None], revision

    def add_report_rule(self, request: ReportRuleRequest) -> ReportRule:
        now = datetime.now(UTC)
        rule = ReportRule(
            id=0,
            name=request.name,
            factor=request.factor,
            match=request.match,
            effect=request.effect,
            reason=request.reason,
            standard=request.standard,
            approver=request.approver,
            approvedAt=now,
            origin=request.origin,
            demo=request.demo,
        )
        for existing in self.report_rules(request.demo):
            if (
                existing.disabledAt is None
                and existing.factor == rule.factor
                and existing.match == rule.match
                and existing.effect == rule.effect
            ):
                raise Conflict("已有相同的生效报告级项目规则，请先停用旧规则")
        try:
            with self.engine.begin() as conn:
                rule_id = conn.execute(
                    self.report_rule_table.insert().values(
                        demo=request.demo,
                        created_at=now,
                        disabled_at=None,
                        payload={},
                    )
                ).inserted_primary_key[0]
                saved = rule.model_copy(update={"id": rule_id})
                conn.execute(
                    self.report_rule_table.update()
                    .where(self.report_rule_table.c.id == rule_id)
                    .values(payload=saved.model_dump(mode="json"))
                )
        except IntegrityError as exc:
            raise Conflict("已有相同的生效报告级项目规则，请先停用旧规则") from exc
        return saved

    def disable_report_rule(self, rule_id: int, request: ReportRuleDisableRequest) -> ReportRule:
        table = self.report_rule_table
        with self.engine.begin() as conn:
            payload = conn.scalar(select(table.c.payload).where(table.c.id == rule_id))
            if payload is None:
                raise LookupError
            rule = ReportRule.model_validate(payload)
            if rule.disabledAt:
                raise Conflict("该规则已停用")
            now = datetime.now(UTC)
            rule = rule.model_copy(
                update={
                    "disabledAt": now,
                    "disabledBy": request.by,
                    "disabledReason": request.reason,
                }
            )
            result = conn.execute(
                table.update()
                .where(table.c.id == rule_id, table.c.disabled_at.is_(None))
                .values(disabled_at=now, payload=rule.model_dump(mode="json"))
            )
            if result.rowcount == 0:
                raise Conflict("该规则已停用")
        return rule

    def add_rule(self, rule: dict) -> ProjectRule:
        """写入一条人工批准的项目规则。同一术语已有生效规则时拒绝，须先停用旧规则"""
        table, key = self.rule_table, term_key(rule["term"])
        try:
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
                    table.insert().values(
                        term_key=key, demo=rule["demo"], approved_at=now, payload={}
                    )
                ).inserted_primary_key[0]
                saved = ProjectRule(id=rule_id, approvedAt=now, **rule)
                conn.execute(
                    table.update()
                    .where(table.c.id == rule_id)
                    .values(payload=saved.model_dump(mode="json"))
                )
        except IntegrityError as exc:
            raise Conflict("该术语已有生效的项目规则，请先停用") from exc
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
            result = conn.execute(
                table.update()
                .where(table.c.id == rule_id, table.c.disabled_at.is_(None))
                .values(disabled_at=now, payload=rule.model_dump(mode="json"))
            )
            if result.rowcount == 0:
                raise Conflict("该规则已停用")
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

    def list_tasks(self, limit: int) -> list[TaskSummary]:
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

    def review_record(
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

    def model_config(self) -> dict | None:
        """本机保存的模型服务配置，未保存过时为 None"""
        with self.engine.connect() as conn:
            value = conn.scalar(
                select(self.settings_table.c.value).where(
                    self.settings_table.c.key == "modelConfig"
                )
            )
        return value or None

    def save_model_config(self, value: dict) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                insert(self.settings_table)
                .values(key="modelConfig", value=value)
                .on_conflict_do_update(index_elements=["key"], set_={"value": value})
            )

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

    def save_report_suggestion(self, report_id: int, suggestion: ReportSuggestion) -> None:
        value = suggestion.model_dump(mode="json")
        with self.engine.begin() as conn:
            conn.execute(
                insert(self.report_suggestion_table)
                .values(report_id=report_id, payload=value)
                .on_conflict_do_update(index_elements=["report_id"], set_={"payload": value})
            )

    def report_suggestion(self, report_id: int) -> ReportSuggestion | None:
        with self.engine.connect() as conn:
            payload = conn.scalar(
                select(self.report_suggestion_table.c.payload).where(
                    self.report_suggestion_table.c.report_id == report_id
                )
            )
        return ReportSuggestion.model_validate(payload) if payload else None

    def log_report_call(self, report_id: int, tokens: int, record: dict) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                self.report_call_table.insert().values(
                    report_id=report_id,
                    created_at=datetime.now(UTC),
                    tokens=tokens,
                    payload=record,
                )
            )

    def report_calls(self, report_id: int) -> Sequence[ReportCallRecord]:
        table = self.report_call_table
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(table.c.id, table.c.created_at, table.c.tokens, table.c.payload)
                .where(table.c.report_id == report_id)
                .order_by(table.c.id.desc())
            ).all()
        return [
            ReportCallRecord(
                reportId=report_id,
                createdAt=row.created_at.replace(tzinfo=UTC),
                tokens=row.tokens,
                model=row.payload.get("model", ""),
                latencyMs=row.payload.get("latencyMs", 0),
                system=row.payload.get("system", ""),
                user=row.payload.get("user", ""),
                reply=row.payload.get("reply", ""),
            )
            for row in rows
        ]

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

    def usage(
        self,
        task_id: int | None = None,
        since: datetime | None = None,
        report_id: int | None = None,
    ) -> int:
        if report_id is not None:
            query = select(func.coalesce(func.sum(self.report_call_table.c.tokens), 0))
            query = query.where(self.report_call_table.c.report_id == report_id)
            if since is not None:
                query = query.where(self.report_call_table.c.created_at >= since.astimezone(UTC))
            with self.engine.connect() as conn:
                return conn.scalar(query)
        query = select(func.coalesce(func.sum(self.calls.c.tokens), 0))
        if task_id is not None:
            query = query.where(self.calls.c.task_id == task_id)
        if since is not None:
            query = query.where(self.calls.c.created_at >= since.astimezone(UTC))
        with self.engine.connect() as conn:
            total = conn.scalar(query)
            if task_id is not None:
                return total
            report_query = select(func.coalesce(func.sum(self.report_call_table.c.tokens), 0))
            if since is not None:
                report_query = report_query.where(
                    self.report_call_table.c.created_at >= since.astimezone(UTC)
                )
            return total + conn.scalar(report_query)

    def create_run(self, state: dict) -> RunState:
        """运行记录一次写入完整 payload，避免中途退出留下无法校验的空记录"""
        now = datetime.now(UTC)
        run = RunState(id=0, createdAt=now, **state)
        payload = run.model_dump(mode="json")
        with self.engine.begin() as conn:
            run_id = conn.execute(
                self.runs.insert().values(
                    task_id=state["taskId"], created_at=now, status=state["status"], payload=payload
                )
            ).inserted_primary_key[0]
        return run.model_copy(update={"id": run_id})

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
