"""API for search everywhere."""
from __future__ import annotations

from fastapi import APIRouter, Query

from daftar import services_search as srch

router = APIRouter()


def _tx():
    from daftar.api.app import tx
    return tx()


@router.get("/api/workspaces/{ws_id}/search")
def search(ws_id: str, q: str = Query(..., max_length=100)):
    with _tx() as conn:
        return srch.search(conn, ws_id, q)
