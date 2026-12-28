"""报告级评估：合成基准、消融与公开结构计数，只使用合成数据"""

import json

from scripts.evaluate_reports import evaluate_benchmark, public_structure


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


def test_benchmark_full_rules_and_ablation_progression():
    report = evaluate_benchmark()
    metrics = report["metrics"]
    assert metrics["cases"] == 11
    assert metrics["all"] == {"hit": 11, "total": 11}
    assert metrics["grade"] == {"hit": 11, "total": 11}
    assert metrics["status"] == {"hit": 11, "total": 11}
    assert metrics["rules"] == {"hit": 11, "total": 11}
    # 逐级加入上下文、场景、字段关联、项目规则和文档后，命中数单调增加
    hits = [report["ablations"][name]["all"]["hit"] for name in report["ablations"]]
    assert hits == sorted(hits) and hits[-1] == 11 and hits[0] < hits[-1]
    cases = {item["id"]: item for item in report["results"]}
    assert cases["context"]["grade"] == 4 and "R2" in cases["context"]["rules"]
    assert cases["public"]["status"] == "待复核" and "R3" in cases["public"]["rules"]
    assert cases["conflict"]["status"] == "待复核" and "R6" in cases["conflict"]["rules"]
    assert cases["document"]["checks"]["gaps"] is True


def test_public_structure_counts_and_manual_status(tmp_path):
    manifest = {
        "sections": [{"heading": "1 综述", "page": 2, "text": "合成正文"}],
        "tables": [{"caption": "表 1", "page": 2, "headers": ["指标"], "rows": [["供水量"]]}],
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (tmp_path / "scan.pdf").write_bytes(build_pdf())
    (tmp_path / "notes.txt").write_text("忽略不支持的文件", encoding="utf-8")
    result = public_structure(tmp_path)
    assert result["available"] is True
    assert [item["filename"] for item in result["files"]] == ["manifest.json", "scan.pdf"]
    summary = result["summary"]
    assert summary["files"] == 2 and summary["parsed"] == 1 and summary["needsManual"] == 1
    assert summary["sections"] == 1 and summary["tables"] == 1 and summary["locatable"] == 2
    assert summary["locatableRate"] == 1.0 and summary["evidence"] >= 2
    # 只保留聚合结构，不输出原文片段
    assert "合成正文" not in json.dumps(result, ensure_ascii=False)


def test_public_structure_missing_folder():
    result = public_structure(__import__("pathlib").Path("/tmp/not-exists-report-folder"))
    assert result["available"] is False and result["files"] == [] and result["summary"] == {}
