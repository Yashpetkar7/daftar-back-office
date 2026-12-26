"""PDFs that contain text are read like text files: same fields, same order, same matching result.

Fixtures are real PDFs printed by LibreOffice from generated documents (daftar/gen/pdf.py), one English and one
Arabic order (purchase order, delivery note, tax invoice), so the test needs no PDF tools of its own.
"""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from daftar.engine.reader.pdf_text import PdfError, pdf_to_text
from daftar.engine.reader.pipeline import read_document
from daftar.models.gateway import ModelGateway
from daftar.packs.loader import get_pack

FIX = Path(__file__).parent / "fixtures" / "pdf"
NAMES = sorted(p.stem for p in FIX.glob("*.pdf"))
PACK = get_pack("pharma_distributor")
KEYS = ["po_number", "invoice_number", "dn_number", "order_date", "invoice_date", "delivery_date", "due_date",
        "buyer_trn", "seller_trn", "subtotal", "vat_total", "total"]


def _read(text):
    r = read_document(text, PACK, ModelGateway(), {})
    return r["doc_type"], {k: (v or {}).get("value") for k, v in r["fields"].items()}, \
        [{k: (v or {}).get("value") for k, v in ln.items()} for ln in r["lines"]]


@pytest.mark.parametrize("name", NAMES)
def test_a_text_pdf_reads_the_same_as_its_text(name):
    pdf = pdf_to_text((FIX / f"{name}.pdf").read_bytes())
    assert pdf.has_text and pdf.pages == 1
    t_type, t_fields, t_lines = _read((FIX / f"{name}.txt").read_text(encoding="utf-8"))
    p_type, p_fields, p_lines = _read(pdf.text)
    assert p_type == t_type
    for k in KEYS:
        assert p_fields.get(k) == t_fields.get(k), (name, k, p_fields.get(k), t_fields.get(k))
    assert p_lines == t_lines, name


def test_arabic_pages_come_out_right_to_left():
    pdf = pdf_to_text((FIX / "02_INV_S00901X.pdf").read_bytes())
    assert pdf.rtl_lines > 5
    assert "رقم الفاتورة: INV-26000901X" in pdf.text and "الإجمالي شامل الضريبة: 4,583.00" in pdf.text


def test_every_character_returned_was_printed():
    """Nothing is invented: apart from spaces and table bars, the output uses only characters from the source."""
    for name in NAMES:
        src = set((FIX / f"{name}.txt").read_text(encoding="utf-8"))
        out = set(pdf_to_text((FIX / f"{name}.pdf").read_bytes()).text) - set(" |-\n")
        assert out <= src, (name, out - src)


def test_a_scan_without_text_is_reported_not_guessed():
    blank = (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj 2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj "
             b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF")
    r = pdf_to_text(blank)
    assert not r.has_text and r.text == "" and "scan" in r.notes[0]


@pytest.mark.parametrize("data", [b"", b"hello", b"%PDF-1.4 broken", b"\x89PNG\r\n\x1a\n"])
def test_a_file_that_is_not_a_readable_pdf_is_refused(data):
    with pytest.raises(PdfError):
        pdf_to_text(data)


def test_pdfs_go_through_the_upload_and_match_like_text(generated):
    from daftar.api.app import app
    c = TestClient(app)
    out = {}
    for kind in ("pdf", "txt"):
        ws = c.post("/api/workspaces", json={"name": kind, "pack_id": "pharma_distributor"}).json()["id"]
        H = {"X-User-Id": f"{ws}:clerk"}
        for name in NAMES:
            f = FIX / f"{name}.{kind}"
            r = c.post(f"/api/workspaces/{ws}/documents/file", headers=H,
                       files={"file": (f.name, f.read_bytes(), "application/pdf" if kind == "pdf" else "text/plain")})
            assert r.status_code == 200, r.text
            assert r.json().get("state") == "extracted", r.json()
        res = c.post(f"/api/workspaces/{ws}/process", headers=H).json()
        out[kind] = sorted((r["state"], tuple(r.get("failed", []))) for r in res)
    assert out["pdf"] == out["txt"] and len(out["pdf"]) == 2


def test_a_scanned_pdf_upload_says_what_is_missing(generated):
    from daftar.api.app import app
    c = TestClient(app)
    ws = c.post("/api/workspaces", json={"name": "scan", "pack_id": "pharma_distributor"}).json()["id"]
    blank = (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj 2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj "
             b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF")
    r = c.post(f"/api/workspaces/{ws}/documents/file", headers={"X-User-Id": f"{ws}:clerk"},
               files={"file": ("scan.pdf", blank, "application/pdf")})
    assert r.status_code == 422 and "scan" in r.json()["detail"]
