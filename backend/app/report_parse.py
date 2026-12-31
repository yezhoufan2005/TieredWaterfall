"""报告文档后台解析任务的执行器：并发限制、超时、重试与中断提示

原文件内容只在内存中保留到解析成功；失败或超时的任务保留内容以便重试，
进程退出后由存储层把未完成任务标记为已中断
"""

import threading
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from datetime import UTC, datetime

from .documents import (
    DocumentKind,
    OcrEngine,
    ParseJob,
    ReportDocument,
    VisionEngine,
    parse_document,
)
from .store import Conflict, Store
from .vision import vision_for

# 失败或中断任务的原文件用于重试，按最近保留数量和总字节上限淘汰最旧的记录
MAX_RETAINED_JOBS = 20
MAX_RETAINED_BYTES = 128 * 1024 * 1024


def parse_with_timeout(
    filename: str,
    content: bytes,
    kind: DocumentKind,
    ocr: OcrEngine | None,
    vision: VisionEngine | None,
    timeout: int,
) -> ReportDocument:
    """同步上传解析同样受超时约束，超时返回解析失败文档而不是阻塞请求"""
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="parse-sync")
    future = executor.submit(parse_document, filename, content, ocr, vision)
    try:
        return future.result(timeout=timeout)
    except FutureTimeoutError:
        future.cancel()
        document = ReportDocument(
            filename=filename, kind=kind, status="解析失败", method="解析超时"
        )
        document.issues.append(f"解析超时（超过 {timeout} 秒），可重试或重新上传")
        document.createdAt = datetime.now(UTC)
        return document
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


