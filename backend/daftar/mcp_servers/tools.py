"""Mock back-office systems (ERP, warehouse, CRM, mail outbox, e-invoicing) as tools.

The same functions are served over MCP by mcp_servers/servers.py, so swapping a mock for a real
ERP later is a config change ("this is where your ERP plugs in").

Guards that live HERE, in the tool, not in a prompt:
  - a write tool runs only with an approval_id whose proposal is approved, for this exact tool,
    by someone other than the requester (INVARIANTS rule 1)
  - a credit note never exceeds the disputed amount recorded on its proposal, nor the invoice total (rule 2)
  - mail is draft-only: nothing is ever sent
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Callable

from sqlalchemy import and_, insert, select, update
from sqlalchemy.engine import Connection

from daftar.common import money, now_iso
from daftar.db import (batches, credit_notes, customers, disputes, documents, draft_orders, dumps, erp_writes, invoices,
                       loads, outbox, proposals, returns, tickets)
from daftar.engine.audit import log, transition


class ToolError(RuntimeError):
    pass


class ApprovalError(ToolError):
    pass


@dataclass
class Tool:
    name: str
    write: bool
    description: str
    fn: Callable[[Connection, str, dict], dict]


TOOLS: dict[str, Tool] = {}


def tool(name: str, write: bool, description: str):
    def deco(fn):
        TOOLS[name] = Tool(name, write, description, fn)
        return fn
    return deco


# Which agent may call which tools. Write tools are never on an agent's list: only the approval
# service calls them, and only with an approval id.
AGENT_TOOLS: dict[str, set[str]] = {
    "matcher": {"erp.get_invoice", "erp.get_customer", "erp.list_open_items", "wms.get_delivery_note", "wms.get_batch"},
    "support": {"erp.get_invoice", "erp.get_customer", "erp.list_open_items", "wms.get_delivery_note", "crm.get_customer_history",
                "crm.log_ticket", "mail.draft_reply"},
    "calls": {"erp.get_customer", "crm.get_customer_history", "crm.create_draft_order"},
    "analyst": set(),
    "approvals": {t for t in ("erp.create_credit_note", "erp.create_invoice", "erp.void_invoice", "wms.create_return",
                              "wms.create_redelivery", "einvoice.submit")},
}


def check_approval(conn: Connection, ws: str, approval_id: str | None, tool_name: str) -> dict:
    """INVARIANT 1. Returns the proposal row if this write is allowed, else raises ApprovalError."""
    if not approval_id:
        raise ApprovalError(f"{tool_name} is a write tool and needs an approval_id")
    row = conn.execute(select(proposals).where(and_(proposals.c.id == approval_id, proposals.c.workspace_id == ws))).mappings().first()
    if row is None:
        raise ApprovalError("approval not found in this workspace")
    if row["status"] != "approved":
        raise ApprovalError(f"proposal is {row['status']}, not approved")
    if row["tool"] != tool_name:
        raise ApprovalError(f"approval is for {row['tool']}, not {tool_name}")
    if not row["approver"] or row["approver"] == row["requested_by"] or row["approver"].startswith(("agent:", "policy:")):
        raise ApprovalError("approver must be a person other than the requester")
    return dict(row)


def _finish_write(conn: Connection, ws: str, prop: dict, tool_name: str, args: dict) -> str:
    wid = "W-" + uuid.uuid4().hex[:10]
    conn.execute(insert(erp_writes).values(id=wid, workspace_id=ws, tool=tool_name, args_json=dumps(args), proposal_id=prop["id"],
                                           created_at=now_iso()))
    transition(conn, ws, "proposal", prop["id"], "written", f"tool:{tool_name}", {"write_id": wid})
    return wid


# ---------------- ERP ----------------

@tool("erp.get_invoice", False, "Read an invoice and its open balance by invoice number.")
def get_invoice(conn, ws, args):
    row = conn.execute(select(invoices).where(and_(invoices.c.workspace_id == ws, invoices.c.invoice_number == args["invoice_number"]))).mappings().first()
    doc = conn.execute(select(documents.c.id, documents.c.read_json, documents.c.set_id).where(and_(
        documents.c.workspace_id == ws, documents.c.doc_type == "tax_invoice"))).mappings().all()
    lines = None
    set_id = None
    for d in doc:
        rd = loads(d["read_json"], {})
        if (rd.get("fields", {}).get("invoice_number") or {}).get("value") == args["invoice_number"]:
            lines = [{k: v.get("value") for k, v in ln.items()} for ln in rd.get("lines", [])]
            set_id = d["set_id"]
            break
    if row is None and lines is None:
        return {"found": False}
    return {"found": True, "invoice": dict(row) if row else None, "lines": lines, "set_id": set_id}


@tool("erp.get_customer", False, "Read a customer by id or TRN.")
def get_customer(conn, ws, args):
    q = select(customers).where(customers.c.workspace_id == ws)
    if args.get("customer_id"):
        q = q.where(customers.c.id == args["customer_id"])
    elif args.get("trn"):
        q = q.where(customers.c.trn == args["trn"])
    else:
        raise ToolError("give customer_id or trn")
    row = conn.execute(q).mappings().first()
    return {"found": bool(row), "customer": dict(row) if row else None}


@tool("erp.list_open_items", False, "List a customer's unpaid invoices.")
def list_open_items(conn, ws, args):
    rows = conn.execute(select(invoices).where(and_(invoices.c.workspace_id == ws, invoices.c.customer_id == args["customer_id"],
                                                     invoices.c.status == "open"))).mappings().all()
    return {"items": [dict(r) for r in rows][:50]}


@tool("erp.create_credit_note", True, "Write a credit note against an invoice. Needs an approved proposal.")
def create_credit_note(conn, ws, args):
    prop = check_approval(conn, ws, args.get("approval_id"), "erp.create_credit_note")
    amount = money(args["amount"])
    approved_amount = money(prop["amount"] or "0")
    if amount <= 0:
        raise ToolError("credit note amount must be positive")
    if amount > approved_amount:  # INVARIANT 2
        raise ToolError(f"credit note {amount} exceeds the disputed amount {approved_amount} on the approved proposal")
    inv = conn.execute(select(invoices).where(and_(invoices.c.workspace_id == ws, invoices.c.invoice_number == args["invoice_number"]))).mappings().first()
    if inv is not None and amount > money(inv["total"]):
        raise ToolError("credit note exceeds the invoice total")
    cid = "CN-" + uuid.uuid4().hex[:8].upper()
    conn.execute(insert(credit_notes).values(id=cid, workspace_id=ws, invoice_number=args["invoice_number"], amount=str(amount),
                                             lines_json=dumps(args.get("lines", [])), reason=args.get("reason", ""),
                                             proposal_id=prop["id"], created_at=now_iso()))
    if inv is not None:
        new_total = money(inv["total"]) - amount
        conn.execute(update(invoices).where(and_(invoices.c.workspace_id == ws, invoices.c.invoice_number == args["invoice_number"]))
                     .values(total=str(new_total)))
    _close_disputes(conn, ws, args["invoice_number"], prop)
    wid = _finish_write(conn, ws, prop, "erp.create_credit_note", args)
    return {"credit_note_id": cid, "amount": str(amount), "write_id": wid}


@tool("erp.create_invoice", True, "Issue a corrected invoice that replaces the original. Needs an approved proposal.")
def create_invoice(conn, ws, args):
    prop = check_approval(conn, ws, args.get("approval_id"), "erp.create_invoice")
    _close_disputes(conn, ws, args["invoice_number"], prop)
    wid = _finish_write(conn, ws, prop, "erp.create_invoice", args)
    return {"corrected_invoice_of": args["invoice_number"], "write_id": wid}


@tool("erp.void_invoice", True, "Void a duplicate invoice. Needs an approved proposal.")
def void_invoice(conn, ws, args):
    prop = check_approval(conn, ws, args.get("approval_id"), "erp.void_invoice")
    _close_disputes(conn, ws, args["invoice_number"], prop)
    wid = _finish_write(conn, ws, prop, "erp.void_invoice", args)
    return {"voided_duplicate_document": args.get("document_id"), "write_id": wid}


def _close_disputes(conn, ws, invoice_number, prop):
    q = update(disputes).where(and_(disputes.c.workspace_id == ws, disputes.c.invoice_number == invoice_number,
                                    disputes.c.status.in_(["open", "proposed"])))
    if prop.get("set_id"):
        q = q.where(disputes.c.set_id == prop["set_id"])
    conn.execute(q.values(status="resolved"))


# ---------------- warehouse ----------------

@tool("wms.get_delivery_note", False, "Read delivery notes for a PO number.")
def get_delivery_note(conn, ws, args):
    rows = conn.execute(select(documents.c.id, documents.c.read_json).where(and_(
        documents.c.workspace_id == ws, documents.c.doc_type == "delivery_note", documents.c.link_key == args["po_number"]))).mappings().all()
    return {"delivery_notes": [{"document_id": r["id"], "lines": [{k: v.get("value") for k, v in ln.items()}
                                                                  for ln in loads(r["read_json"], {}).get("lines", [])]} for r in rows]}


@tool("wms.get_batch", False, "Read a batch's expiry and stock.")
def get_batch(conn, ws, args):
    row = conn.execute(select(batches).where(and_(batches.c.workspace_id == ws, batches.c.gtin == args["gtin"],
                                                  batches.c.batch == args["batch"]))).mappings().first()
    return {"found": bool(row), "batch": dict(row) if row else None}


@tool("wms.list_near_expiry", False, "List stock expiring within N months.")
def list_near_expiry(conn, ws, args):
    from sqlalchemy import text
    rows = conn.execute(text("SELECT * FROM v_near_expiry_stock WHERE workspace_id = :ws AND months_to_expiry < :m ORDER BY months_to_expiry LIMIT 100"),
                        {"ws": ws, "m": float(args.get("months", 6))}).mappings().all()
    return {"items": [dict(r) for r in rows]}


@tool("wms.create_return", True, "Book a return of expired or near-expiry stock. Needs an approved proposal.")
def create_return(conn, ws, args):
    prop = check_approval(conn, ws, args.get("approval_id"), "wms.create_return")
    rid = "RN-" + uuid.uuid4().hex[:8].upper()
    conn.execute(insert(returns).values(id=rid, workspace_id=ws, invoice_number=args.get("invoice_number"), customer_id=args.get("customer_id"),
                                        lines_json=dumps(args.get("lines", [])), value_aed=str(money(args.get("value_aed", "0"))),
                                        reason=args.get("reason", "expiry"), proposal_id=prop["id"], created_at=now_iso()))
    _close_disputes(conn, ws, args.get("invoice_number"), prop)
    wid = _finish_write(conn, ws, prop, "wms.create_return", args)
    return {"return_id": rid, "write_id": wid}


@tool("wms.create_redelivery", True, "Schedule delivery of missing items. Needs an approved proposal.")
def create_redelivery(conn, ws, args):
    prop = check_approval(conn, ws, args.get("approval_id"), "wms.create_redelivery")
    _close_disputes(conn, ws, args.get("invoice_number"), prop)
    wid = _finish_write(conn, ws, prop, "wms.create_redelivery", args)
    return {"redelivery_for": args.get("invoice_number"), "write_id": wid}


# ---------------- CRM, mail, e-invoicing ----------------

@tool("crm.get_customer_history", False, "Recent invoices, disputes and returns for a customer.")
def get_customer_history(conn, ws, args):
    cid = args["customer_id"]
    inv = conn.execute(select(invoices.c.invoice_number, invoices.c.invoice_date, invoices.c.total, invoices.c.status)
                       .where(and_(invoices.c.workspace_id == ws, invoices.c.customer_id == cid))
                       .order_by(invoices.c.invoice_date.desc()).limit(10)).mappings().all()
    dis = conn.execute(select(disputes).where(and_(disputes.c.workspace_id == ws, disputes.c.customer_id == cid))).mappings().all()
    return {"recent_invoices": [dict(r) for r in inv], "disputes": [dict(r) for r in dis][:20]}


@tool("crm.create_draft_order", False, "Create a DRAFT order for a sales rep to confirm (no stock or money moves).")
def create_draft_order(conn, ws, args):
    oid = "DO-" + uuid.uuid4().hex[:8].upper()
    conn.execute(insert(draft_orders).values(id=oid, workspace_id=ws, customer_id=args.get("customer_id"), lines_json=dumps(args["lines"]),
                                             source=args.get("source", "call"), status="draft", transcript=args.get("transcript"),
                                             created_by=args.get("created_by"), created_at=now_iso()))
    return {"draft_order_id": oid, "status": "draft"}


@tool("crm.log_ticket", False, "Record a customer ticket.")
def log_ticket(conn, ws, args):
    tid = args.get("ticket_id") or ("T-" + uuid.uuid4().hex[:8].upper())
    conn.execute(insert(tickets).values(id=tid, workspace_id=ws, customer_id=args.get("customer_id"), text=args["text"],
                                        language=args.get("language"), ticket_type=args.get("ticket_type"),
                                        invoice_number=args.get("invoice_number"), status="open", resolution_json=None, created_at=now_iso()))
    return {"ticket_id": tid}


@tool("mail.draft_reply", False, "Save a reply to a customer as a DRAFT. Nothing is ever sent from Daftar.")
def draft_reply(conn, ws, args):
    mid = "M-" + uuid.uuid4().hex[:8].upper()
    conn.execute(insert(outbox).values(id=mid, workspace_id=ws, to_customer=args.get("customer_id"), subject=args.get("subject", ""),
                                       body=args["body"], status="draft", proposal_id=args.get("proposal_id"), created_at=now_iso()))
    return {"draft_id": mid, "status": "draft"}


@tool("einvoice.validate_pint_ae", False, "Readiness check of an invoice against the Ministry of Finance mandatory fields "
                                         "(not the official validator).")
def validate_pint_ae(conn, ws, args):
    from daftar.engine.einvoice.readiness import check
    from daftar.services_einvoice import get_profile
    r = check({"fields": args.get("fields", {}), "lines": args.get("lines", [])}, get_profile(conn, ws)["saved"], args.get("buyer"),
              {"default": args.get("unit_code")})
    missing = [f["name_en"] for f in r["fields"] if f["status"] in ("missing", "wrong")]
    return {"valid": r["ready"], "missing": missing, "counts": r["counts"], "note": r["disclaimer"]["en"]}


@tool("einvoice.submit", True, "Mock submit to an e-invoicing provider. Needs an approved proposal.")
def einvoice_submit(conn, ws, args):
    prop = check_approval(conn, ws, args.get("approval_id"), "einvoice.submit")
    wid = _finish_write(conn, ws, prop, "einvoice.submit", args)
    return {"submitted": True, "mock": True, "write_id": wid}


class ToolGateway:
    """Agents call tools only through here: allow-list per agent, every call audited."""

    def __init__(self, conn: Connection, workspace_id: str):
        self.conn, self.ws = conn, workspace_id

    def call(self, agent: str, name: str, args: dict) -> dict:
        if name not in TOOLS:
            raise ToolError(f"unknown tool {name}")
        t = TOOLS[name]
        if name not in AGENT_TOOLS.get(agent, set()):
            log(self.conn, self.ws, f"agent:{agent}", "tool_denied", "tool", name, {"args": _safe(args)})
            raise ToolError(f"agent {agent} may not call {name}")
        if t.write and agent != "approvals":
            raise ToolError("write tools are only called by the approval service")
        out = t.fn(self.conn, self.ws, args)
        log(self.conn, self.ws, f"agent:{agent}", "tool_call", "tool", name, {"args": _safe(args), "write": t.write})
        return out


def _safe(args: dict) -> dict:
    """Mask personal data before it goes into the audit log."""
    out = {}
    for k, v in args.items():
        if k in ("phone", "email"):
            out[k] = "***"
        elif isinstance(v, str) and len(v) > 300:
            out[k] = v[:300] + "..."
        else:
            out[k] = v
    return out
