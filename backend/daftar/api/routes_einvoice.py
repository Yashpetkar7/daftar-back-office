"""HTTP routes for the UAE e-invoice readiness check. Mounted by api/app.py; kept in its own file to merge cleanly."""
from __future__ import annotations

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field

from daftar import services_einvoice as einv

router = APIRouter(prefix="/api/workspaces/{ws_id}/einvoice", tags=["e-invoice"])


def _app():
    from daftar.api import app as a  # late import: app.py imports this module
    return a


@router.get("/profile")
def get_profile(ws_id: str):
    with _app().tx() as conn:
        return einv.get_profile(conn, ws_id)


class ProfileIn(BaseModel):
    changes: dict[str, str | None] = Field(default_factory=dict)


@router.put("/profile")
def put_profile(ws_id: str, body: ProfileIn, x_user_id: str | None = Header(None)):
    a = _app()
    with a.tx() as conn:
        return einv.save_profile(conn, ws_id, a._user(conn, ws_id, x_user_id), body.changes)


class AddressIn(BaseModel):
    address_line: str | None = Field(default=None, max_length=200)
    city: str | None = Field(default=None, max_length=100)


@router.put("/customers/{customer_id}/address")
def put_address(ws_id: str, customer_id: str, body: AddressIn, x_user_id: str | None = Header(None)):
    a = _app()
    with a.tx() as conn:
        return einv.save_address(conn, ws_id, a._user(conn, ws_id, x_user_id), customer_id, body.address_line, body.city)


@router.get("/summary")
def summary(ws_id: str):
    with _app().tx() as conn:
        return einv.summary(conn, ws_id)


@router.get("/documents/{document_id}")
def check_document(ws_id: str, document_id: str):
    with _app().tx() as conn:
        return einv.check_document(conn, ws_id, document_id)
