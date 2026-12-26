"""API for Excel exports (exceptions, approvals, audit log)."""
from __future__ import annotations

from fastapi import APIRouter, Header, Query
from fastapi.responses import Response

from daftar import services_export as exp

router = APIRouter()
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _tx():
    from daftar.api.app import tx
    return tx()


def _user(conn, ws_id, x_user_id):
    from daftar.api.app import _user as u
    return u(conn, ws_id, x_user_id)


@router.get("/api/workspaces/{ws_id}/export/{kind}")
def export(ws_id: str, kind: str, lang: str = Query("en", pattern="^(en|ar)$"), x_user_id: str | None = Header(None)):
    with _tx() as conn:
        name, data = exp.export(conn, ws_id, kind, _user(conn, ws_id, x_user_id), lang)
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{name}"',
                                                    "Access-Control-Expose-Headers": "Content-Disposition"})
