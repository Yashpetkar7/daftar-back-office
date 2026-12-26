"""A small Excel (.xlsx) writer with no extra library: text, numbers, a bold header row, a frozen header and filters.

Every text value is written as text (an inline string), never as a formula, so a value such as "=HYPERLINK(...)"
read from a paper shows as those characters and does nothing when the file is opened.
"""
from __future__ import annotations

import io
import re
import zipfile
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable
from xml.sax.saxutils import escape

_BAD = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
MAX_ROWS = 100_000


def col_name(i: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA."""
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _sheet_name(n: str, used: set[str]) -> str:
    n = re.sub(r"[\[\]:*?/\\]", " ", n).strip()[:31] or "Sheet"
    base, k = n, 2
    while n.lower() in used:
        n = f"{base[:28]} {k}"
        k += 1
    used.add(n.lower())
    return n


def _cell(ref: str, v: Any, style: int = 0) -> str:
    st = f' s="{style}"' if style else ""
    if v is None or v == "":
        return f'<c r="{ref}"{st}/>'
    if isinstance(v, bool):
        v = "yes" if v else "no"
    if isinstance(v, (int, float, Decimal)) and not isinstance(v, bool):
        try:
            d = Decimal(str(v))
            if d.is_finite():
                return f'<c r="{ref}"{st}><v>{d}</v></c>'
        except InvalidOperation:
            pass
    t = _BAD.sub("", str(v))[:32767]
    return f'<c r="{ref}" t="inlineStr"{st}><is><t xml:space="preserve">{escape(t)}</t></is></c>'


def _sheet_xml(headers: list[str], rows: Iterable[list[Any]], rtl: bool) -> str:
    widths = [min(60, max(8, len(str(h)) + 2)) for h in headers]
    body = ["<row r=\"1\">" + "".join(_cell(f"{col_name(j)}1", h, 1) for j, h in enumerate(headers)) + "</row>"]
    n = 1
    for row in rows:
        n += 1
        if n > MAX_ROWS + 1:
            break
        cells = []
        for j, v in enumerate(list(row)[: len(headers)]):
            cells.append(_cell(f"{col_name(j)}{n}", v))
            if v is not None:
                widths[j] = min(60, max(widths[j], len(str(v)) + 2))
        body.append(f'<row r="{n}">' + "".join(cells) + "</row>")
    last = col_name(max(0, len(headers) - 1))
    cols = "".join(f'<col min="{j+1}" max="{j+1}" width="{w}" customWidth="1"/>' for j, w in enumerate(widths))
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f'<sheetViews><sheetView workbookViewId="0"{" rightToLeft=\"1\"" if rtl else ""}>'
            '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
            f'<cols>{cols}</cols><sheetData>{"".join(body)}</sheetData>'
            f'<autoFilter ref="A1:{last}{max(n, 1)}"/></worksheet>')


def workbook(sheets: list[tuple[str, list[str], Iterable[list[Any]]]], rtl: bool = False) -> bytes:
    """requires: at least one sheet, each with at least one header. ensures: a valid .xlsx zip (opens in Excel and LibreOffice)."""
    if not sheets or any(not h for _, h, _ in sheets):
        raise ValueError("a workbook needs at least one sheet with headers")
    used: set[str] = set()
    names = [_sheet_name(n, used) for n, _, _ in sheets]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   + "".join(f'<Override PartName="/xl/worksheets/sheet{i+1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(len(sheets)))
                   + "</Types>")
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                   "</Relationships>")
        z.writestr("xl/workbook.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                   + "".join(f'<sheet name="{escape(n, {chr(34): "&quot;"})}" sheetId="{i+1}" r:id="rId{i+1}"/>' for i, n in enumerate(names))
                   + "</sheets>"
                   + "</workbook>")
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + "".join(f'<Relationship Id="rId{i+1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i+1}.xml"/>' for i in range(len(sheets)))
                   + f'<Relationship Id="rId{len(sheets)+1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                   "</Relationships>")
        z.writestr("xl/styles.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
                   '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
                   '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
                   '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
                   '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
                   '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>'
                   '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
                   "</styleSheet>")
        for i, (_, headers, rows) in enumerate(sheets):
            z.writestr(f"xl/worksheets/sheet{i+1}.xml", _sheet_xml(headers, rows, rtl))
    return buf.getvalue()


def read_back(data: bytes) -> list[list[list[str]]]:
    """For tests: every sheet as rows of text, read straight from the XML."""
    import xml.etree.ElementTree as ET
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        k = 1
        while f"xl/worksheets/sheet{k}.xml" in z.namelist():
            root = ET.fromstring(z.read(f"xl/worksheets/sheet{k}.xml"))
            rows = []
            for r in root.find("m:sheetData", ns):
                rows.append(["".join(t.text or "" for t in c.iter(f"{{{ns['m']}}}t")) or (c.findtext("m:v", "", ns)) for c in r])
            out.append(rows)
            k += 1
    return out
