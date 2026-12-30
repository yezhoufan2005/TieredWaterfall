"""工作簿读写：从上传的 XLS/XLSX 提取四列字段元数据，把任务结果导出为 XLSX

只读表名、表描述、字段名、字段描述四列，其余列列为不参与判断。预览和导出都在内存中完成，
不保存上传文件
"""

from collections.abc import Iterator, Sequence
from io import BytesIO
from zipfile import ZipFile

import xlrd
from openpyxl import Workbook, load_workbook
from pydantic import BaseModel, ValidationError

from .domain import Metadata, RecordRow

COLUMNS = ("表名", "表描述", "字段名", "字段描述")
MAX_ROWS = 2000
MAX_BYTES = 5 * 1024 * 1024


class Preview(BaseModel):
    fields: list[Metadata]
    ignored: list[str]
    sheet: str


def extract(rows: Iterator[Sequence[object]], sheet: str) -> Preview:
    fields = []
    columns = None
    ignored = []
    for number, cells in enumerate(rows, 1):
        if number > MAX_ROWS + 2 or len(cells) > 128:
            raise ValueError("工作表超过 2,000 条记录或 128 列")
        values = [str(value).strip() if value is not None else "" for value in cells]
        if columns is None:
            if number == 1 and not set(COLUMNS).intersection(values):
                continue
            if any(values.count(name) != 1 for name in COLUMNS):
                raise ValueError(f"第 {number} 行需包含唯一的表名、表描述、字段名、字段描述列")
            columns = [values.index(name) for name in COLUMNS]
            ignored = [value for value in values if value and value not in COLUMNS]
            continue
        if not any(values):
            continue
        table, table_note, code, note = [values[i] if i < len(values) else "" for i in columns]
        try:
            fields.append(
                Metadata(id=number, table=table, tableNote=table_note, code=code, note=note)
            )
        except ValidationError as exc:
            raise ValueError(f"第 {number} 行：表名或字段名为空，或内容超长") from exc
    if not fields or len(fields) > MAX_ROWS:
        raise ValueError("有效字段数应为 1 至 2,000")
    return Preview(fields=fields, ignored=ignored, sheet=sheet)


def preview_excel(content: bytes, suffix: str) -> Preview:
    if suffix == ".xls":
        book = xlrd.open_workbook(file_contents=content, on_demand=True)
        try:
            sheet = book.sheet_by_index(0)
            return extract((sheet.row_values(i) for i in range(sheet.nrows)), sheet.name)
        finally:
            book.release_resources()
    stream = BytesIO(content)
    with ZipFile(stream) as archive:
        if sum(item.file_size for item in archive.infolist()) > 40 * 1024 * 1024:
            raise ValueError("工作簿解压后超过 40 MB")
    workbook = load_workbook(stream, read_only=True, data_only=True, keep_links=False)
    try:
        first = workbook.worksheets[0]
        if (first.max_column or 0) > 128:
            raise ValueError("工作表超过 128 列")
        return extract(first.values, first.title)
    finally:
        workbook.close()


def review_note(row: RecordRow) -> str | None:
    # 复核说明附带采纳的模型和提示版本，区分人工判断与采纳模型建议
    if not row.history:
        return None
    last = row.history[-1]
    return f"{last.reason}（采纳模型建议 · {last.adopted}）" if last.adopted else last.reason


