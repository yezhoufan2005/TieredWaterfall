"""路由分组的公共访问器：从应用状态取存储与模型运行器，并统一 404 口径"""

from fastapi import HTTPException, Request

from ..reporting import Report
from ..store import Store, Task


def store(request: Request) -> Store:
    return request.app.state.store


def task_or_404(request: Request, task_id: int) -> Task:
    task = store(request).get_task(task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    return task


def report_or_404(request: Request, report_id: int) -> Report:
    report = store(request).get_report(report_id)
    if report is None:
        raise HTTPException(404, "报告不存在")
    return report


def task_for_report(request: Request, report: Report) -> Task:
    task = store(request).get_task(report.taskId)
    if task is None:
        raise HTTPException(404, "字段任务不存在")
    return task
