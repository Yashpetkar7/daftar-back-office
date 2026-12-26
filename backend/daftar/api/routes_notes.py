"""API for notes and owners on problem orders."""
from __future__ import annotations

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field

from daftar import services_notes as notes

router = APIRouter()


def _tx():
    from daftar.api.app import tx
    return tx()


def _user(conn, ws_id, x_user_id):
    from daftar.api.app import _user as u
    return u(conn, ws_id, x_user_id)


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=notes.MAX_NOTE)


class OwnerIn(BaseModel):
    owner: str | None = None
    due_date: str | None = Field(default=None, max_length=10)


@router.get("/api/workspaces/{ws_id}/sets/{set_id}/notes")
def list_notes(ws_id: str, set_id: str):
    with _tx() as conn:
        return {"notes": notes.list_notes(conn, ws_id, set_id), "owner": notes.get_owner(conn, ws_id, set_id)}


@router.post("/api/workspaces/{ws_id}/sets/{set_id}/notes")
def add_note(ws_id: str, set_id: str, body: NoteIn, x_user_id: str | None = Header(None)):
    with _tx() as conn:
        return notes.add_note(conn, ws_id, set_id, _user(conn, ws_id, x_user_id), body.text)


@router.put("/api/workspaces/{ws_id}/sets/{set_id}/owner")
def put_owner(ws_id: str, set_id: str, body: OwnerIn, x_user_id: str | None = Header(None)):
    with _tx() as conn:
        return {"owner": notes.set_owner(conn, ws_id, set_id, _user(conn, ws_id, x_user_id), body.owner, body.due_date)}


@router.get("/api/workspaces/{ws_id}/owners")
def owners(ws_id: str):
    with _tx() as conn:
        return notes.owners_and_counts(conn, ws_id)
