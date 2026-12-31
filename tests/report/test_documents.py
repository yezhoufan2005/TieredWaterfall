"""报告原文解析：PDF、DOCX、HTML、结构化清单和上传接口"""

import json
from io import BytesIO
from zipfile import ZipFile

from fastapi.testclient import TestClient
from openpyxl import Workbook

from backend.app.api import create_app
from backend.app.documents import OcrPage, parse_document, safe_filename


def test_safe_filename_strips_path_and_control_characters():
    assert safe_filename("..\\dir/report\x01\x1f.json") == "report.json"
    assert safe_filename("") == "未命名"
    assert safe_filename(None) == "未命名"


def build_pdf(text: str = "") -> bytes:
    if text:
        lines = text.splitlines()
        parts = [b"BT /F1 12 Tf 72 720 Td "]
        for index, line in enumerate(lines):
            if index:
                parts.append(b"0 -16 Td ")
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            parts.append(f"({escaped}) Tj ".encode())
        parts.append(b"ET")
        stream = b"".join(parts)
    else:
        stream = b""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"
        ),
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, body in enumerate(objects, 1):
        offsets.append(len(output))
        output += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(output)
    output += f"xref\n0 {len(objects) + 1}\n".encode()
    output += b"0000000000 65535 f \n"
    for offset in offsets[1:]:
        output += f"{offset:010d} 00000 n \n".encode()
    output += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(output)


def build_docx() -> bytes:
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    styles = f"""<w:styles xmlns:w="{ns}"><w:style w:styleId="H1"><w:name w:val="heading 1"/></w:style></w:styles>"""
    body = f"""<w:document xmlns:w="{ns}"><w:body>
      <w:p><w:pPr><w:pStyle w:val="H1"/></w:pPr><w:r><w:t>第一章 综述</w:t></w:r></w:p>
      <w:p><w:r><w:t>2024 年示例区水资源总量为 100 亿立方米</w:t></w:r></w:p>
      <w:tbl><w:tr><w:tc><w:p><w:r><w:t>指标</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>数值</w:t></w:r></w:p></w:tc></w:tr>
        <w:tr><w:tc><w:p><w:r><w:t>降水量</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>1200</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
    </w:body></w:document>"""
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr("word/styles.xml", styles)
        archive.writestr("word/document.xml", body)
    return output.getvalue()


def build_xlsx() -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "水资源公报"
    sheet.append(["指标", "数值"])
    sheet.append(["供水量", "120"])
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def test_parse_pdf_with_text_and_blank_pdf():
    document = parse_document("report.pdf", build_pdf("1.1 Overview\nAnnual water report"))
    assert document.kind == "pdf" and document.status == "已解析"
    assert document.pages == 1
    assert document.sections[0].page == 1
    assert document.sections[0].source == "第 1 页"
    assert "Annual water report" in document.sections[0].text
    scanned = parse_document("scan.pdf", build_pdf())
    assert scanned.status == "需人工补录"
    assert any("OCR" in issue for issue in scanned.issues)
    broken = parse_document("broken.pdf", b"not a pdf")
    assert broken.status == "解析失败"
    assert broken.issues


def test_parse_docx_sections_and_table():
    document = parse_document("report.docx", build_docx())
    assert document.kind == "docx" and document.status == "已解析"
    assert document.sections[0].heading == "第一章 综述"
    assert document.sections[0].level == 1
    assert "100 亿立方米" in document.sections[0].text
    assert document.sections[0].source.startswith("段落")
    assert document.tables[0].headers == ["指标", "数值"]
    assert document.tables[0].rows == [["降水量", "1200"]]


def test_parse_html_heading_and_table():
    html = """<html><body><h1>水资源公报</h1><p>全年降水量</p>
      <table><tr><th>指标</th><th>数值</th></tr><tr><td>供水</td><td>10</td></tr></table>
    </body></html>""".encode()
    document = parse_document("report.html", html)
    assert document.kind == "html" and document.status == "已解析"
    assert document.sections[0].heading == "水资源公报"
    assert "全年降水量" in document.sections[0].text
    assert document.tables[0].headers == ["指标", "数值"]
    assert document.tables[0].rows == [["供水", "10"]]
    assert document.tables[0].source.startswith("HTML 行")


