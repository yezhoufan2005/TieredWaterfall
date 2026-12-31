"""报告原文与结构解析：PDF、DOCX、HTML、图像和结构化清单

解析结果保留页码、章节标题、段落地标或行号，供报告工作台定位证据。
不保存上传原文件，只在内存中解析并把结构化结果交给存储层。
扫描件和图片在没有可用 OCR 引擎时返回“需人工补录”，不静默丢弃。
OCR 引擎通过可选回调接入，本模块不依赖具体 OCR 库或模型接口
"""

import csv
import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from html.parser import HTMLParser
from io import BytesIO, StringIO
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .domain import CELL_TEXT

if TYPE_CHECKING:
    from .reporting import Evidence

DocumentKind = Literal["pdf", "docx", "html", "json", "csv", "xlsx", "image"]
DocumentStatus = Literal["已解析", "部分解析", "需人工补录", "解析失败"]
DocumentText = Annotated[str, StringConstraints(max_length=8000, pattern=CELL_TEXT)]

MAX_DOCUMENT_BYTES = 200 * 1024 * 1024
MAX_PDF_PAGES = 300
MAX_SECTIONS = 400
MAX_TABLES = 100
MAX_TABLE_ROWS = 200
MAX_TABLE_COLS = 30
MAX_SECTION_CHARS = 4000
MAX_CELL_CHARS = 500
MAX_ISSUES = 30
SUFFIX_KIND = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".html": "html",
    ".htm": "html",
    ".json": "json",
    ".csv": "csv",
    ".xlsx": "xlsx",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
}


def safe_filename(raw: str | None) -> str:
    """上传文件名只保留路径末段并去掉控制字符，避免写入工作表时触发非法字符错误"""
    name = Path(raw or "未命名").name[:256]
    cleaned = "".join(ch for ch in name if ch >= " " and ch not in "\x7f\ufffe\uffff")
    return cleaned.strip() or "未命名"


class OcrPage(BaseModel):
    """单页或单张图片的 OCR 结果。引擎名称和问题随结果保留，供人工核对"""

    text: str = ""
    engine: str = ""
    issues: list[str] = Field(default_factory=list)


# 可选 OCR 回调：参数为文件名、文件内容和页码（图片为 None），返回识别文本
OcrEngine = Callable[[str, bytes, int | None], OcrPage]


class VisionPage(BaseModel):
    """单张图片的视觉模型描述。只产生待核对证据，不给出分类分级级别"""

    text: str = ""
    engine: str = ""
    issues: list[str] = Field(default_factory=list)
    model: str = ""
    tokens: int = 0
    latencyMs: int = 0


# 可选视觉模型回调：参数为文件名、图片内容和 OCR 提示文本，返回可见内容描述
VisionEngine = Callable[[str, bytes, str], VisionPage]


class DocumentSection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    heading: str = ""
    level: int = 0
    page: int | None = None
    text: DocumentText = ""
    source: str = ""
    # 证据来源：普通文本、OCR 或本地视觉模型描述；严格外发时不发送视觉描述
    origin: Literal["文本", "OCR", "视觉"] = "文本"


class DocumentTable(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    caption: str = ""
    page: int | None = None
    headers: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)
    source: str = ""


class ReportDocument(BaseModel):
    """报告原文的结构化表示。页码、章节、表格和行号用于回到原文定位证据"""

    model_config = ConfigDict(extra="forbid")
    id: int = 0
    filename: str
    kind: DocumentKind
    status: DocumentStatus
    method: str
    pages: int = 0
    sections: list[DocumentSection] = Field(default_factory=list)
    tables: list[DocumentTable] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)
    createdAt: datetime | None = None


ParseJobStatus = Literal["排队中", "解析中", "已完成", "已中断", "失败"]


class ParseJob(BaseModel):
    """后台解析任务。原文件不落库，只保存状态、结果引用和可重试标记"""

    model_config = ConfigDict(extra="forbid")
    id: int = 0
    reportId: int
    filename: str
    kind: DocumentKind
    status: ParseJobStatus
    attempts: int = 0
    documentId: int | None = None
    documentStatus: DocumentStatus | None = None
    message: str = ""
    issues: list[str] = Field(default_factory=list)
    retryable: bool = False
    timeoutSeconds: int | None = None
    createdAt: datetime | None = None
    startedAt: datetime | None = None
    finishedAt: datetime | None = None
    durationMs: int | None = None


