"""Payment reminder drafts, in English or Arabic, for customers with overdue invoices.

Drafts only: Daftar never sends a reminder. A person reads it, edits it, sends it from their own mail or WhatsApp, and
then marks it as sent, so the next draft knows. Amounts and days overdue come from the invoices in code, never from a
model. An invoice that is under dispute is left out of the reminder and listed separately, because chasing money the
customer is disputing harms the relationship. No bank details are ever written into a draft (they are a common target
for fraud); the text asks the customer to pay "the usual way".

Tone follows the oldest overdue invoice: polite (up to 30 days), firm (31 to 60), final notice (over 60).
"""
from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import and_, desc, select, text
from sqlalchemy.engine import Connection

from daftar.common import now_iso
from daftar.db import customers, dumps, loads, reminder_drafts, users
from daftar.engine.audit import create_with_state, transition
from daftar.services import ServiceError, get_workspace, user_role

TONES = ("polite", "firm", "final")
MAX_BODY = 4000


def tone_for(days: int) -> str:
    return "polite" if days <= 30 else "firm" if days <= 60 else "final"


def overdue(conn: Connection, ws_id: str) -> list[dict]:
    """Customers with overdue, unpaid invoices: the ones to chase and the disputed ones kept aside."""
    rows = conn.execute(text("SELECT customer_id, customer_name_en, customer_name_ar, invoice_number, due_date, outstanding_aed, "
                             "days_overdue, is_disputed FROM v_ar_aging WHERE workspace_id = :w AND days_overdue > 0 AND outstanding_aed > 0.005 "
                             "ORDER BY days_overdue DESC"), {"w": ws_id}).mappings().all()
    last = {r["customer_id"]: r for r in conn.execute(select(reminder_drafts).where(reminder_drafts.c.workspace_id == ws_id)
                                                        .order_by(desc(reminder_drafts.c.created_at))).mappings()} if rows else {}
    by: dict[str, dict] = {}
    for r in rows:
        c = by.setdefault(r["customer_id"], {"customer_id": r["customer_id"], "name_en": r["customer_name_en"], "name_ar": r["customer_name_ar"],
                                             "invoices": [], "disputed": [], "total_aed": Decimal("0"), "oldest_days": 0})
        inv = {"invoice_number": r["invoice_number"], "due_date": r["due_date"], "outstanding_aed": str(Decimal(str(r["outstanding_aed"])).quantize(Decimal("0.01"))),
               "days_overdue": int(r["days_overdue"])}
        if r["is_disputed"]:
            c["disputed"].append(inv)
            continue
        c["invoices"].append(inv)
        c["total_aed"] += Decimal(inv["outstanding_aed"])
        c["oldest_days"] = max(c["oldest_days"], inv["days_overdue"])
    out = []
    for c in by.values():
        if not c["invoices"] and not c["disputed"]:
            continue
        c["tone"] = tone_for(c["oldest_days"])
        c["total_aed"] = str(c["total_aed"].quantize(Decimal("0.01")))
        prev = last.get(c["customer_id"])
        c["last_reminder"] = {"state": prev["state"], "at": prev["updated_at"] or prev["created_at"]} if prev else None
        out.append(c)
    out.sort(key=lambda c: (-c["oldest_days"], c["name_en"] or ""))
    return out


def _fmt(n: str) -> str:
    d = Decimal(n)
    return f"{d:,.2f}"


def compose(business: str, sender: str, cust_en: str | None, cust_ar: str | None, invoices: list[dict], tone: str, lang: str) -> tuple[str, str]:
    """The draft's subject and body. Pure: same inputs, same text. ensures: every invoice number and amount appears."""
    total = _fmt(str(sum(Decimal(i["outstanding_aed"]) for i in invoices)))
    if lang == "ar":
        lines = "\n".join(f"• فاتورة {i['invoice_number']}، استحقت في {i['due_date']}، المتبقي {_fmt(i['outstanding_aed'])} درهم" for i in invoices)
        name = cust_ar or cust_en or ""
        open_ = {"polite": "نأمل أن تكونوا بخير. نود تذكيركم بلطف بأن الفواتير التالية تجاوزت تاريخ استحقاقها:",
                 "firm": "نود لفت انتباهكم إلى أن الفواتير التالية متأخرة عن موعد استحقاقها، ونرجو تسويتها في أقرب وقت:",
                 "final": "هذا إشعار أخير بخصوص الفواتير التالية المتأخرة منذ أكثر من 60 يوماً:"}[tone]
        close = {"polite": "نرجو التكرم بالسداد بالطريقة المعتادة، وإذا كنتم قد سددتم بالفعل فيرجى تجاهل هذه الرسالة وإرسال إشعار الدفع.",
                 "firm": "نرجو السداد بالطريقة المعتادة خلال سبعة أيام، أو إبلاغنا بموعد السداد المتوقع.",
                 "final": "نرجو السداد بالطريقة المعتادة خلال سبعة أيام أو التواصل معنا اليوم للاتفاق على خطة سداد، وإلا قد نضطر إلى إيقاف التوريد بالآجل."}[tone]
        subject = {"polite": "تذكير بفواتير مستحقة", "firm": "فواتير متأخرة السداد", "final": "إشعار أخير: فواتير متأخرة"}[tone] + f" – {business}"
        body = f"السادة {name}،\n\n{open_}\n\n{lines}\n\nالإجمالي المستحق: {total} درهم.\n\n{close}\n\nمع الشكر،\n{sender}\n{business}"
        return subject, body
    lines = "\n".join(f"- Invoice {i['invoice_number']}, due {i['due_date']}, AED {_fmt(i['outstanding_aed'])} outstanding" for i in invoices)
    open_ = {"polite": "I hope you're well. A quick reminder that these invoices are now past their due date:",
             "firm": "These invoices are overdue, and we'd be grateful if you could settle them soon:",
             "final": "This is a final reminder about these invoices, which are more than 60 days overdue:"}[tone]
    close = {"polite": "Please pay the usual way when you can. If you've already paid, please ignore this and send us the payment advice.",
             "firm": "Please pay the usual way within seven days, or let me know when we can expect payment.",
             "final": "Please pay the usual way within seven days, or call me today so we can agree a payment plan. Otherwise we may have to pause credit sales."}[tone]
    subject = {"polite": "Reminder: invoices due", "firm": "Overdue invoices", "final": "Final reminder: overdue invoices"}[tone] + f" from {business}"
    body = f"Hi {cust_en or ''},\n\n{open_}\n\n{lines}\n\nTotal outstanding: AED {total}.\n\n{close}\n\nThanks,\n{sender}\n{business}"
    return subject, body


