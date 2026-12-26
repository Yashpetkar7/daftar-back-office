"""Database: SQLite by default (free, no server), Postgres-ready through DATABASE_URL.

Every business table carries workspace_id. Analyst queries are rewritten to filter by it
(see engine/analyst/guard.py), so one workspace never sees another's rows.
"""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import (Column, Float, ForeignKey, Integer, MetaData, String, Table, Text, create_engine, event, text)
from sqlalchemy.engine import Engine

from daftar.config import DATABASE_URL, DATA_DIR

metadata = MetaData()


def _id(name="id"):
    return Column(name, String, primary_key=True)


workspaces = Table("workspaces", metadata, _id(), Column("name", String, nullable=False),
                   Column("pack_id", String, nullable=False), Column("pack_version", String, nullable=False),
                   Column("settings_json", Text, nullable=False), Column("as_of", String, nullable=False),
                   Column("created_at", String, nullable=False))
users = Table("users", metadata, _id(), Column("workspace_id", String, ForeignKey("workspaces.id"), nullable=False),
              Column("name", String, nullable=False), Column("role", String, nullable=False))
customers = Table("customers", metadata, Column("workspace_id", String, primary_key=True), Column("id", String, primary_key=True),
                  Column("name_en", String), Column("name_ar", String), Column("trn", String), Column("emirate", String),
                  Column("type", String), Column("credit_terms_days", Integer))
einvoice_profiles = Table("einvoice_profiles", metadata, Column("workspace_id", String, primary_key=True),
                          Column("profile_json", Text, nullable=False), Column("updated_by", String), Column("updated_at", String))
customer_addresses = Table("customer_addresses", metadata, Column("workspace_id", String, primary_key=True),
                           Column("customer_id", String, primary_key=True), Column("address_line", String), Column("city", String),
                           Column("electronic_address", String))
products = Table("products", metadata, Column("workspace_id", String, primary_key=True), Column("gtin", String, primary_key=True),
                 Column("name_en", String), Column("name_ar", String), Column("pack_size", Integer), Column("unit", String),
                 Column("price_aed", String), Column("vat_rate", Float), Column("strips_per_box", Integer), Column("category", String))
batches = Table("batches", metadata, Column("workspace_id", String, primary_key=True), Column("gtin", String, primary_key=True),
                Column("batch", String, primary_key=True), Column("expiry", String), Column("qty_on_hand", Integer))
documents = Table("documents", metadata, _id(), Column("workspace_id", String, nullable=False), Column("sha256", String, nullable=False),
                  Column("filename", String), Column("doc_type", String), Column("language", String), Column("raw_text", Text),
                  Column("read_json", Text), Column("link_key", String), Column("set_id", String), Column("state", String, nullable=False),
                  Column("uploaded_by", String), Column("created_at", String), Column("min_confidence", Float))
match_sets = Table("match_sets", metadata, _id(), Column("workspace_id", String, nullable=False), Column("link_key", String),
                   Column("customer_id", String), Column("state", String, nullable=False), Column("results_json", Text),
                   Column("link_method", String), Column("requested_by", String), Column("updated_at", String))
invoices = Table("invoices", metadata, Column("workspace_id", String, primary_key=True), Column("invoice_number", String, primary_key=True),
                 Column("seller_trn", String, primary_key=True), Column("customer_id", String), Column("buyer_trn", String),
                 Column("po_number", String), Column("invoice_date", String), Column("due_date", String), Column("subtotal", String),
                 Column("vat_total", String), Column("total", String), Column("paid_amount", String), Column("paid_date", String),
                 Column("status", String), Column("document_id", String), Column("source", String))
disputes = Table("disputes", metadata, _id(), Column("workspace_id", String, nullable=False), Column("invoice_number", String),
                 Column("customer_id", String), Column("reason", String), Column("disputed_aed", String), Column("opened_date", String),
                 Column("status", String), Column("set_id", String), Column("ticket_id", String))
credit_notes = Table("credit_notes", metadata, _id(), Column("workspace_id", String, nullable=False), Column("invoice_number", String),
                     Column("amount", String), Column("lines_json", Text), Column("reason", String), Column("proposal_id", String),
                     Column("created_at", String))
returns = Table("returns", metadata, _id(), Column("workspace_id", String, nullable=False), Column("invoice_number", String),
                Column("customer_id", String), Column("lines_json", Text), Column("value_aed", String), Column("reason", String),
                Column("proposal_id", String), Column("created_at", String))
erp_writes = Table("erp_writes", metadata, _id(), Column("workspace_id", String, nullable=False), Column("tool", String),
                   Column("args_json", Text), Column("proposal_id", String), Column("created_at", String))
draft_orders = Table("draft_orders", metadata, _id(), Column("workspace_id", String, nullable=False), Column("customer_id", String),
                     Column("lines_json", Text), Column("source", String), Column("status", String), Column("transcript", Text),
                     Column("created_by", String), Column("created_at", String))