def _sanitize(value: str) -> str:
    # 排除 Excel/模型契约不允许的控制字符，保留换行和制表符
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", " ", value)


def _clean(value: object, limit: int = MAX_CELL_CHARS) -> str:
    if value is None:
        return ""
    text = " ".join(_sanitize(str(value)).split())
    return text[:limit]


def _text(value: object, limit: int = MAX_SECTION_CHARS) -> str:
    if value is None:
        return ""
    text = _sanitize(str(value)).strip()
    return text[:limit]


def _add_issue(document: ReportDocument, issue: str) -> None:
    if issue not in document.issues and len(document.issues) < MAX_ISSUES:
        document.issues.append(issue)


def _heading_level(line: str) -> int:
    text = line.strip()
    if not text or len(text) > 80:
        return 0
    if re.match(r"^第[一二三四五六七八九十百0-9]+(?:章|节|篇|部分)", text):
        return 1
    if re.match(r"^[一二三四五六七八九十]+、", text):
        return 2
    numbered = re.match(r"^(\d+(?:\.\d+){0,3})\s+(\S.*)$", text)
    if numbered and not text.endswith(("。", "；", "，")):
        number = numbered.group(1)
        if "." in number or int(number) <= 50:
            return len(number.split("."))
    if text in {"综述", "编写说明", "附录", "目录", "说明"}:
        return 1
    return 0


def _add_section(
    document: ReportDocument,
    heading: str,
    level: int,
    page: int | None,
    text: str,
    source: str,
    *,
    truncated: bool = False,
    origin: Literal["文本", "OCR", "视觉"] = "文本",
) -> None:
    heading = _clean(heading, 300)
    body = _text(text)
    if not heading and not body:
        return
    if len(document.sections) >= MAX_SECTIONS:
        _add_issue(document, f"章节片段超过 {MAX_SECTIONS} 个，已截断")
        return
    if len(body) >= MAX_SECTION_CHARS:
        truncated = True
    if truncated:
        _add_issue(document, f"部分章节正文超过 {MAX_SECTION_CHARS} 字，已截断")
    document.sections.append(
        DocumentSection(
            id=f"s{len(document.sections) + 1}",
            heading=heading,
            level=level,
            page=page,
            text=body,
            source=source,
            origin=origin,
        )
    )


def _normalize_rows(rows: list[list[object]]) -> tuple[list[str], list[list[str]]]:
    cleaned = [[_clean(cell) for cell in row] for row in rows if any(_clean(cell) for cell in row)]
    if not cleaned:
        return [], []
    cleaned = [row[:MAX_TABLE_COLS] for row in cleaned]
    return cleaned[0], cleaned[1 : MAX_TABLE_ROWS + 1]


def _add_table(
    document: ReportDocument,
    table_id: int,
    caption: str,
    page: int | None,
    rows: list[list[object]],
    source: str,
) -> None:
    if len(document.tables) >= MAX_TABLES:
        _add_issue(document, f"表格数量超过 {MAX_TABLES} 张，已截断")
        return
    headers, body = _normalize_rows(rows)
    if not headers and not body:
        return
    document.tables.append(
        DocumentTable(
            id=f"t{table_id}",
            caption=_clean(caption, 300),
            page=page,
            headers=headers,
            rows=body,
            source=source,
        )
    )


def _add_text_sections(
    document: ReportDocument,
    text: str,
    page: int | None,
    source: str,
    origin: Literal["文本", "OCR", "视觉"] = "文本",
) -> int:
    """按标题行把一段文本切分为章节片段，返回写入的字符数"""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    heading, level = "", 0
    buffer: list[str] = []
    for line in lines:
        candidate = _heading_level(line)
        if candidate:
            if heading or buffer:
                _add_section(
                    document, heading, level, page, "\n".join(buffer), source, origin=origin
                )
            heading, level, buffer = line, candidate, []
        else:
            buffer.append(line)
    if heading or buffer:
        _add_section(document, heading, level, page, "\n".join(buffer), source, origin=origin)
    return len(text)


