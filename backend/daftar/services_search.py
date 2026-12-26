"""Search everywhere: one box that finds orders, papers, customers, invoices, fixes waiting for approval, tickets and notes.

Read-only, inside one workspace only. Matching ignores case, accents, Arabic letter forms (أ إ آ → ا, ة → ه, ى → ي),
Arabic short vowels and the usual separators, so "lpo2612" finds "LPO-2612-00900X" and "الجزيره" finds "الجزيرة". Each hit says
which screen opens it. Results are capped per kind so one big list can't hide the others.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Iterable

from sqlalchemy import and_, select
from sqlalchemy.engine import Connection

from daftar.db import customers, documents, invoices, loads, match_sets, proposals, set_notes, tickets
from daftar.services import ServiceError, order_number_of_set, ws_pack

PER_KIND = 8
MIN_LEN = 2
_AR = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي", "ؤ": "و", "ئ": "ي", "ـ": ""})
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def norm(s: str | None) -> str:
    """Lower case, Arabic forms folded, vowels and separators dropped. ensures: norm(norm(x)) == norm(x)."""
    if not s:
        return ""
    s = unicodedata.normalize("NFKC", str(s)).translate(_AR).translate(_DIGITS).lower()
    s = re.sub(r"[\s\-_/.,:;#()\[\]'\"]+", "", s)
    # accents and Arabic short vowels are combining marks: drop them all, so the result is the same however it was typed
    s = "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))
    return unicodedata.normalize("NFKC", s).translate(_AR).translate(_DIGITS).lower()


def _hit(q: str, *fields: str | None) -> str | None:
    """The first field that contains the query, for showing why it matched."""
    for f in fields:
        if f and q in norm(f):
            return str(f)
    return None


def _take(it: Iterable[dict]) -> list[dict]:
    out = []
    for x in it:
        out.append(x)
        if len(out) >= PER_KIND + 1:
            break
    return out


def search(conn: Connection, ws_id: str, query: str) -> dict:
    w, pack = ws_pack(conn, ws_id)
    q = norm(query)
    if len(q) < MIN_LEN:
        raise ServiceError(f"type at least {MIN_LEN} letters or digits to search")
    menu = {m.id for m in pack.ui.menu}
    groups: dict[str, list[dict]] = {}

    def doc_label(t: str | None) -> str | None:
        try:
            return pack.documents[t].label.get("en") if t else None
        except Exception:
            return t

    # orders (match sets): the printed order number, the customer, the link key
    cust = {r["id"]: dict(r) for r in conn.execute(select(customers).where(customers.c.workspace_id == ws_id)).mappings()}

    def sets():
        for s in conn.execute(select(match_sets).where(match_sets.c.workspace_id == ws_id).order_by(match_sets.c.updated_at.desc())).mappings():
            c = cust.get(s["customer_id"] or "", {})
            num = order_number_of_set(conn, s["id"]) or s["link_key"]
            why = _hit(q, num, s["link_key"], c.get("name_en"), c.get("name_ar"))
            if why:
                yield {"kind": "order", "id": s["id"], "title": num, "subtitle": (c.get("name_en") or "") + f" · {s['state']}",
                       "match": why, "screen": "exceptions", "state": s["state"]}
    groups["orders"] = _take(sets())

    def docs():
        for d in conn.execute(select(documents.c.id, documents.c.filename, documents.c.doc_type, documents.c.link_key, documents.c.read_json,
                                     documents.c.set_id, documents.c.state).where(documents.c.workspace_id == ws_id)
                              .order_by(documents.c.created_at.desc())).mappings():
            rd = loads(d["read_json"], {}) or {}
            vals = [str((v or {}).get("value")) for v in (rd.get("fields") or {}).values() if isinstance(v, dict) and v.get("value") is not None]
            why = _hit(q, d["filename"], d["link_key"], *vals)
            if why:
                yield {"kind": "paper", "id": d["id"], "title": d["filename"] or d["id"], "subtitle": doc_label(d["doc_type"]) or "",
                       "match": why, "screen": "inbox", "set_id": d["set_id"]}
    groups["papers"] = _take(docs())

    groups["customers"] = _take(
        {"kind": "customer", "id": c["id"], "title": c["name_en"] or c["id"], "subtitle": " · ".join(x for x in (c.get("name_ar"), c.get("emirate"), c.get("trn")) if x),
         "match": why, "screen": "analyst"}
        for c in cust.values() if (why := _hit(q, c["id"], c["name_en"], c["name_ar"], c["trn"])))

    def invs():
        for i in conn.execute(select(invoices).where(invoices.c.workspace_id == ws_id).order_by(invoices.c.invoice_date.desc())).mappings():
            why = _hit(q, i["invoice_number"], i["po_number"])
            if why:
                c = cust.get(i["customer_id"] or "", {})
                yield {"kind": "invoice", "id": i["invoice_number"], "title": i["invoice_number"],
                       "subtitle": f"{c.get('name_en') or ''} · AED {i['total']} · due {i['due_date']} · {i['status']}", "match": why,
                       "screen": "reminders" if "reminders" in menu else "analyst"}
    groups["invoices"] = _take(invs())

    def props():
        for p in conn.execute(select(proposals).where(proposals.c.workspace_id == ws_id).order_by(proposals.c.created_at.desc())).mappings():
            num = order_number_of_set(conn, p["set_id"]) if p["set_id"] else None
            try:
                name = pack.action(p["action_id"]).label.get("en")
            except Exception:
                name = p["action_id"]
            why = _hit(q, num, name, p["reason_en"], p["reason_ar"])
            if why:
                yield {"kind": "fix", "id": p["id"], "title": f"{name}{', ' + num if num else ''}", "subtitle": f"AED {p['amount'] or '0'} · {p['status']}",
                       "match": why, "screen": "approvals", "set_id": p["set_id"]}
    groups["fixes"] = _take(props())

    groups["tickets"] = _take(
        {"kind": "ticket", "id": t["id"], "title": (t["text"] or "")[:80], "subtitle": f"{t['ticket_type'] or ''} · {t['status'] or ''}",
         "match": why, "screen": "tickets"}
        for t in conn.execute(select(tickets).where(tickets.c.workspace_id == ws_id).order_by(tickets.c.created_at.desc())).mappings()
        if (why := _hit(q, t["text"], t["invoice_number"])))

    groups["notes"] = _take(
        {"kind": "note", "id": n["id"], "title": n["text"][:80], "subtitle": order_number_of_set(conn, n["set_id"]) or "", "match": n["text"][:80],
         "screen": "exceptions", "set_id": n["set_id"]}
        for n in conn.execute(select(set_notes).where(set_notes.c.workspace_id == ws_id).order_by(set_notes.c.created_at.desc())).mappings()
        if q in norm(n["text"]))

    out = []
    for kind, hits in groups.items():
        hits = [h for h in hits if h["screen"] in menu or h["kind"] == "customer"]
        if hits:
            out.append({"group": kind, "more": len(hits) > PER_KIND, "hits": hits[:PER_KIND]})
    return {"query": query, "groups": out, "total": sum(len(g["hits"]) for g in out)}