learned_rules = Table("learned_rules", metadata, _id(), Column("workspace_id", String, nullable=False),
                      Column("pack_id", String, nullable=False), Column("kind", String, nullable=False), Column("check_id", String),
                      Column("change_json", Text, nullable=False), Column("evidence_json", Text), Column("why_en", Text),
                      Column("why_ar", Text), Column("test_json", Text), Column("state", String, nullable=False),
                      Column("created_at", String), Column("decided_by", String), Column("decided_at", String),
                      Column("decision_note", String))
pack_drafts = Table("pack_drafts", metadata, _id(), Column("workspace_id", String, nullable=False), Column("pack_id", String, nullable=False),
                    Column("business_name", String), Column("yaml", Text, nullable=False), Column("report_json", Text),
                    Column("samples_json", Text), Column("state", String, nullable=False), Column("created_by", String),
                    Column("created_at", String), Column("saved_by", String), Column("saved_at", String))
tickets = Table("tickets", metadata, _id(), Column("workspace_id", String, nullable=False), Column("customer_id", String),
                Column("text", Text), Column("language", String), Column("ticket_type", String), Column("invoice_number", String),
                Column("status", String), Column("resolution_json", Text), Column("created_at", String))
proposals = Table("proposals", metadata, _id(), Column("workspace_id", String, nullable=False), Column("set_id", String),
                  Column("ticket_id", String), Column("agent", String), Column("action_id", String), Column("tool", String),
                  Column("args_json", Text), Column("amount", String), Column("reason_en", Text), Column("reason_ar", Text),
                  Column("evidence_json", Text), Column("approval_level", String), Column("requested_by", String),
                  Column("status", String, nullable=False), Column("approver", String), Column("decided_at", String),
                  Column("decision_note", Text), Column("created_at", String))
outbox = Table("outbox", metadata, _id(), Column("workspace_id", String, nullable=False), Column("to_customer", String),
               Column("subject", String), Column("body", Text), Column("status", String), Column("proposal_id", String),
               Column("created_at", String))
audit = Table("audit", metadata, Column("seq", Integer, primary_key=True, autoincrement=True), Column("workspace_id", String),
              Column("ts", String), Column("actor", String), Column("kind", String), Column("entity", String), Column("entity_id", String),
              Column("from_state", String), Column("to_state", String), Column("detail_json", Text), Column("pack_version", String))
# Tamper check: each audit entry's hash covers the entry and the hash before it, per workspace (engine/audit_seal.py).
audit_seals = Table("audit_seals", metadata, Column("seq", Integer, primary_key=True), Column("workspace_id", String, nullable=False),
                    Column("prev_hash", String, nullable=False), Column("hash", String, nullable=False))
# Notes and owners on problem orders (services_notes.py).
set_notes = Table("set_notes", metadata, _id(), Column("workspace_id", String, nullable=False), Column("set_id", String, nullable=False),
                  Column("author", String, nullable=False), Column("text", Text, nullable=False), Column("created_at", String))
set_owners = Table("set_owners", metadata, Column("workspace_id", String, primary_key=True), Column("set_id", String, primary_key=True),
                   Column("owner", String, nullable=False), Column("assigned_by", String), Column("assigned_at", String),
                   Column("due_date", String))
# Payment reminder drafts (services_reminders.py): drafts only, Daftar never sends them.
reminder_drafts = Table("reminder_drafts", metadata, _id(), Column("workspace_id", String, nullable=False),
                        Column("customer_id", String, nullable=False), Column("invoices_json", Text, nullable=False),
                        Column("language", String, nullable=False), Column("tone", String, nullable=False),
                        Column("subject", String), Column("body", Text), Column("total_aed", String),
                        Column("state", String, nullable=False), Column("created_by", String), Column("created_at", String),
                        Column("updated_by", String), Column("updated_at", String))
model_calls = Table("model_calls", metadata, Column("seq", Integer, primary_key=True, autoincrement=True), Column("workspace_id", String),
                    Column("ts", String), Column("task", String), Column("tier", String), Column("model", String),
                    Column("tokens_in", Integer), Column("tokens_out", Integer), Column("latency_ms", Float),
                    Column("est_cost_usd", Float), Column("outcome", String))