def test_parse_structured_manifest_csv_and_xlsx():
    manifest = json.dumps(
        {
            "title": "示例公报",
            "sections": [
                {"heading": "1 综述", "level": 1, "page": 2, "text": "供水总量", "source": "正文"}
            ],
            "tables": [
                {
                    "caption": "表 1 供水量",
                    "page": 3,
                    "headers": ["分区", "供水"],
                    "rows": [["A 区", "10"]],
                }
            ],
        },
        ensure_ascii=False,
    ).encode()
    document = parse_document("manifest.json", manifest)
    assert document.kind == "json" and document.status == "已解析"
    assert document.sections[0].page == 2 and document.sections[0].source == "正文"
    assert document.tables[0].page == 3 and document.tables[0].caption == "表 1 供水量"
    assert document.tables[0].rows == [["A 区", "10"]]

    csv_doc = parse_document("manifest.csv", "指标,数值\n供水,10\n".encode())
    assert csv_doc.kind == "csv" and csv_doc.status == "已解析"
    assert csv_doc.tables[0].headers == ["指标", "数值"]

    xlsx_doc = parse_document("manifest.xlsx", build_xlsx())
    assert xlsx_doc.kind == "xlsx" and xlsx_doc.status == "已解析"
    assert xlsx_doc.tables[0].caption == "水资源公报"
    assert xlsx_doc.tables[0].headers == ["指标", "数值"]


def test_parse_scanned_pdf_without_ocr_marks_manual():
    scanned = parse_document("scan.pdf", build_pdf())
    assert scanned.status == "需人工补录"
    assert any("OCR" in issue for issue in scanned.issues)


def test_parse_image_and_scanned_pdf_with_ocr_engine():
    calls: list[tuple[str, int | None]] = []

    def fake_ocr(filename: str, content: bytes, page: int | None) -> OcrPage:
        calls.append((filename, page))
        assert content
        return OcrPage(
            text="1.1 概况\n全年供水量 120 亿立方米",
            engine="fake-ocr",
            issues=["识别置信度较低"],
        )

    image = parse_document("scan.png", b"\x89PNG\r\n", ocr=fake_ocr)
    assert image.kind == "image" and image.status == "部分解析"
    assert image.pages == 1
    assert image.method == "OCR（fake-ocr）"
    assert image.sections[0].heading == "1.1 概况"
    assert image.sections[0].page == 1
    assert image.sections[0].source == "图片第 1 页（OCR · fake-ocr）"
    assert any("请人工核对" in issue for issue in image.issues)
    assert any("识别置信度较低" in issue for issue in image.issues)
    assert calls == [("scan.png", None)]

    scanned = parse_document("scan.pdf", build_pdf(), ocr=fake_ocr)
    assert scanned.kind == "pdf" and scanned.status == "部分解析"
    assert scanned.sections[0].page == 1
    assert scanned.sections[0].source == "第 1 页（OCR · fake-ocr）"
    assert any("请人工核对" in issue for issue in scanned.issues)
    assert calls[-1] == ("scan.pdf", 1)


def test_parse_image_without_ocr_marks_manual():
    image = parse_document("photo.jpg", b"fake-jpg")
    assert image.kind == "image" and image.status == "需人工补录"
    assert any("OCR" in issue for issue in image.issues)


def test_parse_image_with_failing_ocr_stays_manual():
    def broken_ocr(filename: str, content: bytes, page: int | None) -> OcrPage:
        raise RuntimeError("模型不可用")

    image = parse_document("photo.jpeg", b"fake-jpg", ocr=broken_ocr)
    assert image.status == "需人工补录"
    assert any("OCR 失败" in issue for issue in image.issues)


def test_parse_rejects_unsupported_suffix():
    try:
        parse_document("report.txt", b"x")
    except ValueError as exc:
        assert "仅支持" in str(exc)
    else:
        raise AssertionError("应拒绝不支持的格式")


