"""Time-saved counter: how many hours Daftar's checking has saved, with every assumption shown and editable.

Code counts what happened (orders checked, problems found, fixes approved); the minutes per order are the business's
own estimates, shown beside the result and changed by an owner or approver. The defaults are placeholders, labelled as
such, until someone enters the numbers from their own timing (the pilot kit's timing sheet). Nothing here is a model
guess, and the sum is the one the screen prints:

    saved minutes = orders checked × (by hand − with Daftar) + problems found × (by hand − with Daftar)
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import and_, func, select, update
from sqlalchemy.engine import Connection

from daftar.db import audit, dumps, match_sets, proposals, workspaces
from daftar.engine.audit import log
from daftar.services import ServiceError, get_workspace, user_role

DEFAULTS = {"order_minutes_by_hand": 12, "order_minutes_with_daftar": 3, "problem_minutes_by_hand": 25,
            "problem_minutes_with_daftar": 8, "hourly_cost_aed": 0}
LIMITS = {k: (0, 600) for k in DEFAULTS} | {"hourly_cost_aed": (0, 5000)}
EDITORS = {"owner", "approver"}
CHECKED_STATES = ("checked", "matched", "exception", "fix_proposed", "approved", "rejected", "written")
PROBLEM_REACHED = ("exception", "fix_proposed", "approved", "rejected", "written")


def assumptions(conn: Connection, ws_id: str) -> dict:
    s = get_workspace(conn, ws_id)["settings"].get("time_saved") or {}
    a = {k: s.get(k, v) for k, v in DEFAULTS.items()}
    a["are_defaults"] = not s
    a["updated_by"], a["updated_at"] = s.get("_by"), s.get("_at")
    return a


def set_assumptions(conn: Connection, ws_id: str, user_id: str, values: dict) -> dict:
    """requires: owner or approver; every value a number inside its limits; with-Daftar not above by-hand."""
    if user_role(conn, ws_id, user_id) not in EDITORS:
        raise ServiceError("only the owner or an approver can change the time-saved assumptions")
    w = get_workspace(conn, ws_id)
    cur = {k: v for k, v in (w["settings"].get("time_saved") or {}).items() if k in DEFAULTS}
    new = {**DEFAULTS, **cur}
    for k, v in values.items():
        if k not in DEFAULTS:
            raise ServiceError(f"unknown assumption {k}")
        try:
            d = Decimal(str(v))
        except Exception as e:
            raise ServiceError(f"{k} must be a number") from e
        lo, hi = LIMITS[k]
        if not d.is_finite() or d < lo or d > hi:
            raise ServiceError(f"{k} must be between {lo} and {hi}")
        new[k] = float(d) if d != d.to_integral_value() else int(d)
    for kind in ("order", "problem"):
        if new[f"{kind}_minutes_with_daftar"] > new[f"{kind}_minutes_by_hand"]:
            raise ServiceError(f"minutes with Daftar can't be more than by hand ({kind})")
    from daftar.common import now_iso
    settings = {**w["settings"], "time_saved": {**new, "_by": user_id, "_at": now_iso()}}
    conn.execute(update(workspaces).where(workspaces.c.id == ws_id).values(settings_json=dumps(settings)))
    log(conn, ws_id, user_id, "setting", "workspace", ws_id, {"time_saved": new, "before": {**DEFAULTS, **cur}})
    return assumptions(conn, ws_id)


def counts(conn: Connection, ws_id: str, days: int | None = None) -> dict:
    """Orders that got past linking, those that reached a problem, and fixes approved, from the audit log."""
    cond = [audit.c.workspace_id == ws_id, audit.c.entity == "set", audit.c.kind == "state"]
    if days:
        since = (datetime.now(timezone.utc) - timedelta(days=days)).replace(microsecond=0, tzinfo=None).isoformat() + "Z"
        cond.append(audit.c.ts >= since)
    checked = conn.execute(select(func.count(func.distinct(audit.c.entity_id))).where(and_(*cond, audit.c.to_state == "checked"))).scalar() or 0
    problems = conn.execute(select(func.count(func.distinct(audit.c.entity_id))).where(and_(*cond, audit.c.to_state == "exception"))).scalar() or 0
    pc = [proposals.c.workspace_id == ws_id, proposals.c.status.in_(("approved", "written"))]
    if days:
        pc.append(proposals.c.decided_at >= since)
    approved = conn.execute(select(func.count()).select_from(proposals).where(and_(*pc))).scalar() or 0
    return {"orders_checked": int(checked), "problems_found": int(problems), "fixes_approved": int(approved)}


def summary(conn: Connection, ws_id: str, days: int | None = None) -> dict:
    a, c = assumptions(conn, ws_id), counts(conn, ws_id, days)
    per_order = Decimal(str(a["order_minutes_by_hand"])) - Decimal(str(a["order_minutes_with_daftar"]))
    per_problem = Decimal(str(a["problem_minutes_by_hand"])) - Decimal(str(a["problem_minutes_with_daftar"]))
    minutes = c["orders_checked"] * per_order + c["problems_found"] * per_problem
    hours = (minutes / 60).quantize(Decimal("0.1"), ROUND_HALF_UP)
    cost = (hours * Decimal(str(a["hourly_cost_aed"]))).quantize(Decimal("1"), ROUND_HALF_UP) if a["hourly_cost_aed"] else None
    return {"period_days": days, "counts": c, "assumptions": a, "minutes_saved": float(minutes), "hours_saved": float(hours),
            "value_aed": float(cost) if cost is not None else None,
            "formula": (f"{c['orders_checked']} orders × ({a['order_minutes_by_hand']} − {a['order_minutes_with_daftar']}) min + "
                        f"{c['problems_found']} problems × ({a['problem_minutes_by_hand']} − {a['problem_minutes_with_daftar']}) min = "
                        f"{minutes} min = {hours} h")}
