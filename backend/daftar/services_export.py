"""Excel exports of the exceptions list, the approvals and the audit log.

Each export is what the screen shows, as rows a person can filter and sort: order numbers as printed, people by name,
amounts as numbers, dates as written. Read-only; the export itself is written to the audit log (who took what), so a
copy that leaves the building leaves a trace. Text from papers stays text (engine/xlsx never writes formulas).
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from sqlalchemy import and_, desc, func, select
from sqlalchemy.engine import Connection

from daftar.common import now_iso
from daftar.db import audit, audit_seals, customers, loads, match_sets, proposals, users
from daftar.engine.audit import log
from daftar.engine.xlsx import workbook
from daftar.services import ServiceError, audit_labels, order_number_of_set, user_role, ws_pack
from daftar.services_notes import owners_and_counts

KINDS = ("exceptions", "approvals", "audit")
PROBLEM_STATES = ("exception", "fix_proposed", "rejected")


def _num(x):
    try:
        return Decimal(str(x)) if x not in (None, "") else None
    except InvalidOperation:
        return x


def _names(conn, ws_id):
    return {u["id"]: u["name"] for u in conn.execute(select(users.c.id, users.c.name).where(users.c.workspace_id == ws_id)).mappings()}


def exceptions_rows(conn: Connection, ws_id: str, lang: str = "en") -> tuple[list[str], list[list]]:
    _, pack = ws_pack(conn, ws_id)
    names, own = _names(conn, ws_id), owners_and_counts(conn, ws_id)
    cust = {c["id"]: c for c in conn.execute(select(customers).where(customers.c.workspace_id == ws_id)).mappings()}
    heads = ["Order", "Customer", "State", "Problems", "What failed", "Fix proposed (AED)", "Owner", "Due", "Notes", "Last change"]
    rows = []
    for s in conn.execute(select(match_sets).where(and_(match_sets.c.workspace_id == ws_id, match_sets.c.state.in_(PROBLEM_STATES)))
                          .order_by(desc(match_sets.c.updated_at))).mappings():
        ev = loads(s["results_json"], {}) or {}
        failed = [r for r in ev.get("results", []) if not r.get("passed")]
        c = cust.get(s["customer_id"] or "", {})
        amt = conn.execute(select(func.max(proposals.c.amount)).where(and_(proposals.c.set_id == s["id"], proposals.c.status == "pending"))).scalar()
        o = own.get(s["id"], {})
        what = "; ".join(r.get("detail_ar" if lang == "ar" else "detail_en") or r.get("check_id", "") for r in failed)
        rows.append([order_number_of_set(conn, s["id"]) or s["link_key"], c.get("name_ar" if lang == "ar" else "name_en") or c.get("name_en"),
                     s["state"], len(failed), what, _num(amt), o.get("owner_name"), o.get("due_date"), o.get("notes", 0), s["updated_at"]])
    return heads, rows


def approvals_rows(conn: Connection, ws_id: str, lang: str = "en") -> tuple[list[str], list[list]]:
    _, pack = ws_pack(conn, ws_id)
    names = _names(conn, ws_id)
    heads = ["Asked on", "Order", "Fix", "Amount (AED)", "Status", "Asked by", "Approver", "Decided on", "Reason", "Note"]
    rows = []
    for p in conn.execute(select(proposals).where(proposals.c.workspace_id == ws_id).order_by(desc(proposals.c.created_at))).mappings():
        try:
            fix = pack.action(p["action_id"]).label.get(lang) or pack.action(p["action_id"]).label.get("en")
        except Exception:
            fix = p["action_id"]
        rows.append([p["created_at"], order_number_of_set(conn, p["set_id"]) if p["set_id"] else None, fix, _num(p["amount"]), p["status"],
                     names.get(p["requested_by"] or "", p["requested_by"]), names.get(p["approver"] or "", p["approver"]), p["decided_at"],
                     p["reason_ar"] if lang == "ar" and p["reason_ar"] else p["reason_en"], p["decision_note"]])
    return heads, rows


def audit_rows(conn: Connection, ws_id: str, lang: str = "en") -> tuple[list[str], list[list]]:
    names = _names(conn, ws_id)
    rows_db = conn.execute(select(audit).where(audit.c.workspace_id == ws_id).order_by(audit.c.seq)).mappings().all()
    labels = audit_labels(conn, ws_id, [(r["entity"], r["entity_id"]) for r in rows_db])
    seals = dict(conn.execute(select(audit_seals.c.seq, audit_seals.c.hash).where(audit_seals.c.workspace_id == ws_id)).all())
    heads = ["#", "When (UTC)", "Who", "What", "On", "Name", "From", "To", "Details", "Seal"]
    rows = [[r["seq"], r["ts"], names.get(r["actor"] or "", r["actor"]), r["kind"], r["entity"], labels.get((r["entity"], r["entity_id"])) or r["entity_id"],
             r["from_state"], r["to_state"], r["detail_json"], seals.get(r["seq"])] for r in rows_db]
    return heads, rows


_BUILD = {"exceptions": ("Exceptions", exceptions_rows), "approvals": ("Approvals", approvals_rows), "audit": ("Audit log", audit_rows)}


def export(conn: Connection, ws_id: str, kind: str, user_id: str, lang: str = "en") -> tuple[str, bytes]:
    """requires: a workspace user, kind in KINDS. ensures: a .xlsx file and one audit entry naming who took it."""
    if kind not in KINDS:
        raise ServiceError(f"nothing to export called {kind}")
    user_role(conn, ws_id, user_id)
    title, build = _BUILD[kind]
    heads, rows = build(conn, ws_id, "ar" if lang == "ar" else "en")
    data = workbook([(title, heads, rows)], rtl=(lang == "ar"))
    log(conn, ws_id, user_id, "export", "workspace", ws_id, {"what": kind, "rows": len(rows)})
    return f"daftar-{kind}-{now_iso()[:10]}.xlsx", data
