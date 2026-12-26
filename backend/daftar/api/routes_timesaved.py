"""API for the time-saved counter and its editable assumptions."""
from __future__ import annotations

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel

from daftar import services_timesaved as ts

router = APIRouter()


def _tx():
    from daftar.api.app import tx
    return tx()


def _user(conn, ws_id, x_user_id):
    from daftar.api.app import _user as u
    return u(conn, ws_id, x_user_id)


class AssumptionsIn(BaseModel):
    order_minutes_by_hand: float | None = None
    order_minutes_with_daftar: float | None = None
    problem_minutes_by_hand: float | None = None
    problem_minutes_with_daftar: float | None = None
    hourly_cost_aed: float | None = None


@router.get("/api/workspaces/{ws_id}/time-saved")
def get_summary(ws_id: str, days: int | None = Query(None, ge=1, le=3650)):
    with _tx() as conn:
        return ts.summary(conn, ws_id, days)


@router.put("/api/workspaces/{ws_id}/time-saved/assumptions")
def put_assumptions(ws_id: str, body: AssumptionsIn, x_user_id: str | None = Header(None)):
    with _tx() as conn:
        ts.set_assumptions(conn, ws_id, _user(conn, ws_id, x_user_id), {k: v for k, v in body.model_dump().items() if v is not None})
        return ts.summary(conn, ws_id)
