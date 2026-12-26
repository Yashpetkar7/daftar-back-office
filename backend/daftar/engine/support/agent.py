"""Support agent (thin): customer message -> ticket type -> evidence through read tools -> drafted resolution and reply.

It reuses the matcher's results and approval queue, so it adds little new logic. Nothing reaches the
customer: replies are saved as drafts (mail.draft_reply) and fixes wait in the approval queue.
"""
from __future__ import annotations

import re
import uuid

from pydantic import BaseModel, Field
from rapidfuzz import fuzz
from sqlalchemy import and_, select, update

from daftar.common import normalise_digits, now_iso
from daftar.db import dumps, loads, match_sets, proposals, tickets
from daftar.engine.analyst.agent import language_of
from daftar.engine.audit import log
from daftar.mcp_servers.tools import ToolGateway
from daftar.models.gateway import ModelGateway, mock_task
from daftar.packs.schema import Pack

INVOICE_RE = re.compile(r"(?i)\b(INV[-\s]?[0-9OSB]{4,}[A-Z]?)\b|(?:invoice|inv|فاتورة|الفاتورة)\s*(?:no\.?|number|#|رقم)?\s*[:#]?\s*([A-Z]{0,4}-?\d[\w-]{2,})")


class TicketClass(BaseModel):
    ticket_type: str | None
    confidence: float = Field(ge=0, le=1)


@mock_task("classify_ticket", TicketClass)
def _mock_classify(inputs: dict, tier: str) -> dict:
    text = normalise_digits(inputs["text"]).lower()
    best, score, second = None, 0.0, 0.0
    for t in inputs["ticket_types"]:
        s = 0.0
        for kw in t["keywords"]:
            if kw.lower() in text:
                s += 1 + len(kw) / 20
        if s > score:
            best, second, score = t["id"], score, s
        elif s > second:
            second = s
    if score == 0:
        return {"ticket_type": None, "confidence": 0.0}
    return {"ticket_type": best, "confidence": round(min(0.99, 0.5 + (score - second) / (score + 1e-9) / 2), 3)}


def find_invoice_number(text: str) -> str | None:
    t = normalise_digits(text)
    m = INVOICE_RE.search(t)
    if not m:
        return None
    v = (m.group(1) or m.group(2)).replace(" ", "").upper()
    return v


def handle_ticket(conn, ws: dict, pack: Pack, text: str, user_id: str, gateway: ModelGateway, customer_id: str | None = None) -> dict:
    if not text or len(text) > 4000:
        raise ValueError("ticket text must be 1-4000 characters")
    lang = language_of(text)
    tg = ToolGateway(conn, ws["id"])
    res = gateway.call("classify_ticket", {"text": text, "ticket_types": [{"id": t.id, "keywords": t.keywords, "label": t.label}
                                                                          for t in pack.tickets]}, workspace_id=ws["id"])
    ttype = res.output["ticket_type"]
    inv_no = find_invoice_number(text)
    tid = "T-" + uuid.uuid4().hex[:8].upper()
    tg.call("support", "crm.log_ticket", {"ticket_id": tid, "text": text, "language": lang, "ticket_type": ttype,
                                          "invoice_number": inv_no, "customer_id": customer_id})
    out = {"ticket_id": tid, "ticket_type": ttype, "confidence": res.output["confidence"], "invoice_number": inv_no, "language": lang,
           "confirmed": False, "proposals": [], "reply_draft": None, "status": "needs_human"}
    if ttype is None or inv_no is None:
        out["note"] = "could not tell the complaint type or the invoice number; a person needs to read it"
        _save(conn, ws, tid, out)
        return out
    inv = tg.call("support", "erp.get_invoice", {"invoice_number": inv_no})
    if not inv.get("found"):
        out["note"] = f"invoice {inv_no} not found"
        _save(conn, ws, tid, out)
        return out
    t = pack.ticket(ttype)
    set_id = inv.get("set_id")
    srow = conn.execute(select(match_sets).where(match_sets.c.id == set_id)).mappings().first() if set_id else None
    ev = loads(srow["results_json"], {}) if srow else {}
    confirming = [r for r in ev.get("results", []) if not r["passed"] and not r.get("unknown") and r["check_id"] in t.checks]
    cust = (inv.get("invoice") or {}).get("customer_id") or (srow["customer_id"] if srow else None) or customer_id
    if cust:
        conn.execute(update(tickets).where(tickets.c.id == tid).values(customer_id=cust))
    if not confirming:
        out["status"] = "not_confirmed"
        out["note"] = "our documents do not show this problem; a person should check with the customer"
        body = ("Dear customer, thank you for your message about invoice {inv}. Our delivery records do not show this issue yet; "
                "a colleague will review it and get back to you.") if lang != "ar" else \
               "عميلنا العزيز، شكرًا لرسالتكم بخصوص الفاتورة {inv}. سجلاتنا لا تظهر هذه المشكلة حتى الآن، وسيراجعها أحد الزملاء ويعود إليكم."
        d = tg.call("support", "mail.draft_reply", {"customer_id": cust, "subject": f"Invoice {inv_no}", "body": body.format(inv=inv_no)})
        out["reply_draft"] = d["draft_id"]
        _save(conn, ws, tid, out)
        return out
    out["confirmed"] = True
    props = conn.execute(select(proposals).where(and_(proposals.c.set_id == set_id, proposals.c.status.in_(["pending", "approved", "written"]),
                                                      proposals.c.action_id.in_(t.resolutions)))).mappings().all()
    out["proposals"] = [p["id"] for p in props]
    amount = next((p["amount"] for p in props if p["amount"]), "0.00")
    detail = ("؛ " if lang == "ar" else "; ").join((r["detail_ar"] if lang == "ar" else r["detail_en"]) for r in confirming if r.get("detail_en"))[:300]
    from daftar.db import customers as cust_t
    crow = conn.execute(select(cust_t).where(and_(cust_t.c.workspace_id == ws["id"], cust_t.c.id == cust))).mappings().first() if cust else None
    cname = (crow["name_ar"] if lang == "ar" else crow["name_en"]) if crow else ("العميل" if lang == "ar" else "customer")
    tmpl = t.reply.get(lang) or t.reply.get("en") or "{detail}"
    body = tmpl.format(customer=cname, invoice_number=inv_no, detail=detail, amount=amount)
    d = tg.call("support", "mail.draft_reply", {"customer_id": cust, "subject": f"Invoice {inv_no}", "body": body,
                                                "proposal_id": out["proposals"][0] if out["proposals"] else None})
    out["reply_draft"] = d["draft_id"]
    out["reply_text"] = body
    out["status"] = "awaiting_approval" if any(p["status"] == "pending" for p in props) else ("resolved" if props else "needs_human")
    _save(conn, ws, tid, out)
    return out


def _save(conn, ws, tid, out):
    conn.execute(update(tickets).where(tickets.c.id == tid).values(status=out["status"], resolution_json=dumps(out)))
    log(conn, ws["id"], "agent:support", "ticket_handled", "ticket", tid, {k: out[k] for k in ("ticket_type", "status", "confirmed", "proposals")})
