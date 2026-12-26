"""Text out of a PDF that contains text (not a scan), free and local, for the same reader that reads .txt files.

PDF text is a set of glyphs placed on a page; reading order is not stored. This module rebuilds lines from glyph
positions (pdfminer.six), and handles right-to-left lines: Arabic is read from right to left, while numbers and
Latin codes inside an Arabic line keep their left-to-right order. Wide gaps become " | " so table rows reach the
reader as pipe tables, the shape it already reads.

Scanned pages carry no text; they are reported as such and wait for the hosted vision model.
Contract:
  requires: PDF bytes (at most MAX_PAGES pages, not encrypted)
  ensures:  every character returned was printed on the page, apart from spaces, table bars and the dashes that
            mark a table's header row; a PDF without text
            returns has_text=False and no text.
"""
from __future__ import annotations

import io
import re
import unicodedata
from dataclasses import dataclass, field

MAX_PAGES = 20
ARABIC = re.compile(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")
LATIN_OR_DIGIT = re.compile(r"[A-Za-z0-9\u0660-\u0669\u06F0-\u06F9]")


class PdfError(ValueError):
    pass


@dataclass
class PdfText:
    text: str
    pages: int
    has_text: bool
    rtl_lines: int = 0
    notes: list[str] = field(default_factory=list)


@dataclass
class _Glyph:
    ch: str
    x0: float
    x1: float
    y: float
    size: float


def _glyphs(page) -> list[_Glyph]:
    from pdfminer.layout import LTAnno, LTChar

    out: list[_Glyph] = []

    def walk(obj):
        if isinstance(obj, LTChar):
            t = re.sub(r"\(cid:\d+\)", "", obj.get_text() or "")  # a glyph with no known letter: never guess one
            if obj.x1 - obj.x0 < 0.05 * (obj.size or 1.0) and not re.fullmatch(r"[\u064B-\u065F\u0670]+", t):
                t = ""  # a zero-width glyph is a mark; one that claims to be a letter has a broken map in the PDF
            if t and not t.isspace():
                out.append(_Glyph(t, obj.x0, obj.x1, round((obj.y0 + obj.y1) / 2, 1), obj.size or 1.0))
        elif isinstance(obj, LTAnno):
            return
        elif hasattr(obj, "__iter__"):
            for o in obj:
                walk(o)
    walk(page)
    return out


def _lines(glyphs: list[_Glyph]) -> list[list[_Glyph]]:
    """Group glyphs whose vertical middles are within a third of the font size."""
    rows: list[list[_Glyph]] = []
    for g in sorted(glyphs, key=lambda g: -g.y):
        for r in rows:
            if abs(r[0].y - g.y) <= max(1.5, 0.35 * g.size):
                r.append(g)
                break
        else:
            rows.append([g])
    return rows


def _is_rtl(row: list[_Glyph], page_rtl: bool, left: float, right: float) -> bool:
    """The direction a line was written in. A paragraph starts at its margin: left for English, right for Arabic, so
    a line that hugs the right margin and not the left one is right-to-left. A line that fills the width, such as a
    table row, follows the page. On an Arabic page every line runs from the right (some programs print Arabic
    paragraphs flush left)."""
    if page_rtl:  # an Arabic page: every line runs from the right, whatever its alignment
        return True
    if not any(ARABIC.search(g.ch) for g in row):
        return False
    size = sorted(g.size for g in row)[len(row) // 2]
    gap_left = min(g.x0 for g in row) - left
    gap_right = right - max(g.x1 for g in row)
    return gap_right + 2 * size < gap_left


@dataclass
class _Cell:
    x0: float
    x1: float
    text: str


def _cells(row: list[_Glyph], rtl: bool) -> list[_Cell]:
    """Glyphs of one line in reading order, cut into cells at wide gaps; small gaps become spaces."""
    row = sorted(row, key=lambda g: (-g.x1 if rtl else g.x0))
    size = sorted(g.size for g in row)[len(row) // 2]
    cells: list[list[_Glyph]] = [[]]
    seps: list[list[str]] = [[]]
    prev = None
    for g in row:
        if prev is not None:
            gap = (prev.x0 - g.x1) if rtl else (g.x0 - prev.x1)
            if gap > 0.45 * size:
                cells.append([])
                seps.append([])
            elif gap > 0.15 * size:
                seps[-1].append(" ")
                cells[-1].append(_Glyph(" ", g.x0, g.x0, g.y, g.size))
        cells[-1].append(g)
        prev = g
    out = []
    for c in cells:
        # a ligature glyph (لا) carries two letters in reading order: keep it whole while runs are turned around
        keep = {chr(0xE000 + k): g.ch for k, g in enumerate(x for x in c if len(x.ch) > 1)}
        back = {v: k for k, v in keep.items()}
        it = iter(keep)
        t = "".join((next(it) if len(g.ch) > 1 else g.ch) for g in c)
        t = _restore_ltr_runs(t) if rtl else _restore_rtl_runs(t)
        if rtl:  # some programs set the percent sign on the far side of the number in Arabic text: "%5" is "5%"
            t = re.sub(r"(?<![\w.])%(\d+(?:\.\d+)?)(?![\w.])", r"\1%", t)
        for k, v in keep.items():
            t = t.replace(k, v)
        out.append(_Cell(min(g.x0 for g in c), max(g.x1 for g in c), t))
    return out


def _merge_wrapped_cells(rows: list[tuple[float, float, list[_Cell]]]) -> list[tuple[float, float, list[_Cell]]]:
    """A table cell whose text wraps puts its lines just above and below its row. Put them back into that row,
    in the column they sit under (the header row gives the columns)."""
    out = [list(r[2]) for r in rows]
    used = set()
    header = None
    for i, (y, h, cells) in enumerate(rows):
        if len(cells) >= 3 and (header is None or len(cells) >= len(rows[header][2])):
            header = i
        ref = header
        first = i == 0 or len(rows[i - 1][2]) < 3
        nxt = next((k for k in range(i + 1, min(len(rows), i + 4)) if len(rows[k][2]) >= 3), None)
        if first and len(cells) >= 3 and nxt is not None and len(rows[nxt][2]) > len(cells):
            ref = nxt  # the first row of a table with a wrapped cell: its columns come from the row under it
        if ref is None or i == ref or len(cells) < 3 or len(cells) >= len(rows[ref][2]):
            continue
        cols = rows[ref][2]
        for j in (i - 1, i + 1):
            if not (0 <= j < len(rows)) or j in used or j == ref or len(rows[j][2]) > 2 or abs(rows[j][0] - y) > 1.6 * h:
                continue
            parts = rows[j][2]
            c = _Cell(min(p.x0 for p in parts), max(p.x1 for p in parts), " ".join(p.text for p in parts))
            overlap = [min(c.x1, hc.x1) - max(c.x0, hc.x0) for hc in cols]
            col = max(range(len(cols)), key=lambda k: overlap[k])
            if overlap[col] <= 0:
                continue
            taken = any(x.x0 < cols[col].x1 and x.x1 > cols[col].x0 for x in out[i])
            if taken:  # second half of a cell already started: add to it
                for x in out[i]:
                    if x.x0 < cols[col].x1 and x.x1 > cols[col].x0:
                        a, b = (c.text, x.text) if j < i else (x.text, c.text)
                        glue = "" if (a[-1:].isdigit() and b[:1].isdigit()) or (a[-1:] in "/-." and b[:1].isalnum()) else " "
                        x.text = a + glue + b
                        break
            else:
                # insert in reading order: position = number of header columns before it that this row has filled
                pos = sum(1 for k in range(col) if any(x.x0 < cols[k].x1 and x.x1 > cols[k].x0 for x in out[i]))
                out[i].insert(pos, _Cell(c.x0, c.x1, c.text))
            used.add(j)
    return [(rows[k][0], rows[k][1], r) for k, r in enumerate(out) if k not in used]


_RUN = re.compile(r"%?[A-Za-z0-9\u0660-\u0669\u06F0-\u06F9][A-Za-z0-9\u0660-\u0669\u06F0-\u06F9.,:/%+\-_#&@ ]*"
                  r"[A-Za-z0-9\u0660-\u0669\u06F0-\u06F9%]|%?[A-Za-z0-9\u0660-\u0669\u06F0-\u06F9]%?")


def _restore_ltr_runs(s: str) -> str:
    """In a right-to-left line read glyph by glyph from the right, numbers and Latin words come out reversed
    ("X10900062-VNI"); turn each such run back."""
    return _RUN.sub(lambda m: m.group(0)[::-1], s)


_AR = "\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF"
_AR_ALL = _AR + "\uE000-\uE0FF"  # with ligature placeholders
_RTL_RUN = re.compile(rf"(?:[0-9\u0660-\u0669\u06F0-\u06F9][0-9\u0660-\u0669\u06F0-\u06F9.,/%\-]*[:\s]*)?"
                      rf"[{_AR_ALL}](?:[{_AR_ALL}\s.,:/()×\-0-9\u0660-\u0669\u06F0-\u06F9]*[{_AR_ALL}])?")


def _restore_rtl_runs(s: str) -> str:
    """In a left-to-right line, Arabic words come out reversed ("ةروتافلا مقر"), and a number written after an
    Arabic label sits on its left. Turn each Arabic run back, then its numbers."""
    return _RTL_RUN.sub(lambda m: _restore_ltr_runs(m.group(0)[::-1]), s)


def _clean(line: str) -> str:
    line = unicodedata.normalize("NFKC", line)  # Arabic presentation forms and ligatures to plain letters
    line = re.sub(r"[ \t]+", " ", line).strip()
    line = re.sub(r"\s+:", ":", line)
    line = re.sub(r"\(\s+", "(", re.sub(r"\s+\)", ")", line))
    return line


def _as_table(line: str) -> str:
    cells = line.split(" | ")
    if len(cells) >= 3 and not all(re.search(r"\S: \S", c) for c in cells):
        return f"| {line} |"
    return "      ".join(cells)  # a few "label: value" pairs side by side are a form line, not a table


def pdf_to_text(data: bytes) -> PdfText:
    """Lines of text in reading order, page by page. Raises PdfError for a file that is not a readable PDF."""
    from pdfminer.high_level import extract_pages
    from pdfminer.pdfdocument import PDFEncryptionError, PDFPasswordIncorrect
    from pdfminer.pdfparser import PDFSyntaxError

    if not data.startswith(b"%PDF"):
        raise PdfError("not a PDF file")
    try:
        pages = list(extract_pages(io.BytesIO(data), maxpages=MAX_PAGES + 1))
    except (PDFEncryptionError, PDFPasswordIncorrect):
        raise PdfError("the PDF is locked with a password")
    except (PDFSyntaxError, Exception) as e:  # pdfminer raises several kinds for broken files
        raise PdfError(f"the PDF could not be opened ({type(e).__name__})")
    if len(pages) > MAX_PAGES:
        raise PdfError(f"the PDF has more than {MAX_PAGES} pages")
    out_lines: list[str] = []
    rtl_lines = 0
    for page in pages:
        gl = _glyphs(page)
        page_rtl = sum(1 for g in gl if ARABIC.search(g.ch)) > sum(1 for g in gl if re.match(r"[A-Za-z]", g.ch))
        rows = []
        left = min((g.x0 for g in gl), default=0.0)
        right = max((g.x1 for g in gl), default=0.0)
        for row in _lines(gl):
            rtl = _is_rtl(row, page_rtl, left, right)
            cells = _cells(row, rtl)
            if rtl and not page_rtl and len(cells) >= 3:  # a table row runs the way its page runs
                rtl, cells = False, _cells(row, False)
            rtl_lines += rtl
            rows.append((row[0].y, sorted(g.size for g in row)[len(row) // 2], cells))
        merged = _merge_wrapped_cells(rows)
        pitches = sorted(a[0] - b[0] for a, b in zip(merged, merged[1:]) if a[0] > b[0])
        pitch = pitches[len(pitches) // 2] if pitches else 0
        prev_y = None
        for y, h, cells in merged:
            line = _clean(" | ".join(c.text for c in cells))
            if not line:
                continue
            if not page_rtl and cells and min(c.x0 for c in cells) - left > 1.5 * h:
                line = "   " + line  # an indented line stays indented: it continues the item above it
            row = _as_table(line) if not line.startswith("   ") else "   " + _as_table(line.strip())
            in_table = row.startswith("| ") and bool(out_lines) and out_lines[-1].startswith("|")
            if prev_y is not None and prev_y - y > 1.6 * pitch and not in_table:  # wider than the usual line gap: a new block
                out_lines.append("")
            if row.startswith("| ") and not (out_lines and out_lines[-1].startswith("|")):
                # first row of a table: mark it as the header, as a text table does
                out_lines.append(row)
                out_lines.append("|" + "---|" * (row.count(" | ") + 1))
            else:
                out_lines.append(row)
            prev_y = y
        # pages follow each other with no blank line: a label at the foot of one page can have its value on the next
    text = "\n".join(out_lines).strip()
    notes = [] if text else ["no text on the pages: this looks like a scan, which needs the hosted vision model"]
    return PdfText(text=text, pages=len(pages), has_text=bool(text), rtl_lines=rtl_lines, notes=notes)
