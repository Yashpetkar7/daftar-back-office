"""Audit log and state machines.

Every state change goes through `transition`, which checks the move is allowed and writes exactly
one audit entry in the same transaction (INVARIANTS rule 10), sealed into a hash chain (engine/audit_seal.py).
The audit table is append-only: nothing in the code updates audit rows, and only removing a whole public-demo
workspace deletes them.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import insert, select, update
from sqlalchemy.engine import Connection

from daftar.common import now_iso
from daftar.db import audit, documents, dumps, learned_rules, match_sets, proposals, reminder_drafts

DOC_TRANSITIONS = {None: {"received"}, "received": {"extracted", "failed"}, "extracted": {"linked"}, "linked": {"linked"}}
SET_TRANSITIONS = {
    None: {"linked"},
    "linked": {"linked", "checked"},
    "checked": {"matched", "exception"},
    "matched": {"linked"},
    "exception": {"fix_proposed", "linked"},
    "fix_proposed": {"approved", "rejected", "linked"},
    "approved": {"written"},
    "rejected": {"linked"},
    "written": set(),
}
PROPOSAL_TRANSITIONS = {
    None: {"pending"},
    "pending": {"approved", "rejected", "superseded", "blocked"},
    "approved": {"written", "failed"},
}
RULE_TRANSITIONS = {  # a learned rule: suggested by code, live only after a person approves it
    None: {"suggested"},
    "suggested": {"live", "declined"},
    "live": {"retired"},
}
REMINDER_TRANSITIONS = {  # a payment reminder is only ever a draft; a person sends it themselves and says so
    None: {"draft"},
    "draft": {"draft", "marked_sent", "dismissed"},
}
_TABLES = {"document": (documents, DOC_TRANSITIONS), "set": (match_sets, SET_TRANSITIONS),
           "proposal": (proposals, PROPOSAL_TRANSITIONS), "rule": (learned_rules, RULE_TRANSITIONS),
           "reminder": (reminder_drafts, REMINDER_TRANSITIONS)}


class TransitionError(RuntimeError):
    pass


def log(conn: Connection, workspace_id: str, actor: str, kind: str, entity: str, entity_id: str,
        detail: dict | None = None, from_state: str | None = None, to_state: str | None = None,
        pack_version: str | None = None) -> None:
    row = dict(workspace_id=workspace_id, ts=now_iso(), actor=actor, kind=kind, entity=entity, entity_id=entity_id,
               from_state=from_state, to_state=to_state, detail_json=dumps(detail or {}), pack_version=pack_version)
    res = conn.execute(insert(audit).values(**row))
    from daftar.engine.audit_seal import seal  # the seal goes in the same transaction as the entry
    seal(conn, {**row, "seq": res.inserted_primary_key[0]})


def current_state(conn: Connection, entity: str, entity_id: str) -> str | None:
    table, _ = _TABLES[entity]
    row = conn.execute(select(table.c.state if entity != "proposal" else table.c.status).where(table.c.id == entity_id)).first()
    return row[0] if row else None


def transition(conn: Connection, workspace_id: str, entity: str, entity_id: str, to_state: str, actor: str,
               detail: dict | None = None, pack_version: str | None = None, values: dict[str, Any] | None = None) -> None:
    """Move an existing row to `to_state` (and set `values`), writing one audit entry."""
    table, allowed = _TABLES[entity]
    col = "status" if entity == "proposal" else "state"
    frm = current_state(conn, entity, entity_id)
    if frm is None:
        raise TransitionError(f"{entity} {entity_id} does not exist")
    if to_state not in allowed.get(frm, set()):
        raise TransitionError(f"{entity} {entity_id}: {frm} -> {to_state} is not allowed")
    vals = dict(values or {})
    vals[col] = to_state
    if entity == "set":
        vals["updated_at"] = now_iso()
    conn.execute(update(table).where(table.c.id == entity_id).values(**vals))
    log(conn, workspace_id, actor, "state", entity, entity_id, detail, frm, to_state, pack_version)


def create_with_state(conn: Connection, workspace_id: str, entity: str, row: dict, to_state: str, actor: str,
                      detail: dict | None = None, pack_version: str | None = None) -> None:
    table, allowed = _TABLES[entity]
    if to_state not in allowed[None]:
        raise TransitionError(f"{entity}: cannot start in {to_state}")
    col = "status" if entity == "proposal" else "state"
    conn.execute(insert(table).values(**{**row, col: to_state}))
    log(conn, workspace_id, actor, "state", entity, row["id"], detail, None, to_state, pack_version)
