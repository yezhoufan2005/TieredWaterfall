"""批量模型建议：后台线程逐行调用，实时更新进度，可取消，受预算开关约束

每行完成后立即写库，进程中断后已完成的建议保留，重新发起时跳过仍有效的建议
"""

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from .assist import Skip, suggest
from .domain import Catalog, RecordRow
from .llm import ChatClient, ModelConfig, Reply, ServiceError
from .store import RunState, Store
from .suggestions import ModelSettings, Suggestion


def start_of_day() -> datetime:
    # 单日预算按本机时区的自然日计算
    return datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)


def current(suggestion: Suggestion | None, row: RecordRow) -> bool:
    """建议仍针对该行当前的复核次数和术语，且未失败"""
    return (
        suggestion is not None
        and not suggestion.error
        and suggestion.basis.version == len(row.history)
        and suggestion.basis.term == row.term
    )


def budget_left(store: Store, settings: ModelSettings, task_id: int) -> tuple[int | None, str]:
    """剩余可用 token，未开启预算时为 None"""
    if not settings.budgetEnabled:
        return None, ""
    daily = settings.dailyTokens - store.usage(since=start_of_day())
    task = settings.taskTokens - store.usage(task_id=task_id)
    if daily <= task:
        return daily, "单日预算已用尽"
    return task, "单任务预算已用尽"


class Runner:
    def __init__(
        self,
        store: Store,
        config: ModelConfig | None,
        client: Callable[[ModelConfig], ChatClient] = ChatClient,
    ):
        self.store = store
        self.config = config
        # 测试注入假客户端，不发出真实请求
        self.client = client
        self.lock = threading.Lock()
        self.active: dict[int, threading.Event] = {}

    def start(self, task_id: int, rows: list[int] | None, retry: bool = False) -> RunState:
        """发起批量运行。rows 为空时处理全部待确认和待复核行；retry 时重做已有建议"""
        if self.config is None:
            raise ValueError("未配置模型服务，请在本机 .env 中设置 TW_MODEL_* 三项")
        task = self.store.get_task(task_id)
        if task is None:
            raise LookupError
        settings = self.store.model_settings()
        left, reason = budget_left(self.store, settings, task_id)
        if left is not None and left <= 0:
            raise ValueError(reason)
        wanted = set(rows) if rows is not None else None
        targets = [
            row
            for row in task.rows
            if row.status in ("待确认", "待复核")
            and (wanted is None or row.id in wanted)
            and (retry or not current(task.suggestions.get(row.id), row))
        ]
        with self.lock:
            if task_id in self.active:
                raise ValueError("该任务已有运行中的批次")
            run = self.store.create_run(
                {
                    "taskId": task_id,
                    "status": "运行中",
                    "total": len(targets),
                    "disclosure": settings.disclosure,
                    "model": self.config.model,
                }
            )
            stop = threading.Event()
            self.active[task_id] = stop
        thread = threading.Thread(
            target=self.work,
            args=(run, task.catalog, task.rows, targets, settings, stop),
            daemon=True,
        )
        thread.start()
        return run

    def cancel(self, task_id: int) -> None:
        with self.lock:
            stop = self.active.get(task_id)
        if stop:
            stop.set()

    def is_active(self, task_id: int) -> bool:
        with self.lock:
            return task_id in self.active

    def work(
        self,
        run: RunState,
        catalog: Catalog,
        rows: list[RecordRow],
        targets: list[RecordRow],
        settings: ModelSettings,
        stop: threading.Event,
    ) -> None:
        try:
            client = self.client(self.config)
            progress = threading.Lock()

            def one(row: RecordRow) -> None:
                if stop.is_set():
                    return
                left, reason = budget_left(self.store, settings, run.taskId)
                if left is not None and left <= 0:
                    with progress:
                        run.status, run.message = "预算用尽", reason
                    stop.set()
                    return
                calls = []

                def call(system: str, user: str, thinking_disabled: bool = False) -> Reply:
                    reply = client.complete(system, user, thinking_disabled=thinking_disabled)
                    calls.append(
                        {
                            "system": system,
                            "user": user,
                            "reply": reply.content,
                            "model": reply.model,
                            "latencyMs": reply.latency_ms,
                            "promptTokens": reply.prompt_tokens,
                            "completionTokens": reply.completion_tokens,
                            "cachedPromptTokens": reply.cached_prompt_tokens,
                        }
                    )
                    return reply

                try:
                    result = suggest(row, catalog, rows, settings, call)
                except Skip as skip:
                    with progress:
                        run.skipped += 1
                        # 批次已因其他行中断或预算用尽时保留原停止原因
                        if run.status == "运行中":
                            run.message = str(skip)
                    return
                except ServiceError as error:
                    # 断网、鉴权失败等与字段无关，停止整批，该行不记建议，重新发起时继续处理
                    with progress:
                        if run.status == "运行中":
                            run.status, run.message = "已中断", f"{error}，已停止批次"
                    stop.set()
                    return
                finally:
                    for record in calls:
                        self.store.log_call(
                            run.id,
                            run.taskId,
                            row.id,
                            record["promptTokens"] + record["completionTokens"],
                            record,
                        )
                self.store.save_suggestion(run.taskId, row.id, result)
                with progress:
                    run.done += 1
                    run.failed += bool(result.error)
                    run.tokens += result.tokens
                    self.store.save_run(run)

            with ThreadPoolExecutor(max_workers=settings.concurrency) as pool:
                list(pool.map(one, targets))
            if run.status == "运行中":
                run.status = "已取消" if stop.is_set() else "已完成"
        except Exception as error:  # noqa: BLE001 后台线程须记录失败，不能静默退出
            run.status, run.message = "已中断", f"批量运行异常：{type(error).__name__}"
        finally:
            # 无论成功还是异常都要保存状态并释放占用，否则任务一直显示运行中
            try:
                self.store.save_run(run)
            finally:
                with self.lock:
                    self.active.pop(run.taskId, None)
