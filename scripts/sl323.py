"""读取 SL 323 可搜索版。正文决定字段归属，附录 B 是全书索引，不能代替表结构"""

import re
from pathlib import Path

from backend.app.domain import StandardField, term_key


def read_pages(path: Path):
    # 仅离线构建组需要 PDF 依赖，服务和合成测试不读取原件
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        if len(pdf.pages) != 125:
            raise ValueError("需要 125 页的 SL 323 可搜索版")
        for original in pdf.pages[13:]:
            page = original.filter(lambda o: o["object_type"] != "char" or not o["matrix"][1])
            lines = page.extract_text().splitlines()
            if lines[-1] != str(page.page_number - 9) or lines[0] != "SL323-2011":
                raise ValueError(f"PDF 第 {page.page_number} 页页眉或页码不符")
            yield page.page_number, ("\n".join(lines[1:-1]), page.extract_tables())


def appendix(pages: dict, numbers: range, column: str) -> dict:
    entries = {}
    for page in numbers:
        (grid,) = pages[page][1]
        if grid[0][2] != column:
            raise ValueError(f"附录第 {page} 页缺少{column}")
        for row in grid[1:]:
            if not row[2] and not any(row[1:]):  # 附录 A 的跨栏类别行
                continue
            if row[0] != str(len(entries) + 1) or not row[2] or row[2] in entries:
                raise ValueError(f"附录第 {page} 页索引缺失或重复：{row[0]}")
            entries[row[2]] = row
    return entries


def structure_rows(pages: dict) -> list:
    groups = []
    for page in range(14, 103):
        for grid in pages[page][1]:
            header = grid[0]
            if header[:2] == ["序号", "字段名"]:
                if len(header) != 7 or header[2] not in ("标识符", "字段标识"):
                    raise ValueError(f"PDF 第 {page} 页字段表头不符")
                rows = grid[1:]
            elif len(header) == 7 and header[0].isdigit():
                # 跨页续表可能没有重复表头
                rows = grid
            else:
                continue
            for row in rows:
                if row[0] == "1":
                    groups.append([])
                groups[-1].append((page, row))
    return groups


def unit_text(unit: str) -> str:
    # 本版表格中 10 的幂及面积、体积的上标被提取为基线数字
    unit = re.sub(
        r"^10([246])",
        lambda m: "10" + m[1].translate(str.maketrans("246", "²⁴⁶")),
        unit.replace(" ", ""),
    )
    return unit.replace("m3", "m³").replace("m2", "m²")


def comparable_unit(unit: str) -> str:
    # 附录 B 用“万”和小写 kw，正文用 10⁴ 和 kW，记法不同不算差异
    return re.sub(r"^万", "10⁴", unit_text(unit).strip("()")).casefold()


def index_serial(row: list) -> str:
    # 附录 B 英文名过长时，末字母被提取到字段索引列开头，如 gST_001_0005
    match = re.search(r"ST_\d+_\d+$", row[6])
    if not match:
        raise ValueError(f"附录 B 字段索引无法识别：{row[2]}")
    return match[0]


def field_index(pages: dict) -> dict[str, str]:
    """附录 B 字段索引：字段标识对应首次定义它的标准字段键"""
    serials = {row[3]: table for table, row in appendix(pages, range(103, 107), "表标识").items()}
    codes = appendix(pages, range(107, 126), "字段标识")
    return {code: f"{serials[index_serial(row)]}.{code}" for code, row in codes.items()}


