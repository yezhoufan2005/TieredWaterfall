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


def export_excel(rows: list[RecordRow], version: str) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "字段核对结果"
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
    for column in sheet.columns:
        # 以等号开头的元数据也必须作为文本导出
        for cell in column:
            if isinstance(cell.value, str):
                cell.data_type = "s"
        sheet.column_dimensions[column[0].column_letter].width = min(
            52, max(14, max(len(str(c.value or "")) for c in column) * 2 + 2)
        )
    sheet.auto_filter.ref = sheet.dimensions
    output = BytesIO()
    book.save(output)
    return output.getvalue()