def _fill_field_sheet(sheet, rows: list[RecordRow], version: str) -> None:
    sheet.freeze_panes = "B2"
    sheet.append(
        [
            "来源序号",
            *COLUMNS,
            "初始术语",
            "当前术语",
            "术语依据",
            "分类路径",
            "最低参考级别",
            "规则级别",
            "人工确认级别",
            "状态",
            "待复核原因",
            "分类分级依据",
            "复核说明",
            "目录版本",
            "同名召回词",
            "候选与出处",
        ]
    )
    for row in rows:
        result = row.result
        sheet.append(
            [
                row.id,
                row.table,
                row.tableNote,
                row.code,
                row.note,
                row.original,
                row.term,
                row.termSource,
                result.path if result else None,
                result.grade if result and result.reference else None,
                result.grade if result and not result.reference else None,
                result.grade if result and row.status == "已复核" else None,
                row.status,
                row.reason or None,
                result.source if result else None,
                review_note(row),
                version,
                row.relatedTerm,
                "\n".join(f"{c.path} · {c.grade} 级 · {c.source}" for c in row.candidates),
            ]
        )
    _format_sheet(sheet)


def _format_sheet(sheet) -> None:
    for column in sheet.columns:
        # 以等号开头的元数据也必须作为文本导出
        for cell in column:
            if isinstance(cell.value, str):
                cell.data_type = "s"
        sheet.column_dimensions[column[0].column_letter].width = min(
            52, max(14, max(len(str(c.value or "")) for c in column) * 2 + 2)
        )
    sheet.auto_filter.ref = sheet.dimensions