def test_report_document_upload_uses_injected_ocr(tmp_path):
    def fake_ocr(filename: str, content: bytes, page: int | None) -> OcrPage:
        return OcrPage(text="1 综述\n图片中的供水总量", engine="fake-ocr")

    with TestClient(create_app(tmp_path / "tasks.db", model=False, ocr=fake_ocr)) as client:
        created = client.post(
            "/api/reports",
            json={
                "name": "图像报告",
                "metadata": {
                    "title": "示例图像报告",
                    "reportType": "汛情简报",
                    "releaseForm": "原始明细",
                    "context": [],
                },
                "fields": [
                    {"id": 2, "table": "DEMO_STATION", "tableNote": "", "code": "STNM", "note": ""}
                ],
                "demo": True,
            },
        )
        assert created.status_code == 201, created.text
        report_id = created.json()["id"]
        uploaded = client.post(
            f"/api/reports/{report_id}/documents",
            files={"file": ("page.jpg", b"fake-jpg", "image/jpeg")},
        )
        assert uploaded.status_code == 201, uploaded.text
        document = uploaded.json()["documents"][0]
        assert document["kind"] == "image"
        assert document["status"] == "部分解析"
        assert document["sections"][0]["source"].startswith("图片第 1 页（OCR")


def test_report_document_upload_updates_evidence_and_invalidates_review(tmp_path):
    manifest = json.dumps(
        {
            "sections": [
                {"heading": "1 综述", "page": 2, "text": "全年供水量 120 亿立方米"},
            ],
            "tables": [
                {
                    "caption": "表 1 供水量",
                    "page": 2,
                    "headers": ["指标", "数值"],
                    "rows": [["供水量", "120"]],
                }
            ],
        },
        ensure_ascii=False,
    ).encode()
    with TestClient(create_app(tmp_path / "tasks.db")) as client:
        created = client.post(
            "/api/reports",
            json={
                "name": "文档测试报告",
                "metadata": {
                    "title": "示例水资源公报",
                    "reportType": "年度水资源公报",
                    "releaseForm": "原始明细",
                    "context": [],
                },
                "fields": [
                    {
                        "id": 2,
                        "table": "DEMO_STATION",
                        "tableNote": "",
                        "code": "STNM",
                        "note": "",
                    }
                ],
                "demo": True,
            },
        )
        assert created.status_code == 201, created.text
        report = created.json()
        report_id = report["id"]
        uploaded = client.post(
            f"/api/reports/{report_id}/documents",
            files={"file": ("manifest.json", manifest, "application/json")},
        )
        assert uploaded.status_code == 201, uploaded.text
        body = uploaded.json()
        assert body["version"] == 1
        assert body["documents"][0]["status"] == "已解析"
        assert body["documents"][0]["sections"][0]["page"] == 2
        assert any(
            item["kind"] == "文档"
            and item["ref"] == f"document:{body['documents'][0]['id']}#section:s1"
            for item in body["conclusion"]["evidence"]
        )
        reviewed = client.post(
            f"/api/reports/{report_id}/reviews",
            json={
                "version": 1,
                "decision": "确认",
                "reason": "文档与字段一致",
                "reviewer": "示例",
            },
        )
        assert reviewed.status_code == 200, reviewed.text
        scanned = client.post(
            f"/api/reports/{report_id}/documents",
            files={"file": ("scan.pdf", build_pdf(), "application/pdf")},
        )
        assert scanned.status_code == 201, scanned.text
        stale = scanned.json()
        assert stale["documents"][-1]["status"] == "需人工补录"
        assert stale["conclusion"]["status"] == "待复核"
        assert any("报告字段或上下文已更新" in gap for gap in stale["conclusion"]["gaps"])
        assert any("需人工补录" in gap for gap in stale["conclusion"]["gaps"])
        unsupported = client.post(
            f"/api/reports/{report_id}/documents",
            files={"file": ("report.txt", b"x", "text/plain")},
        )
        assert unsupported.status_code == 415
        empty = client.post(
            f"/api/reports/{report_id}/documents",
            files={"file": ("manifest.json", b"", "application/json")},
        )
        assert empty.status_code == 422
        missing = client.post(
            "/api/reports/999/documents",
            files={"file": ("manifest.json", manifest, "application/json")},
        )
        assert missing.status_code == 404
