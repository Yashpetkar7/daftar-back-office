"""Notes and owners on problem orders: who is handling it, by when, and what was said about it.

Anyone in the workspace can add a note or pick an owner; the owner must be a person in the same workspace. Notes are
plain text (the screen never renders them as HTML) and are never sent anywhere. Every note and every change of owner
writes an audit entry, so the order's history shows who did what.
"""
from __future__ import annotations

import re
import uuid
from datetime import date

from sqlalchemy import and_, delete, desc, select
from sqlalchemy.engine import Connection

from daftar.common import now_iso
from daftar.db import match_sets, set_notes, set_owners, users
from daftar.engine.audit import log
from daftar.services import ServiceError, user_role

MAX_NOTE = 2000


def _set_of(conn: Connection, ws_id: str, set_id: str) -> dict:
    r = conn.execute(select(match_sets).where(and_(match_sets.c.workspace_id == ws_id, match_sets.c.id == set_id))).mappings().first()
    if r is None:
        raise ServiceError("order not found in this workspace")
    return dict(r)


def _names(conn: Connection, ws_id: str) -> dict[str, dict]:
    return {u["id"]: dict(u) for u in conn.execute(select(users).where(users.c.workspace_id == ws_id)).mappings()}


def add_note(conn: Connection, ws_id: str, set_id: str, user_id: str, text: str) -> dict:
    """requires: a workspace user, an order of this workspace, 1 to 2000 characters after trimming."""
    user_role(conn, ws_id, user_id)
    _set_of(conn, ws_id, set_id)
    t = (text or "").replace("\r\n", "\n").strip()
    t = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", t)
    if not t:
        raise ServiceError("a note needs some text")
    if len(t) > MAX_NOTE:
        raise ServiceError(f"a note can be at most {MAX_NOTE} characters")
    nid = "note_" + uuid.uuid4().hex[:10]
    row = {"id": nid, "workspace_id": ws_id, "set_id": set_id, "author": user_id, "text": t, "created_at": now_iso()}
    conn.execute(set_notes.insert().values(**row))
    log(conn, ws_id, user_id, "note", "set", set_id, {"note_id": nid, "chars": len(t)})
    return _note_view(row, _names(conn, ws_id))


def _note_view(r: dict, names: dict) -> dict:
    u = names.get(r["author"], {})
    return {"id": r["id"], "set_id": r["set_id"], "author": r["author"], "author_name": u.get("name"), "author_role": u.get("role"),
            "text": r["text"], "created_at": r["created_at"]}


def list_notes(conn: Connection, ws_id: str, set_id: str) -> list[dict]:
    _set_of(conn, ws_id, set_id)
    names = _names(conn, ws_id)
    rows = conn.execute(select(set_notes).where(and_(set_notes.c.workspace_id == ws_id, set_notes.c.set_id == set_id))
                        .order_by(desc(set_notes.c.created_at), desc(set_notes.c.id))).mappings()
    return [_note_view(dict(r), names) for r in rows]


def set_owner(conn: Connection, ws_id: str, set_id: str, user_id: str, owner: str | None, due_date: str | None = None) -> dict | None:
    """Give the order to a person in this workspace (or to nobody), with an optional due date (YYYY-MM-DD)."""
    user_role(conn, ws_id, user_id)
    _set_of(conn, ws_id, set_id)
    before = get_owner(conn, ws_id, set_id)
    if due_date:
        try:
            date.fromisoformat(due_date)
        except ValueError as e:
            raise ServiceError("the due date must look like 2027-01-15") from e
    if owner is None:
        conn.execute(delete(set_owners).where(and_(set_owners.c.workspace_id == ws_id, set_owners.c.set_id == set_id)))
        log(conn, ws_id, user_id, "owner", "set", set_id, {"from": before and before["owner"], "to": None})
        return None
    names = _names(conn, ws_id)
    if owner not in names:
        raise ServiceError("the owner must be a person in this workspace")
    vals = {"owner": owner, "assigned_by": user_id, "assigned_at": now_iso(), "due_date": due_date or None}
    if before:
        conn.execute(set_owners.update().where(and_(set_owners.c.workspace_id == ws_id, set_owners.c.set_id == set_id)).values(**vals))
    else:
        conn.execute(set_owners.insert().values(workspace_id=ws_id, set_id=set_id, **vals))
    log(conn, ws_id, user_id, "owner", "set", set_id, {"from": before and before["owner"], "to": owner, "due_date": due_date or None})
    return get_owner(conn, ws_id, set_id)


def get_owner(conn: Connection, ws_id: str, set_id: str) -> dict | None:
    r = conn.execute(select(set_owners).where(and_(set_owners.c.workspace_id == ws_id, set_owners.c.set_id == set_id))).mappings().first()
    if not r:
        return None
    names = _names(conn, ws_id)
    o = dict(r)
    o["owner_name"] = names.get(o["owner"], {}).get("name")
    o["assigned_by_name"] = names.get(o["assigned_by"] or "", {}).get("name")
    return o


def owners_and_counts(conn: Connection, ws_id: str) -> dict:
    """For list screens: the owner, due date and note count of every order that has one."""
    names = _names(conn, ws_id)
    out: dict[str, dict] = {}
    for r in conn.execute(select(set_owners).where(set_owners.c.workspace_id == ws_id)).mappings():
        out[r["set_id"]] = {"owner": r["owner"], "owner_name": names.get(r["owner"], {}).get("name"), "due_date": r["due_date"], "notes": 0}
    for (sid,) in conn.execute(select(set_notes.c.set_id).where(set_notes.c.workspace_id == ws_id)):
        out.setdefault(sid, {"owner": None, "owner_name": None, "due_date": None, "notes": 0})["notes"] += 1
    return out