def draft(conn: Connection, ws_id: str, user_id: str, customer_id: str, lang: str = "en", tone: str | None = None) -> dict:
    """requires: a workspace user and a customer with overdue invoices not under dispute. ensures: a new draft, nothing sent."""
    user_role(conn, ws_id, user_id)
    if lang not in ("en", "ar"):
        raise ServiceError("a reminder is drafted in English or Arabic")
    c = next((x for x in overdue(conn, ws_id) if x["customer_id"] == customer_id), None)
    if c is None or not c["invoices"]:
        raise ServiceError("this customer has no overdue invoice that isn't under dispute")
    tone = tone or c["tone"]
    if tone not in TONES:
        raise ServiceError("tone must be polite, firm or final")
    w = get_workspace(conn, ws_id)
    sender = conn.execute(select(users.c.name).where(users.c.id == user_id)).scalar() or ""
    sender = sender.split(" (")[0]
    subject, body = compose(w["name"], sender, c["name_en"], c["name_ar"], c["invoices"], tone, lang)
    rid = "rem_" + uuid.uuid4().hex[:10]
    row = {"id": rid, "workspace_id": ws_id, "customer_id": customer_id, "invoices_json": dumps(c["invoices"]), "language": lang, "tone": tone,
           "subject": subject, "body": body, "total_aed": c["total_aed"], "created_by": user_id, "created_at": now_iso()}
    create_with_state(conn, ws_id, "reminder", row, "draft", user_id, {"customer_id": customer_id, "invoices": len(c["invoices"]),
                                                                       "total_aed": c["total_aed"], "tone": tone, "language": lang})
    return get(conn, ws_id, rid)


def get(conn: Connection, ws_id: str, rid: str) -> dict:
    r = conn.execute(select(reminder_drafts).where(and_(reminder_drafts.c.workspace_id == ws_id, reminder_drafts.c.id == rid))).mappings().first()
    if not r:
        raise ServiceError("reminder not found")
    v = dict(r)
    v["invoices"] = loads(v.pop("invoices_json"), [])
    return v


def list_drafts(conn: Connection, ws_id: str, state: str | None = None) -> list[dict]:
    q = select(reminder_drafts.c.id).where(reminder_drafts.c.workspace_id == ws_id)
    if state:
        q = q.where(reminder_drafts.c.state.in_(state.split(",")))
    return [get(conn, ws_id, r[0]) for r in conn.execute(q.order_by(desc(reminder_drafts.c.created_at)))]


def edit(conn: Connection, ws_id: str, rid: str, user_id: str, subject: str | None, body: str | None) -> dict:
    user_role(conn, ws_id, user_id)
    r = get(conn, ws_id, rid)
    if r["state"] != "draft":
        raise ServiceError("only a draft can be edited")
    vals = {"updated_by": user_id, "updated_at": now_iso()}
    if subject is not None:
        if not subject.strip() or len(subject) > 200:
            raise ServiceError("the subject needs 1 to 200 characters")
        vals["subject"] = subject.strip()
    if body is not None:
        if not body.strip() or len(body) > MAX_BODY:
            raise ServiceError(f"the text needs 1 to {MAX_BODY} characters")
        vals["body"] = body.strip()
    transition(conn, ws_id, "reminder", rid, "draft", user_id, {"edited": [k for k in ("subject", "body") if k in vals]}, values=vals)
    return get(conn, ws_id, rid)


def mark(conn: Connection, ws_id: str, rid: str, user_id: str, outcome: str) -> dict:
    """A person says they sent it themselves (marked_sent), or that it isn't needed (dismissed). Daftar sends nothing."""
    user_role(conn, ws_id, user_id)
    if outcome not in ("marked_sent", "dismissed"):
        raise ServiceError("mark a reminder as sent by you or as not needed")
    get(conn, ws_id, rid)
    transition(conn, ws_id, "reminder", rid, outcome, user_id, {}, values={"updated_by": user_id, "updated_at": now_iso()})
    return get(conn, ws_id, rid)