def _parse_pdf(filename: str, content: bytes, ocr: OcrEngine | None = None) -> ReportDocument:
    import pdfplumber

    document = ReportDocument(
        filename=filename, kind="pdf", status="已解析", method="pdfplumber 文本层与表格"
    )
    try:
        pdf = pdfplumber.open(BytesIO(content))
    except Exception as exc:  # noqa: BLE001
        document.status = "解析失败"
        document.issues.append(f"PDF 打开失败：{exc}")
        return document
    with pdf:
        document.pages = len(pdf.pages)
        pages = pdf.pages[:MAX_PDF_PAGES]
        if len(pdf.pages) > MAX_PDF_PAGES:
            document.status = "部分解析"
            _add_issue(document, f"仅解析前 {MAX_PDF_PAGES} 页，共 {len(pdf.pages)} 页")
        total_chars = 0
        blank_pages = 0
        ocr_pages = 0
        ocr_engines: set[str] = set()
        table_id = 0
        for page_number, page in enumerate(pages, 1):
            try:
                text = page.extract_text() or ""
            except Exception as exc:  # noqa: BLE001
                _add_issue(document, f"第 {page_number} 页文本提取失败：{exc}")
                text = ""
            text = _sanitize(text).strip()
            source = f"第 {page_number} 页"
            page_origin: Literal["文本", "OCR", "视觉"] = "文本"
            if not text and ocr is not None:
                try:
                    result = ocr(filename, content, page_number)
                except Exception as exc:  # noqa: BLE001
                    _add_issue(document, f"第 {page_number} 页 OCR 失败：{exc}")
                else:
                    for issue in result.issues:
                        _add_issue(document, f"第 {page_number} 页：{issue}")
                    text = _sanitize(result.text).strip()
                    if text:
                        engine = result.engine or "本地 OCR"
                        ocr_pages += 1
                        ocr_engines.add(engine)
                        source = f"第 {page_number} 页（OCR · {engine}）"
                        page_origin = "OCR"
                        _add_issue(document, f"第 {page_number} 页使用 OCR（{engine}），请人工核对")
            if not text:
                blank_pages += 1
                continue
            total_chars += _add_text_sections(
                document, text, page_number, source, origin=page_origin
            )
            if len(document.tables) < MAX_TABLES:
                try:
                    tables = page.extract_tables()
                except Exception as exc:  # noqa: BLE001
                    _add_issue(document, f"第 {page_number} 页表格提取失败：{exc}")
                    tables = []
                for rows in tables:
                    table_id += 1
                    _add_table(
                        document,
                        table_id,
                        "",
                        page_number,
                        rows,
                        f"第 {page_number} 页表格",
                    )
        if ocr_pages:
            document.method = f"pdfplumber 文本层与表格 + OCR（{'、'.join(sorted(ocr_engines))}）"
            document.status = "部分解析"
        if total_chars == 0:
            document.status = "需人工补录"
            _add_issue(document, "PDF 未检测到文本层，需 OCR 或人工补录")
        elif blank_pages:
            document.status = "部分解析"
            _add_issue(document, f"{blank_pages} 页未检测到文本层，可能需要 OCR")
    return document


def _docx_styles(content: bytes) -> dict[str, int]:
    try:
        with ZipFile(BytesIO(content)) as archive:
            data = archive.read("word/styles.xml")
    except (KeyError, BadZipFile, OSError):
        return {}
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError:
        return {}
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    levels: dict[str, int] = {}
    for style in root.iter(f"{ns}style"):
        style_id = style.get(f"{ns}styleId")
        name = style.find(f"{ns}name")
        value = name.get(f"{ns}val", "") if name is not None else ""
        if not style_id:
            continue
        match = re.search(r"heading\s*(\d)|标题\s*(\d)", value, re.IGNORECASE)
        if match:
            levels[style_id] = int(match.group(1) or match.group(2))
    return levels


