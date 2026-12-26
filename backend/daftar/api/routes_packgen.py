"""API for the pack builder: draft a pack from uploaded sample papers, edit and re-check it, save it (owner)."""
from __future__ import annotations

from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field

from daftar import services as svc
from daftar import services_packgen as pg
from daftar.engine.reader.pdf_text import PdfError, pdf_to_text

router = APIRouter()
MAX_FILE = 2 * 1024 * 1024


def _a():
    from daftar.api import app as a  # late import: app.py imports this module
    return a


def _err(e: svc.ServiceError):
    msg = str(e)
    return HTTPException(403 if msg.startswith(("only the owner", "saving a pack is off")) else 404 if "not found" in msg else 409, msg)


@router.get("/api/workspaces/{ws_id}/packbuilder/drafts")
def drafts(ws_id: str):
    with _a().tx() as conn:
        return pg.list_drafts(conn, ws_id)


@router.post("/api/workspaces/{ws_id}/packbuilder/draft")
async def draft(ws_id: str, business_name: str = Form(..., max_length=120), files: list[UploadFile] = File(...),
                x_user_id: str | None = Header(None)):
    if len(files) > 8:
        raise HTTPException(413, "at most 8 sample papers")
    samples = []
    for f in files:
        data = await f.read(MAX_FILE + 1)
        if len(data) > MAX_FILE:
            raise HTTPException(413, f"{f.filename}: file too large (2 MB max)")
        name = (f.filename or "").lower()
        if name.endswith(".pdf") or data.startswith(b"%PDF"):
            try:
                p = pdf_to_text(data)
            except PdfError as e:
                raise HTTPException(415, f"{f.filename}: this PDF cannot be read: {e}")
            if not p.has_text:
                raise HTTPException(422, f"{f.filename}: this PDF has no text in it (a scan). Send a text PDF or a .txt file.")
            text = p.text
        elif name.endswith((".txt", ".md", ".csv")):
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                raise HTTPException(415, f"{f.filename}: the file is not UTF-8 text")
        else:
            raise HTTPException(415, f"{f.filename}: send .txt files or PDFs that contain text")
        samples.append({"filename": f.filename, "text": text})
    with _a().tx() as conn:
        u = _a()._user(conn, ws_id, x_user_id)
        try:
            return pg.draft_from_samples(conn, ws_id, u, business_name, samples, _a()._gw(conn))
        except svc.ServiceError as e:
            raise _err(e)


class YamlIn(BaseModel):
    yaml: str = Field(max_length=200_000)


@router.post("/api/workspaces/{ws_id}/packbuilder/drafts/{did}/check")
def check(ws_id: str, did: str, body: YamlIn, x_user_id: str | None = Header(None)):
    with _a().tx() as conn:
        u = _a()._user(conn, ws_id, x_user_id)
        try:
            return pg.check_draft(conn, ws_id, did, u, body.yaml)
        except svc.ServiceError as e:
            raise _err(e)


@router.post("/api/workspaces/{ws_id}/packbuilder/drafts/{did}/save")
def save(ws_id: str, did: str, x_user_id: str | None = Header(None)):
    with _a().tx() as conn:
        u = _a()._user(conn, ws_id, x_user_id)
        try:
            return pg.save_draft(conn, ws_id, did, u)
        except svc.ServiceError as e:
            raise _err(e)
