"""Render a generated text document as a real PDF, the way an office program would print it.

Used for test fixtures and the demo: LibreOffice (free) lays the page out with proper right-to-left handling,
so Arabic and bilingual PDFs come out as real tools make them. Needs `soffice` on PATH; nothing else.
"""
from __future__ import annotations

import html
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ARABIC = re.compile(r"[\u0600-\u06FF]")


def soffice() -> str | None:
    return shutil.which("soffice") or shutil.which("libreoffice")


def to_html(text: str) -> str:
    lines = text.splitlines()
    rtl = len(ARABIC.findall(text)) > len(re.findall(r"[A-Za-z]", text))
    out, table = [], []

    def flush():
        if table:
            rows = [r for r in table if not re.fullmatch(r"\|?[\s|:-]+\|?", r)]
            cells = [[html.escape(c.strip()).replace(" ", "&nbsp;") for c in r.strip().strip("|").split("|")] for r in rows]
            body = "".join("<tr>" + "".join(f"<td dir='auto'>{c}</td>" for c in row) + "</tr>" for row in cells)
            out.append(f"<table border='1' cellspacing='0' cellpadding='3'>{body}</table>")
            table.clear()

    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.lstrip().startswith("|"):
            table.append(ln)
            i += 1
            continue
        flush()
        # a space-aligned table (header, a line of dashes, rows) is printed as a real table, as an office program would
        if i + 1 < len(lines) and re.fullmatch(r"\s*-{10,}\s*", lines[i + 1]) and re.search(r"\S\s{2,}\S", ln):
            rows = [ln]
            i += 2
            while i < len(lines) and lines[i].strip():
                rows.append(lines[i])
                i += 1
            table.extend("|" + "|".join(re.split(r"\s{2,}", r.strip())) + "|" for r in rows)
            flush()
            continue
        out.append(f"<p dir='auto' style='margin:0;white-space:pre'>{html.escape(ln) or '&nbsp;'}</p>")
        i += 1
    flush()
    d = "rtl" if rtl else "ltr"
    return ("<html dir='" + d + "'><head><meta charset='utf-8'><style>@page{size:A4 landscape;margin:12mm}"
            "body{font-family:'DejaVu Sans';font-size:8pt} td{white-space:nowrap}</style></head>"
            f"<body>{''.join(out)}</body></html>")


def render_pdf(text: str, out: Path, timeout: int = 120) -> Path:
    exe = soffice()
    if not exe:
        raise RuntimeError("LibreOffice (soffice) is needed to render PDFs")
    out = Path(out)
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / (out.stem + ".html")
        src.write_text(to_html(text), encoding="utf-8")
        subprocess.run([exe, "--headless", f"-env:UserInstallation=file://{tmp}/profile", "--convert-to", "pdf",
                        "--outdir", tmp, str(src)], check=True, capture_output=True, timeout=timeout)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(Path(tmp) / (out.stem + ".pdf")), out)
    return out