def _parse_docx(filename: str, content: bytes) -> ReportDocument:
    document = ReportDocument(
        filename=filename, kind="docx", status="已解析", method="DOCX 段落与表格（段落地标）"
    )
    try:
        with ZipFile(BytesIO(content)) as archive:
            if sum(item.file_size for item in archive.infolist()) > 80 * 1024 * 1024:
                document.status = "解析失败"
                document.issues.append("DOCX 解压后超过 80 MB")
                return document
            xml = archive.read("word/document.xml")
    except (BadZipFile, KeyError, OSError) as exc:
        document.status = "解析失败"
        document.issues.append(f"DOCX 打开失败：{exc}")
        return document
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError as exc:
        document.status = "解析失败"
        document.issues.append(f"DOCX XML 解析失败：{exc}")
        return document
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    styles = _docx_styles(content)
    body = root.find(f"{ns}body")
    if body is None:
        document.status = "需人工补录"
        document.issues.append("DOCX 未找到正文")
        return document
    heading, level = "", 0
    buffer: list[str] = []
    paragraph_index = 0
    table_index = 0

    def flush() -> None:
        nonlocal heading, level, buffer
        if heading or buffer:
            _add_section(
                document,
                heading,
                level,
                0,
                "\n".join(buffer),
                f"段落 {max(1, paragraph_index)}",
            )
        heading, level, buffer = "", 0, []

    for child in body:
        if child.tag == f"{ns}p":
            paragraph_index += 1
            text = "".join(node.text or "" for node in child.iter(f"{ns}t")).strip()
            if not text:
                continue
            style = child.find(f"{ns}pPr/{ns}pStyle")
            style_id = style.get(f"{ns}val") if style is not None else ""
            candidate = styles.get(style_id or "", 0) or _heading_level(text)
            if candidate:
                flush()
                heading, level = text, candidate
            else:
                buffer.append(text)
        elif child.tag == f"{ns}tbl":
            flush()
            table_index += 1
            rows: list[list[object]] = []
            for tr in child.findall(f"{ns}tr"):
                row = []
                for tc in tr.findall(f"{ns}tc"):
                    row.append("".join(node.text or "" for node in tc.iter(f"{ns}t")).strip())
                rows.append(row)
            _add_table(document, table_index, "", 0, rows, f"表 {table_index}")
            paragraph_index += 1
    flush()
    if not document.sections and not document.tables:
        document.status = "需人工补录"
        document.issues.append("DOCX 未解析到正文或表格")
    else:
        document.pages = 0
    return document


class _HTMLCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.document = ReportDocument(
            filename="", kind="html", status="已解析", method="HTML 标题、正文与表格"
        )
        self.heading = ""
        self.level = 0
        self.buffer: list[str] = []
        self.line = 1
        self.heading_text = ""
        self.in_heading: int | None = None
        self.skip = 0
        self.in_table = 0
        self.rows: list[list[object]] = []
        self.row: list[object] | None = None
        self.cell: list[str] | None = None

    def flush(self) -> None:
        text = "\n".join(part for part in self.buffer if part.strip()).strip()
        if self.heading or text:
            _add_section(
                self.document,
                self.heading,
                self.level,
                0,
                text,
                f"行 {self.line}",
            )
        self.buffer = []

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if tag in {"script", "style"}:
            self.skip += 1
        elif tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self.flush()
            self.in_heading = int(tag[1])
            self.heading_text = ""
            self.line = self.getpos()[0]
        elif tag == "table":
            self.flush()
            self.in_table += 1
            self.rows = []
            self.line = self.getpos()[0]
        elif self.in_table and tag == "tr":
            self.row = []
        elif self.in_table and tag in {"td", "th"} and self.row is not None:
            self.cell = []
        elif tag in {"p", "li", "div", "br"} and not self.in_table:
            self.buffer.append("")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in {"script", "style"} and self.skip:
            self.skip -= 1
        elif self.in_heading and tag == f"h{self.in_heading}":
            self.heading = self.heading_text.strip()
            self.level = self.in_heading
            self.in_heading = None
        elif tag in {"p", "li", "div"} and not self.in_table:
            self.buffer.append("")
        elif self.in_table and tag in {"td", "th"} and self.cell is not None:
            if self.row is not None:
                self.row.append("".join(self.cell).strip())
            self.cell = None
        elif self.in_table and tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None
        elif tag == "table" and self.in_table:
            self.in_table -= 1
            if not self.in_table:
                _add_table(
                    self.document,
                    len(self.document.tables) + 1,
                    "",
                    0,
                    self.rows,
                    f"HTML 行 {self.line} 表格",
                )
                self.rows = []

    def handle_data(self, data: str) -> None:
        if self.skip:
            return
        if self.cell is not None:
            self.cell.append(data)
        elif self.in_heading is not None:
            self.heading_text += data
        elif not self.in_table and data.strip():
            self.buffer.append(data.strip())

    def close(self) -> None:
        super().close()
        self.flush()


def _parse_html(filename: str, content: bytes) -> ReportDocument:
    collector = _HTMLCollector()
    collector.document.filename = filename
    try:
        collector.feed(content.decode("utf-8-sig", errors="replace"))
        collector.close()
    except Exception as exc:  # noqa: BLE001
        collector.document.status = "解析失败"
        collector.document.issues.append(f"HTML 解析失败：{exc}")
        return collector.document
    if not collector.document.sections and not collector.document.tables:
        collector.document.status = "需人工补录"
        collector.document.issues.append("HTML 未解析到正文或表格")
    return collector.document


