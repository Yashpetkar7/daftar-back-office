"""API for learning from corrections: list suggested and live rules, look for new ones, approve, decline or retire."""
from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from daftar import services as svc
from daftar import services_learning as learn
from daftar.engine.learning.rules import MIN_EVIDENCE

router = APIRouter()


def _tx():
    from daftar.api.app import tx  # the app's one transaction helper
    return tx()


def _user(conn, ws_id, x_user_id):
    from daftar.api.app import _user as u
    return u(conn, ws_id, x_user_id)


@router.get("/api/workspaces/{ws_id}/learning/rules")
def rules(ws_id: str):
    with _tx() as conn:
        svc.get_workspace(conn, ws_id)
        return learn.list_rules(conn, ws_id)


@router.get("/api/workspaces/{ws_id}/learning/decisions")
def decisions(ws_id: str):
    """How many decisions the suggestions can learn from, so the screen can say what is still needed."""
    with _tx() as conn:
        svc.get_workspace(conn, ws_id)
        ds = learn.decisions(conn, ws_id)
        return {"rejected": sum(d.said_no for d in ds), "approved": sum(d.said_yes for d in ds),
                "needed_per_rule": MIN_EVIDENCE}


@router.post("/api/workspaces/{ws_id}/learning/suggest")
def suggest(ws_id: str, x_user_id: str | None = Header(None)):
    with _tx() as conn:
        u = _user(conn, ws_id, x_user_id)
        return {"new": learn.suggest_rules(conn, ws_id, f"agent:learner (asked by {u})")}


class RuleDecision(BaseModel):
    decision: str = Field(pattern="^(approve|decline|retire)$")
    note: str | None = Field(default=None, max_length=1000)


@router.post("/api/workspaces/{ws_id}/learning/rules/{rule_id}")
def decide(ws_id: str, rule_id: str, body: RuleDecision, x_user_id: str | None = Header(None)):
    with _tx() as conn:
        u = _user(conn, ws_id, x_user_id)
        try:
            return learn.decide_rule(conn, ws_id, rule_id, u, body.decision, body.note)
        except svc.ServiceError as e:
            raise HTTPException(403 if "only the owner" in str(e) else 409, str(e))
