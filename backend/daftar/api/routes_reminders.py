"""API for payment reminder drafts (drafts only; Daftar never sends them)."""
from __future__ import annotations

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field

from daftar import services_reminders as rem

router = APIRouter()


def _tx():
    from daftar.api.app import tx
    return tx()


def _user(conn, ws_id, x_user_id):
    from daftar.api.app import _user as u
    return u(conn, ws_id, x_user_id)


class DraftIn(BaseModel):
    customer_id: str = Field(min_length=1, max_length=64)
    language: str = Field("en", pattern="^(en|ar)$")
    tone: str | None = Field(None, pattern="^(polite|firm|final)$")


class EditIn(BaseModel):
    subject: str | None = Field(None, max_length=200)
    body: str | None = Field(None, max_length=rem.MAX_BODY)


class MarkIn(BaseModel):
    outcome: str = Field(pattern="^(marked_sent|dismissed)$")


@router.get("/api/workspaces/{ws_id}/reminders/overdue")
def overdue(ws_id: str):
    with _tx() as conn:
        return rem.overdue(conn, ws_id)


@router.get("/api/workspaces/{ws_id}/reminders")
def drafts(ws_id: str, state: str | None = None):
    with _tx() as conn:
        return rem.list_drafts(conn, ws_id, state)


@router.post("/api/workspaces/{ws_id}/reminders")
def make(ws_id: str, body: DraftIn, x_user_id: str | None = Header(None)):
    with _tx() as conn:
        return rem.draft(conn, ws_id, _user(conn, ws_id, x_user_id), body.customer_id, body.language, body.tone)


@router.patch("/api/workspaces/{ws_id}/reminders/{rid}")
def edit(ws_id: str, rid: str, body: EditIn, x_user_id: str | None = Header(None)):
    with _tx() as conn:
        return rem.edit(conn, ws_id, rid, _user(conn, ws_id, x_user_id), body.subject, body.body)


@router.post("/api/workspaces/{ws_id}/reminders/{rid}/mark")
def mark(ws_id: str, rid: str, body: MarkIn, x_user_id: str | None = Header(None)):
    with _tx() as conn:
        return rem.mark(conn, ws_id, rid, _user(conn, ws_id, x_user_id), body.outcome)