def _views_sql() -> list[str]:
    # SQLite dialect. Days come from julianday(); `as_of` is each workspace's "today".
    return [
        "DROP VIEW IF EXISTS v_ar_aging",
        """CREATE VIEW v_ar_aging AS
        SELECT i.workspace_id, c.id AS customer_id, c.name_en AS customer_name_en, c.name_ar AS customer_name_ar, c.emirate,
               c.type AS customer_type, i.invoice_number, i.invoice_date, i.due_date,
               CAST(i.total AS REAL) AS amount_aed, CAST(COALESCE(i.paid_amount,'0') AS REAL) AS paid_aed,
               ROUND(CAST(i.total AS REAL) - CAST(COALESCE(i.paid_amount,'0') AS REAL), 2) AS outstanding_aed,
               CASE WHEN CAST(i.total AS REAL) - CAST(COALESCE(i.paid_amount,'0') AS REAL) <= 0.005 THEN 0
                    ELSE MAX(0, CAST(julianday(w.as_of) - julianday(i.due_date) AS INTEGER)) END AS days_overdue,
               CASE WHEN CAST(i.total AS REAL) - CAST(COALESCE(i.paid_amount,'0') AS REAL) <= 0.005 THEN 'paid'
                    WHEN julianday(w.as_of) - julianday(i.due_date) <= 0 THEN 'current'
                    WHEN julianday(w.as_of) - julianday(i.due_date) <= 30 THEN '1-30'
                    WHEN julianday(w.as_of) - julianday(i.due_date) <= 60 THEN '31-60'
                    WHEN julianday(w.as_of) - julianday(i.due_date) <= 90 THEN '61-90' ELSE '90+' END AS aging_bucket,
               CASE WHEN EXISTS (SELECT 1 FROM disputes d WHERE d.workspace_id = i.workspace_id AND d.invoice_number = i.invoice_number
                                 AND d.status IN ('open','proposed')) THEN 1 ELSE 0 END AS is_disputed
        FROM invoices i JOIN workspaces w ON w.id = i.workspace_id
        LEFT JOIN customers c ON c.workspace_id = i.workspace_id AND c.id = i.customer_id
        WHERE i.status != 'void'""",
        "DROP VIEW IF EXISTS v_open_disputes",
        """CREATE VIEW v_open_disputes AS
        SELECT d.workspace_id, c.id AS customer_id, c.name_en AS customer_name_en, c.name_ar AS customer_name_ar, d.invoice_number,
               d.reason, CAST(d.disputed_aed AS REAL) AS disputed_aed, d.opened_date, d.status
        FROM disputes d LEFT JOIN customers c ON c.workspace_id = d.workspace_id AND c.id = d.customer_id
        WHERE d.status IN ('open','proposed')""",
        "DROP VIEW IF EXISTS v_near_expiry_stock",
        """CREATE VIEW v_near_expiry_stock AS
        SELECT b.workspace_id, b.gtin, p.name_en AS product_name_en, p.name_ar AS product_name_ar, b.batch, b.expiry, b.qty_on_hand,
               ROUND(b.qty_on_hand * CAST(p.price_aed AS REAL), 2) AS value_aed,
               ROUND((julianday(b.expiry) - julianday(w.as_of)) / 30.4375, 1) AS months_to_expiry
        FROM batches b JOIN workspaces w ON w.id = b.workspace_id
        JOIN products p ON p.workspace_id = b.workspace_id AND p.gtin = b.gtin WHERE b.qty_on_hand > 0""",
        "DROP VIEW IF EXISTS v_returns_by_customer",
        """CREATE VIEW v_returns_by_customer AS
        SELECT c.workspace_id, c.id AS customer_id, c.name_en AS customer_name_en, c.name_ar AS customer_name_ar,
               COUNT(r.id) AS returns_count, ROUND(COALESCE(SUM(CAST(r.value_aed AS REAL)),0), 2) AS returned_value_aed
        FROM customers c LEFT JOIN returns r ON r.workspace_id = c.workspace_id AND r.customer_id = c.id
        GROUP BY c.workspace_id, c.id""",
        "DROP VIEW IF EXISTS v_sales_by_customer",
        """CREATE VIEW v_sales_by_customer AS
        SELECT i.workspace_id, c.id AS customer_id, c.name_en AS customer_name_en, c.name_ar AS customer_name_ar, c.emirate,
               substr(i.invoice_date, 1, 7) AS month, COUNT(*) AS invoices, ROUND(SUM(CAST(i.total AS REAL)), 2) AS sales_aed
        FROM invoices i LEFT JOIN customers c ON c.workspace_id = i.workspace_id AND c.id = i.customer_id
        WHERE i.status != 'void' GROUP BY i.workspace_id, c.id, substr(i.invoice_date, 1, 7)""",
    ]


ANALYST_VIEWS = ["v_ar_aging", "v_open_disputes", "v_near_expiry_stock", "v_returns_by_customer", "v_sales_by_customer"]
_engines: dict[str, Engine] = {}


def get_engine(url: str | None = None) -> Engine:
    url = url or DATABASE_URL
    if url not in _engines:
        if url.startswith("sqlite:///") and not url.startswith("sqlite:///:memory:"):
            DATA_DIR.mkdir(parents=True, exist_ok=True)
        eng = create_engine(url, future=True, connect_args={"check_same_thread": False} if url.startswith("sqlite") else {})
        if url.startswith("sqlite"):
            @event.listens_for(eng, "connect")
            def _pragma(dbapi_conn, _):
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA foreign_keys=ON")
                cur.close()
        init_db(eng)
        _engines[url] = eng
    return _engines[url]


def init_db(eng: Engine) -> None:
    metadata.create_all(eng)
    with eng.begin() as c:
        for stmt in _views_sql():
            c.execute(text(stmt))


def dumps(x: Any) -> str:
    return json.dumps(x, ensure_ascii=False, default=str)


def loads(s: str | None, default=None):
    return json.loads(s) if s else default