def parse_standard(pages: dict) -> tuple[dict[str, StandardField], list[dict]]:
    tables = appendix(pages, range(103, 107), "表标识")
    codes = appendix(pages, range(107, 126), "字段标识")
    text = "\n".join(pages[n][0] for n in range(14, 103))
    sections = re.split(r"(?m)^(?=\d+\.\d+ )", text)[1:]
    groups = structure_rows(pages)
    if not len(groups) == len(sections) == len(tables) == 77 or len(codes) != 429:
        raise ValueError("表结构、章节与附录数量不符")
    fields = {}
    report = []
    for section, rows, table in zip(sections, groups, tables, strict=True):
        heading, _, body = section.split("\n", 2)
        chapter, title = heading.split(" ", 1)
        general, definitions = body.split("表结构各字段描述如下：")
        (identifier,) = re.findall(r"^表标识：(ST_\w+)。?$", general, re.MULTILINE)
        (serial,) = re.findall(r"^表编号：(ST_\w+)。?$", general, re.MULTILINE)
        (number,) = re.findall(r"^表(\d+) .*表结构", general, re.MULTILINE)
        if identifier != table or serial != tables[table][3]:
            raise ValueError(f"{chapter} 与附录 A 的表标识或编号不符")
        purpose = general.split("表标识：")[0].replace("\n", "").strip()
        # 独立比对纯文本和网格，捕获续表或末行丢失。只匹配行内空格，避免吞并空行序号
        expected = re.findall(
            r"^(\d+) +([^\n]+?) +([A-Z][A-Z0-9_]*) +(?:DATETIME|(?:VC|C|N) *\()",
            general,
            re.MULTILINE,
        )
        actual = [tuple(row[:3]) for _, row in rows if row[2]]
        if not expected or expected != actual:
            raise ValueError(f"{chapter} 表 {number} 网格与正文字段不一致")
        issues = []
        if term_key(title) != term_key(tables[table][1]):
            issues.append(f"正文表名与附录 A 不同：{title} / {tables[table][1]}")
        previous = count = 0
        for page, row in rows:
            idx, name, code, kind, nullable, unit, _ = row
            location = (
                f"SL 323—2011 · 第 {chapter} 节 · 表 {number} · PDF 第 {page} 页 · 序号 {idx}"
            )
            # 空值列只应为 N 或“无”。表 114 的单位落在该列，与字段定义和附录 B 一致
            if nullable not in ("", "N", "无") and not unit:
                unit = nullable
                issues.append(f"{location} 计量单位位于是否允许空值列")
            if int(idx) <= previous:
                raise ValueError(f"{location} 序号倒置或重复")
            if int(idx) != previous + 1:
                issues.append(f"{location} 上一序号为 {previous}")
            previous = int(idx)
            if not any(row[1:]):
                issues.append(f"{location} 空行，未入索引")
                continue
            key = f"{table}.{code}"
            if not name or not kind or code not in codes or key in fields:
                raise ValueError(f"{location} 字段缺失、重复或不在附录 B")
            match = re.search(
                rf"(?m)^{re.escape(name)}：([^。\n]+(?:\n[^：。\n]+)*。)", definitions
            )
            description = match[1].replace("\n", "") if match else ""
            if not description:
                issues.append(f"{location} 未定位到同名定义首句")
            if name != codes[code][1]:
                issues.append(f"{location} 附录 B 同码异名：{codes[code][1]} / {name}")
            caution = ""
            index_unit = comparable_unit(codes[code][4])
            differs = term_key(kind) != term_key(codes[code][3]) or (
                index_unit and comparable_unit(unit) != index_unit
            )
            # 附录 B 每个标识只列一次，字段索引指向首次定义的表。指向其他表时只描述那张表
            if differs and index_serial(codes[code]) != tables[table][3]:
                issues.append(f"{location} 附录 B 条目属于 {codes[code][6]}，类型或单位按本表正文")
            elif differs:
                caution = "正文与附录 B 的类型或单位不同，需核对原表"
                issues.append(f"{location} {caution}")
            elif unit and not index_unit:
                # 附录 B 是全书索引，漏列单位不与正文矛盾
                issues.append(f"{location} 附录 B 未列计量单位")
            fields[key] = StandardField(
                tableName=title,
                name=name,
                source=location,
                dataType=kind,
                unit=unit_text(unit),
                description=description,
                purpose=purpose,
                caution=caution,
            )
            count += 1
        report.append(
            {
                "table": table,
                "chapter": chapter,
                "number": number,
                "fields": count,
                "issues": issues,
            }
        )
    return fields, report