def export_excel(rows: list[RecordRow], version: str) -> bytes:
    book = Workbook()
    _fill_field_sheet(book.active, rows, version)
    book.active.title = "字段核对结果"
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def export_report_excel(report, rows: list[RecordRow], rule_diff=None, part: str = "all") -> bytes:
    """导出报告级结论、调整依据、规则版本差异和字段级证据，供人工复核与归档

    part 为 all 时含两个工作表，conclusion 或 fields 时只导出对应工作表
    """
    book = Workbook()
    summary = book.active
    if part == "fields":
        summary.title = "字段依据"
        _fill_field_sheet(summary, rows, report.catalogVersion)
        output = BytesIO()
        book.save(output)
        return output.getvalue()
    summary.title = "报告结论"
    summary.append(["报告名称", report.name])
    summary.append(["报告标题", report.metadata.title])
    summary.append(["报告类型", report.metadata.reportType or None])
    summary.append(["编制单位", report.metadata.issuer or None])
    summary.append(["发布日期", report.metadata.issuedAt or None])
    summary.append(["区域", report.metadata.region or None])
    summary.append(["时间范围", report.metadata.period or None])
    summary.append(["用途", report.metadata.purpose or None])
    summary.append(["共享范围", report.metadata.sharingScope])
    summary.append(["发布形式", report.metadata.releaseForm])
    summary.append(["字段任务", report.taskId])
    summary.append(["目录版本", report.catalogVersion])
    summary.append(["规则版本", report.rulesVersion])
    summary.append(
        [
            "报告类型模板",
            f"{report.template.name}（{report.template.version}）" if report.template else None,
        ]
    )
    summary.append([])
    summary.append(["报告分类路径", report.conclusion.path or None])
    summary.append(["报告级别", report.conclusion.grade])
    summary.append(["数据分级", report.conclusion.gradeLevel or None])
    summary.append(["基线路径", report.conclusion.baselinePath or None])
    summary.append(["基线级别", report.conclusion.baselineGrade])
    summary.append(["基线分级", report.conclusion.baselineLevel or None])
    summary.append(["状态", report.conclusion.status])
    summary.append(["多分类路径", "是" if report.conclusion.mixed else "否"])
    summary.append([])
    summary.append(["分类路径清单"])
    for path in report.conclusion.paths:
        summary.append([path])
    summary.append([])
    summary.append(["调整规则", "效果", "调整前级别", "调整后级别", "原因", "标准依据", "冲突细分"])
    for item in report.conclusion.adjustments:
        summary.append(
            [
                f"{item.ruleId} {item.title}",
                item.effect,
                item.fromGrade,
                item.toGrade,
                item.reason,
                item.standard,
                item.conflictKind,
            ]
        )
    summary.append([])
    summary.append(["证据类型", "引用", "标签", "详情", "来源", "级别"])
    for item in report.conclusion.evidence:
        summary.append(
            [item.kind, item.ref, item.label, item.detail, item.source or None, item.grade]
        )
    summary.append([])
    summary.append(["场景画像", "取值", "来源"])
    profile = report.metadata.sceneProfile
    for label, factor in [
        ("覆盖度", profile.coverage),
        ("精度", profile.precision),
        ("规模", profile.scale),
        ("深度", profile.depth),
        ("重要性", profile.importance),
    ]:
        if factor.value:
            summary.append([label, factor.value, factor.source or None])
    summary.append([])
    summary.append(["字段关联", "字段序号", "说明", "来源"])
    for item in report.metadata.associations:
        summary.append(
            [
                item.kind,
                ",".join(str(i) for i in item.rowIds),
                item.description or None,
                item.source or None,
            ]
        )
    summary.append([])
    summary.append(["上下文项", "取值", "来源"])
    for item in report.metadata.context:
        summary.append([item.kind, item.value, item.source or None])
    summary.append([])
    summary.append(["报告规则快照", "命中要素", "命中文本", "效果", "原因", "标准依据", "审批人"])
    for rule in report.rules:
        summary.append(
            [
                f"#{rule.id} {rule.name}",
                rule.factor,
                rule.match,
                rule.effect,
                rule.reason,
                rule.standard or None,
                rule.approver,
            ]
        )
    summary.append([])
    if rule_diff is not None:
        summary.append(["规则版本差异", "预评估不修改报告规则快照、复核历史和版本号"])
        summary.append(["冻结规则版本", rule_diff.diff.frozenVersion])
        summary.append(["当前生效规则版本", rule_diff.diff.currentVersion])
        summary.append(
            [
                "新增规则",
                "；".join(f"#{r.id} {r.name}（{r.effect}）" for r in rule_diff.diff.added) or None,
            ]
        )
        summary.append(
            [
                "停用或变化规则",
                "；".join(f"#{r.id} {r.name}（{r.effect}）" for r in rule_diff.diff.removed)
                or None,
            ]
        )
        summary.append(
            [
                "未变化规则",
                "；".join(f"#{r.id} {r.name}（{r.effect}）" for r in rule_diff.diff.unchanged)
                or None,
            ]
        )
        summary.append(["按当前规则预评估级别", rule_diff.preview.grade])
        summary.append(["按当前规则预评估状态", rule_diff.preview.status])
        summary.append(
            [
                "预评估与当前结论差异",
                f"级别{'变化' if rule_diff.preview.changedGrade else '未变化'}；状态{'变化' if rule_diff.preview.changedStatus else '未变化'}",
            ]
        )
        summary.append(["预评估说明", rule_diff.note])
    summary.append([])
    summary.append(["报告文档", "格式", "状态", "页数", "章节数", "表格数", "解析问题"])
    for document in report.documents:
        summary.append(
            [
                document.filename,
                document.kind.upper(),
                document.status,
                document.pages or None,
                len(document.sections),
                len(document.tables),
                "；".join(document.issues) or None,
            ]
        )
    summary.append([])
    summary.append(["待确认缺口"])
    for gap in report.conclusion.gaps:
        summary.append([gap])
    summary.append([])
    summary.append(["模板缺失项提示", "类型", "说明"])
    for hint in report.templateHints:
        summary.append([hint.label, hint.kind, hint.message])
    summary.append([])
    summary.append(["复核历史", "决定", "路径", "级别", "依据", "复核人", "时间"])
    for item in report.history:
        summary.append(
            [
                "",
                item.decision,
                item.path or None,
                item.grade,
                item.reason,
                item.reviewer,
                item.time.isoformat(),
            ]
        )
    _format_sheet(summary)
    if part != "conclusion":
        fields = book.create_sheet("字段依据")
        _fill_field_sheet(fields, rows, report.catalogVersion)
    output = BytesIO()
    book.save(output)
    return output.getvalue()