def _parse_json(filename: str, content: bytes) -> ReportDocument:
    document = ReportDocument(
        filename=filename, kind="json", status="已解析", method="结构化报告清单 JSON"
    )
    try:
        data = json.loads(content.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        document.status = "解析失败"
        document.issues.append(f"JSON 解析失败：{exc}")
        return document
    if not isinstance(data, dict):
        document.status = "解析失败"
        document.issues.append("报告清单应为 JSON 对象")
        return document
    if isinstance(data.get("text"), str) and not data.get("sections"):
        _add_section(
            document,
            _clean(data.get("title", ""), 300),
            1,
            0,
            data["text"],
            "报告清单正文",
        )
    for item in data.get("sections", []) if isinstance(data.get("sections"), list) else []:
        if not isinstance(item, dict):
            continue
        page = item.get("page")
        page = int(page) if isinstance(page, int) and page > 0 else 0
        _add_section(
            document,
            _clean(item.get("heading", item.get("title", "")), 300),
            int(item.get("level", 1)) if isinstance(item.get("level"), int) else 1,
            page or None,
            _text(item.get("text", item.get("content", ""))),
            _clean(item.get("source", ""), 200) or (f"第 {page} 页" if page else "报告清单"),
        )
    for item in data.get("tables", []) if isinstance(data.get("tables"), list) else []:
        if not isinstance(item, dict):
            continue
        page = item.get("page")
        page = int(page) if isinstance(page, int) and page > 0 else 0
        rows = item.get("rows", [])
        table_rows: list[list[object]] = []
        headers = item.get("headers")
        if isinstance(headers, list):
            table_rows.append(headers)
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, list):
                    table_rows.append(row)
        _add_table(
            document,
            len(document.tables) + 1,
            _clean(item.get("caption", item.get("title", "")), 300),
            page or None,
            table_rows,
            _clean(item.get("source", ""), 200) or (f"第 {page} 页表格" if page else "报告清单"),
        )
    if not document.sections and not document.tables:
        document.status = "需人工补录"
        document.issues.append("报告清单未包含章节或表格")
    return document


def _parse_csv(filename: str, content: bytes) -> ReportDocument:
    document = ReportDocument(
        filename=filename, kind="csv", status="已解析", method="CSV 结构化清单"
    )
    rows: list[list[str]] = []
    try:
        reader = csv.reader(StringIO(content.decode("utf-8-sig", errors="replace")))
        for row in reader:
            if len(rows) > MAX_TABLE_ROWS:
                _add_issue(document, f"CSV 超过 {MAX_TABLE_ROWS} 行，已截断")
                break
            rows.append(row)
    except csv.Error as exc:
        document.status = "解析失败"
        document.issues.append(f"CSV 解析失败：{exc}")
        return document
    _add_table(document, 1, filename, None, rows, "CSV 全表")
    if not document.tables:
        document.status = "需人工补录"
        document.issues.append("CSV 未包含有效行")
    return document


def _parse_xlsx(filename: str, content: bytes) -> ReportDocument:
    document = ReportDocument(
        filename=filename, kind="xlsx", status="已解析", method="XLSX 工作表结构化清单"
    )
    try:
        workbook = load_workbook(BytesIO(content), read_only=True, data_only=True, keep_links=False)
    except Exception as exc:  # noqa: BLE001
        document.status = "解析失败"
        document.issues.append(f"XLSX 打开失败：{exc}")
        return document
    try:
        for sheet in workbook.worksheets[:10]:
            rows = []
            for number, row in enumerate(sheet.iter_rows(values_only=True), 1):
                if number > MAX_TABLE_ROWS + 1:
                    _add_issue(document, f"工作表“{sheet.title}”超过 {MAX_TABLE_ROWS} 行，已截断")
                    break
                rows.append(list(row))
            _add_table(
                document,
                len(document.tables) + 1,
                sheet.title,
                None,
                rows,
                f"工作表 {sheet.title}",
            )
    finally:
        workbook.close()
    if not document.tables:
        document.status = "需人工补录"
        document.issues.append("XLSX 未解析到工作表数据")
    return document