class ParseQueue:
    def __init__(
        self,
        store: Store,
        ocr: OcrEngine | None = None,
        vision: VisionEngine | None = None,
        max_workers: int = 2,
        timeout_seconds: int = 120,
    ):
        self.store = store
        self.ocr = ocr
        self.vision = vision
        self.timeout_seconds = timeout_seconds
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="parse")
        # 限制同时进入“解析中”的任务数，其余保持“排队中”
        self._slots = threading.Semaphore(max_workers)
        self._closed = False
        # 仅保存尚未成功解析或可重试的原文件，成功或进程退出后清除
        self._contents: dict[int, bytes] = {}
        self._lock = threading.Lock()

    def _remember(self, job_id: int, content: bytes) -> None:
        self._contents.pop(job_id, None)
        self._contents[job_id] = content
        while len(self._contents) > 1 and (
            len(self._contents) > MAX_RETAINED_JOBS
            or sum(len(item) for item in self._contents.values()) > MAX_RETAINED_BYTES
        ):
            oldest = next(iter(self._contents))
            if oldest == job_id:
                break
            self._contents.pop(oldest, None)

    def submit(self, job: ParseJob, content: bytes) -> ParseJob:
        with self._lock:
            self._remember(job.id, content)
        self._schedule(job.id, job.filename, content, job.timeoutSeconds or self.timeout_seconds)
        return self.store.get_parse_job(job.id) or job

    def retry(
        self,
        job_id: int,
        content: bytes | None = None,
        filename: str | None = None,
        kind: DocumentKind | None = None,
    ) -> ParseJob:
        job = self.store.get_parse_job(job_id)
        if job is None:
            raise LookupError
        if job.status not in {"失败", "已中断"}:
            raise Conflict("仅失败或已中断的解析任务可重试")
        if content is None:
            with self._lock:
                content = self._contents.get(job_id)
        if content is None:
            raise Conflict("原文件未保留，请重新上传")
        if filename:
            job = (
                self.store.update_parse_job(
                    job_id,
                    expected=job.status,
                    expected_attempts=job.attempts,
                    filename=filename,
                    kind=kind or job.kind,
                )
                or job
            )
        with self._lock:
            self._remember(job_id, content)
        scheduled = self._schedule(
            job.id, job.filename, content, job.timeoutSeconds or self.timeout_seconds
        )
        if not scheduled:
            raise Conflict("解析任务状态已变化，请刷新后重试")
        return self.store.get_parse_job(job_id) or job

    def shutdown(self) -> None:
        self._closed = True
        self._executor.shutdown(wait=False, cancel_futures=True)
        with self._lock:
            self._contents.clear()

    def _schedule(self, job_id: int, filename: str, content: bytes, timeout: int) -> bool:
        if self._closed:
            return False
        current = self.store.get_parse_job(job_id)
        if current is None:
            return False
        job = self.store.update_parse_job(
            job_id,
            expected=current.status,
            expected_attempts=current.attempts,
            status="排队中",
            attempts=current.attempts + 1,
            message="",
            issues=[],
            documentId=None,
            documentStatus=None,
            retryable=False,
            startedAt=None,
            finishedAt=None,
            durationMs=None,
        )
        if job is None:
            return False
        thread = threading.Thread(
            target=self._run,
            args=(job_id, filename, content, timeout, job.attempts),
            daemon=True,
        )
        thread.start()
        return True

    def _acquire_slot(self) -> bool:
        while not self._closed:
            if self._slots.acquire(timeout=0.1):
                return True
        return False

    def _run(self, job_id: int, filename: str, content: bytes, timeout: int, attempt: int) -> None:
        if not self._acquire_slot():
            return
        try:
            self._parse(job_id, filename, content, timeout, attempt)
        finally:
            self._slots.release()

    def _parse(
        self, job_id: int, filename: str, content: bytes, timeout: int, attempt: int
    ) -> None:
        started = datetime.now(UTC)
        current = self.store.update_parse_job(
            job_id,
            expected="排队中",
            expected_attempts=attempt,
            status="解析中",
            startedAt=started,
        )
        if current is None:
            return
        try:
            future = self._executor.submit(
                parse_document,
                filename,
                content,
                self.ocr,
                vision_for(self.store, current.reportId, self.vision),
            )
        except RuntimeError:
            # 执行器已关闭（服务停止中），任务不能停在“解析中”，标记为可重试的失败
            self._fail(job_id, attempt, "解析执行器已停止，重启后重试或重新上传", started)
            return
        try:
            document = future.result(timeout=timeout)
        except FutureTimeoutError:
            future.cancel()
            self._fail(
                job_id,
                attempt,
                f"解析超时（超过 {timeout} 秒），可重试或重新上传",
                started,
            )
            return
        except Exception as exc:  # noqa: BLE001
            self._fail(job_id, attempt, f"解析失败：{exc}", started)
            return
        if not self._active(job_id, attempt):
            return
        if document.status == "解析失败":
            self._fail(job_id, attempt, "；".join(document.issues) or "解析失败", started)
            return
        try:
            _, saved = self.store.add_report_document(current.reportId, document)
        except LookupError:
            with self._lock:
                self._contents.pop(job_id, None)
            self._fail(job_id, attempt, "报告不存在，解析结果未保存", started)
            return
        except Exception as exc:  # noqa: BLE001
            self._fail(job_id, attempt, f"解析结果保存失败：{exc}", started)
            return
        finished = datetime.now(UTC)
        updated = self.store.update_parse_job(
            job_id,
            expected="解析中",
            expected_attempts=attempt,
            status="已完成",
            documentId=saved.id,
            documentStatus=saved.status,
            issues=saved.issues,
            message="",
            retryable=False,
            finishedAt=finished,
            durationMs=int((finished - started).total_seconds() * 1000),
        )
        if updated is None:
            # 任务状态被取消或重启改动，不丢弃原文件以便重新提交
            return
        with self._lock:
            self._contents.pop(job_id, None)

    def _active(self, job_id: int, attempt: int) -> bool:
        job = self.store.get_parse_job(job_id)
        return bool(job and job.status == "解析中" and job.attempts == attempt)

    def _fail(self, job_id: int, attempt: int, message: str, started: datetime) -> None:
        if not self._active(job_id, attempt):
            return
        finished = datetime.now(UTC)
        self.store.update_parse_job(
            job_id,
            expected="解析中",
            expected_attempts=attempt,
            status="失败",
            message=message,
            retryable=True,
            finishedAt=finished,
            durationMs=int((finished - started).total_seconds() * 1000),
        )
