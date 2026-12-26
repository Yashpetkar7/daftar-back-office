"""API for the audit log tamper check."""
from __future__ import annotations

from fastapi import APIRouter, Query

from daftar.engine.audit_seal import verify

router = APIRouter()


def _tx():
    from daftar.api.app import tx
    return tx()


@router.get("/api/workspaces/{ws_id}/audit/check")
def check(ws_id: str, saved_head: str | None = Query(None, min_length=64, max_length=64, pattern="^[0-9a-fA-F]{64}$")):
    with _tx() as conn:
        from daftar.services import get_workspace
        get_workspace(conn, ws_id)
        return verify(conn, ws_id, saved_head)