def _parse_image(
    filename: str,
    content: bytes,
    ocr: OcrEngine | None = None,
    vision: VisionEngine | None = None,
) -> ReportDocument:
    document = ReportDocument(
        filename=filename, kind="image", status="需人工补录", method="图像原件"
    )
    document.pages = 1
    ocr_text = ""
    methods: list[str] = []
    if ocr is not None:
        try:
            result = ocr(filename, content, None)
        except Exception as exc:  # noqa: BLE001
            document.issues.append(f"图片 OCR 失败：{exc}")
        else:
            engine = result.engine or "本地 OCR"
            for issue in result.issues:
                _add_issue(document, issue)
            ocr_text = _sanitize(result.text).strip()
            if ocr_text:
                methods.append(f"OCR（{engine}）")
                _add_issue(document, f"图片使用 OCR（{engine}），请人工核对")
                _add_text_sections(
                    document, ocr_text, 1, f"图片第 1 页（OCR · {engine}）", origin="OCR"
                )
            else:
                document.issues.append("OCR 未识别到文本")
    if vision is not None:
        try:
            observation = vision(filename, content, ocr_text)
        except Exception as exc:  # noqa: BLE001
            document.issues.append(f"图片视觉模型失败：{exc}")
        else:
            model = observation.engine or observation.model or "本地视觉模型"
            for issue in observation.issues:
                _add_issue(document, issue)
            text = _sanitize(observation.text).strip()
            if text:
                methods.append(f"视觉（{model}）")
                _add_issue(document, f"图片使用视觉模型（{model}），请人工核对")
                _add_section(
                    document,
                    "视觉观察",
                    0,
                    1,
                    text,
                    f"图片第 1 页（视觉模型 · {model}）",
                    origin="视觉",
                )
            else:
                document.issues.append("视觉模型未返回图像描述，需人工补录")
    if methods:
        document.method = " + ".join(methods)
    if document.sections:
        document.status = "部分解析"
    elif not document.issues:
        document.issues.append("图片未配置 OCR 与视觉模型引擎，需人工补录")
    return document


def parse_document(
    filename: str,
    content: bytes,
    ocr: OcrEngine | None = None,
    vision: VisionEngine | None = None,
) -> ReportDocument:
    """按扩展名解析报告文件。格式不支持时抛出 ValueError，解析失败写入文档状态

    OCR 引擎为可选回调，仅用于图片和扫描 PDF 无文本层页面；视觉模型只处理图片并产生待核对描述；
    未提供时保留“需人工补录”
    """
    name = Path(filename or "未命名").name[:256]
    suffix = Path(name).suffix.lower()
    kind = SUFFIX_KIND.get(suffix)
    if kind is None:
        raise ValueError("仅支持 PDF、DOCX、HTML、JSON、CSV、XLSX 和 PNG/JPG 图片")
    if len(content) > MAX_DOCUMENT_BYTES:
        raise ValueError("文件超过 200 MB")
    parsers = {
        "pdf": lambda: _parse_pdf(name, content, ocr),
        "docx": lambda: _parse_docx(name, content),
        "html": lambda: _parse_html(name, content),
        "json": lambda: _parse_json(name, content),
        "csv": lambda: _parse_csv(name, content),
        "image": lambda: _parse_image(name, content, ocr, vision),
        "xlsx": lambda: _parse_xlsx(name, content),
    }
    try:
        document = parsers[kind]()
    except Exception as exc:  # noqa: BLE001
        document = ReportDocument(
            filename=name,
            kind=kind,
            status="解析失败",
            method="解析异常",
        )
        document.issues.append(f"解析失败：{exc}")
    document.createdAt = datetime.now(UTC)
    return document


def document_evidence(document: ReportDocument) -> list["Evidence"]:
    """把文档结构转成证据摘要，保留页码、章节或表格定位"""
    from .reporting import Evidence

    items: list[Evidence] = []
    for section in document.sections[:6]:
        if not section.heading and not section.text:
            continue
        detail = section.text[:160] + ("…" if len(section.text) > 160 else "")
        if section.heading:
            detail = f"{section.heading} · {detail}" if detail else section.heading
        items.append(
            Evidence(
                kind="文档",
                ref=f"document:{document.id}#section:{section.id}",
                label=document.filename,
                detail=detail,
                source=section.source or document.method,
            )
        )
    for table in document.tables[:4]:
        detail = f"表头：{'、'.join(table.headers[:6]) or '无'} · {len(table.rows)} 行"
        if table.caption:
            detail = f"{table.caption} · {detail}"
        items.append(
            Evidence(
                kind="文档",
                ref=f"document:{document.id}#table:{table.id}",
                label=document.filename,
                detail=detail,
                source=table.source or document.method,
            )
        )
    return items
