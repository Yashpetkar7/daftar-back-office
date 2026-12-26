"""Application services: workspaces, documents, matching, approvals. Used by the API, the CLI and the evals.

Each public function takes a SQLAlchemy connection inside a transaction, so a failure leaves no half-written state.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz
from sqlalchemy import and_, delete, func, insert, literal_column, select, update
from sqlalchemy.engine import Connection

from daftar.common import money, normalise_digits, now_iso, parse_iso
from daftar.config import DATA_DIR
from daftar.db import (batches, customers, disputes, documents, dumps, invoices, loads, match_sets, model_calls, products,
                       proposals, users, workspaces)
from daftar.engine.audit import TransitionError, create_with_state, log, transition
from daftar.engine.matcher.checks import Doc, SetContext, evaluate
from daftar.engine.learning.rules import apply_overrides
from daftar.engine.matcher.fix import facts_for, guard, model_inputs
from daftar.engine.reader.pipeline import read_document
from daftar.mcp_servers.tools import ToolError, ToolGateway
from daftar.models.gateway import CallRecord, ModelGateway
from daftar.packs.loader import PackError, get_pack, validate_answers
from daftar.packs.schema import Pack

GENERATED = DATA_DIR / "generated"


def generated_dir(pack_id: str) -> Path | None:
    """Synthetic data for a pack: the first pack's data sits in data/generated, every other pack's in a folder of its own.
    A pack drafted from a business's own papers has no synthetic data: None."""
    own = GENERATED / pack_id
    if (own / "master.json").exists():
        return own
    return GENERATED if pack_id == "pharma_distributor" else None
DEMO_USERS = [  # (id suffix, name, role)
    ("owner", "Layla (owner)", "owner"),
    ("clerk", "Sara (AR clerk)", "clerk"),
    ("approver", "Omar (finance manager)", "approver"),
    ("pharmacist", "Dr Huda (pharmacist in charge)", "pharmacist_in_charge"),
    ("rep", "Khalid (sales rep)", "sales_rep"),
    ("ops", "Rashid (operations manager)", "operations_manager"),
]


class ServiceError(RuntimeError):
    pass


# ---------------- workspaces ----------------

def create_workspace(conn: Connection, name: str, pack_id: str, answers: dict | None = None, as_of: str | None = None) -> dict:
    pack = get_pack(pack_id)
    settings = validate_answers(pack, answers or {})
    ws_id = "ws_" + uuid.uuid4().hex[:10]
    conn.execute(insert(workspaces).values(id=ws_id, name=name[:120], pack_id=pack_id, pack_version=pack.meta.version,
                                           settings_json=dumps(settings), as_of=as_of or date.today().isoformat(), created_at=now_iso()))
    for suffix, uname, role in DEMO_USERS:
        if role in pack.roles:
            conn.execute(insert(users).values(id=f"{ws_id}:{suffix}", workspace_id=ws_id, name=uname, role=role))
    log(conn, ws_id, "system", "workspace_created", "workspace", ws_id, {"pack": pack_id, "settings": settings}, pack_version=pack.meta.version)
    return get_workspace(conn, ws_id)


def get_workspace(conn: Connection, ws_id: str) -> dict:
    row = conn.execute(select(workspaces).where(workspaces.c.id == ws_id)).mappings().first()
    if row is None:
        raise ServiceError(f"workspace {ws_id} not found")
    w = dict(row)
    w["settings"] = loads(w.pop("settings_json"), {})
    w["users"] = [dict(u) for u in conn.execute(select(users).where(users.c.workspace_id == ws_id)).mappings()]
    return w


def switch_pack(conn: Connection, ws_id: str, pack_id: str, actor: str, answers: dict | None = None, seed: bool = False) -> dict:
    """Load another pack into a workspace. The new pack is fully validated before anything changes (rule 8)."""
    w = get_workspace(conn, ws_id)
    pack = get_pack(pack_id)  # raises PackError if invalid: nothing changes
    settings = validate_answers(pack, answers or {})
    conn.execute(update(workspaces).where(workspaces.c.id == ws_id).values(pack_id=pack_id, pack_version=pack.meta.version,
                                                                           settings_json=dumps(settings)))
    have = {u["role"] for u in w["users"]}
    for suffix, uname, role in DEMO_USERS:
        if role in pack.roles and role not in have:
            conn.execute(insert(users).values(id=f"{ws_id}:{suffix}", workspace_id=ws_id, name=uname, role=role))
    log(conn, ws_id, actor, "pack_switched", "workspace", ws_id, {"from": w["pack_id"], "to": pack_id, "demo_data": seed},
        pack_version=pack.meta.version)
    if seed and generated_dir(pack_id) is not None:  # a demo switch also loads the new pack's own synthetic data
        seed_demo(conn, ws_id, generated_dir(pack_id))
    return get_workspace(conn, ws_id)


def ws_pack(conn: Connection, ws_id: str) -> tuple[dict, Pack]:
    w = get_workspace(conn, ws_id)
    return w, get_pack(w["pack_id"])


def user_role(conn: Connection, ws_id: str, user_id: str) -> str:
    row = conn.execute(select(users.c.role).where(and_(users.c.id == user_id, users.c.workspace_id == ws_id))).first()
    if row is None:
        raise ServiceError("unknown user for this workspace")
    return row[0]


def seed_demo(conn: Connection, ws_id: str, generated: Path | None = None, with_history: bool = True) -> dict:
    """Load synthetic master data (and invoice history for the analyst) into a workspace."""
    if generated is None:
        generated = generated_dir(get_workspace(conn, ws_id)["pack_id"])
    if generated is None:
        log(conn, ws_id, "system", "demo_seeded", "workspace", ws_id, {"note": "this pack has no demo data"})
        return {"customers": 0, "products": 0, "batches": 0, "history_invoices": 0}
    m = json.loads((generated / "master.json").read_text(encoding="utf-8"))
    conn.execute(delete(customers).where(customers.c.workspace_id == ws_id))
    conn.execute(delete(products).where(products.c.workspace_id == ws_id))
    conn.execute(delete(batches).where(batches.c.workspace_id == ws_id))
    conn.execute(insert(customers), [{**{k: c[k] for k in ("id", "name_en", "name_ar", "trn", "emirate", "type", "credit_terms_days")},
                                      "workspace_id": ws_id} for c in m["customers"]])
    if m["products"]:
        conn.execute(insert(products), [{"workspace_id": ws_id, "gtin": p["gtin"], "name_en": p["name_en"], "name_ar": p["name_ar"],
                                         "pack_size": p.get("pack_size"), "unit": p.get("unit"), "price_aed": p.get("price_aed"),
                                         "vat_rate": p.get("vat_rate"), "strips_per_box": p.get("strips_per_box"),
                                         "category": p.get("category")} for p in m["products"]])
    if m.get("batches"):
        conn.execute(insert(batches), [{"workspace_id": ws_id, **b} for b in m["batches"]])
    conn.execute(update(workspaces).where(workspaces.c.id == ws_id).values(as_of=m["as_of"]))
    n_hist = 0
    if with_history:
        hist = json.loads((generated / "history.json").read_text(encoding="utf-8"))
        seller = m["seller"]["trn"]
        conn.execute(delete(invoices).where(and_(invoices.c.workspace_id == ws_id, invoices.c.source == "history")))
        conn.execute(delete(disputes).where(and_(disputes.c.workspace_id == ws_id, disputes.c.set_id.is_(None),
                                                 disputes.c.ticket_id.is_(None), disputes.c.id.like(f"D-{ws_id}-%"))))
        rows, drows = [], []
        for h in hist:
            paid = money(h["paid_amount"])
            rows.append({"workspace_id": ws_id, "invoice_number": h["invoice_number"], "seller_trn": seller, "customer_id": h["customer_id"],
                         "buyer_trn": None, "po_number": h["po_number"], "invoice_date": h["invoice_date"], "due_date": h["due_date"],
                         "subtotal": h["subtotal"], "vat_total": h["vat_total"], "total": h["total"], "paid_amount": str(paid),
                         "paid_date": h["paid_date"], "status": "paid" if paid >= money(h["total"]) else "open", "document_id": None,
                         "source": "history"})
            if h["faults"] and paid < money(h["total"]):
                amt = sum((Decimal(f.get("amount", "0")) for f in h["expected_fixes"]), Decimal("0"))
                if amt <= 0:
                    amt = money(h["total"])
                drows.append({"id": f"D-{ws_id}-{h['invoice_number']}", "workspace_id": ws_id, "invoice_number": h["invoice_number"],
                              "customer_id": h["customer_id"], "reason": h["faults"][0], "disputed_aed": str(money(amt)),
                              "opened_date": (parse_iso(h["invoice_date"]) + timedelta(days=7)).isoformat(), "status": "open",
                              "set_id": None, "ticket_id": None})
        conn.execute(insert(invoices), rows)
        if drows:
            conn.execute(insert(disputes), drows)
        n_hist = len(rows)
    from daftar.services_einvoice import seed_demo_einvoice  # kept in its own module
    seed_demo_einvoice(conn, ws_id, m)
    log(conn, ws_id, "system", "demo_seeded", "workspace", ws_id, {"customers": len(m["customers"]), "history": n_hist})
    return {"customers": len(m["customers"]), "products": len(m["products"]), "batches": len(m["batches"]), "history_invoices": n_hist}


def master_hint(conn: Connection, ws_id: str) -> dict:
    hint: dict[str, Any] = {"batches_by_gtin": {}}
    for g, b in conn.execute(select(batches.c.gtin, batches.c.batch).where(batches.c.workspace_id == ws_id)):
        hint["batches_by_gtin"].setdefault(g, []).append(b)
    _, pack = ws_pack(conn, ws_id)
    key_f = pack.matching.line_key
    anchor_f = pack.doc_for_alias(pack.matching.anchor).field(key_f)
    if anchor_f is not None and anchor_f.type == "code":  # a closed list of codes kept in the products table
        codes = sorted({r[0] for r in conn.execute(select(products.c.gtin).where(products.c.workspace_id == ws_id)) if r[0]})
        if codes:
            hint["known_line_codes"] = {key_f: codes}
    return hint


# ---------------- model call logging ----------------

def call_sink(conn: Connection):
    def sink(rec: CallRecord):
        conn.execute(insert(model_calls).values(workspace_id=rec.workspace_id, ts=now_iso(), task=rec.task, tier=rec.tier, model=rec.model,
                                                tokens_in=rec.tokens_in, tokens_out=rec.tokens_out, latency_ms=rec.latency_ms,
                                                est_cost_usd=rec.est_cost_usd, outcome=rec.outcome))
    return sink


# ---------------- documents ----------------

_FOLD = str.maketrans({"O": "0", "I": "1", "L": "1", "S": "5", "B": "8"})


def _norm_key(v: str | None) -> str | None:
    """Canonical link key: no spaces, upper case, OCR look-alikes folded (O/0, I/L/1, S/5, B/8),
    so a key misread on one document still lands in the same set. Used only for grouping."""
    if not v:
        return None
    return re.sub(r"\s+", "", str(v)).upper().translate(_FOLD)


def order_number_of_set(conn: Connection, set_id: str | None) -> str | None:
    """The set's number as printed on its papers (the pack's anchor document first), never the folded link key,
    which turns O into 0 and L into 1 and so names an order that does not exist."""
    if not set_id:
        return None
    ws = conn.execute(select(match_sets.c.workspace_id).where(match_sets.c.id == set_id)).scalar()
    if ws is None:
        return None
    _, pack = ws_pack(conn, ws)
    link, anchor_type = pack.matching.link_by, pack.matching.aliases[pack.matching.anchor]
    rows = conn.execute(select(documents.c.doc_type, documents.c.read_json).where(documents.c.set_id == set_id)
                        .order_by(documents.c.created_at)).all()
    best = None
    for doc_type, rj in rows:
        rd = loads(rj, {}) or {}
        v = ((rd.get("fields") or {}).get(link) or {}).get("value")
        if v:
            if doc_type == anchor_type:
                return str(v)
            best = best or str(v)
    return best


def audit_labels(conn: Connection, ws_id: str, keys: list[tuple[str, str]]) -> dict:
    """Readable names for audit rows: order number for a set, file name for a document, fix name and order for a proposal."""
    out: dict = {}
    _, pack = ws_pack(conn, ws_id)
    for entity, eid in set(keys):
        if not eid:
            continue
        if entity == "set":
            out[(entity, eid)] = order_number_of_set(conn, eid)
        elif entity == "document":
            r = conn.execute(select(documents.c.filename).where(documents.c.id == eid)).first()
            out[(entity, eid)] = (r[0] if r and r[0] else None)
        elif entity == "proposal":
            r = conn.execute(select(proposals.c.action_id, proposals.c.set_id).where(proposals.c.id == eid)).first()
            if r:
                try:
                    name = pack.action(r[0]).label.get("en") or r[0]
                except Exception:
                    name = r[0]
                on = order_number_of_set(conn, r[1])
                out[(entity, eid)] = f"{name}, {on}" if on else name
    return out


def ingest_document(conn: Connection, ws_id: str, text: str, filename: str | None, user_id: str,
                    gateway: ModelGateway | None = None, hint: dict | None = None) -> dict:
    """Store and read one document. The same file twice never creates a second document (rule 9)."""
    w, pack = ws_pack(conn, ws_id)
    user_role(conn, ws_id, user_id)
    if not isinstance(text, str) or not text.strip():
        raise ServiceError("empty document")
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    existing = conn.execute(select(documents.c.id).where(and_(documents.c.workspace_id == ws_id, documents.c.sha256 == sha))).first()
    if existing:
        log(conn, ws_id, user_id, "duplicate_upload", "document", existing[0], {"filename": filename})
        return {"document_id": existing[0], "duplicate_upload": True}
    doc_id = "doc_" + uuid.uuid4().hex[:12]
    create_with_state(conn, ws_id, "document", {"id": doc_id, "workspace_id": ws_id, "sha256": sha, "filename": filename,
                                                "raw_text": text, "uploaded_by": user_id, "created_at": now_iso()},
                      "received", user_id, {"filename": filename}, w["pack_version"])
    gw = gateway or ModelGateway(sink=call_sink(conn))
    try:
        rd = read_document(text, pack, gw, hint if hint is not None else master_hint(conn, ws_id), workspace_id=ws_id)
    except Exception as e:  # reading failed: the document stays, marked failed
        transition(conn, ws_id, "document", doc_id, "failed", "agent:reader", {"error": str(e)[:300]})
        return {"document_id": doc_id, "state": "failed"}
    if rd["doc_type"] is None or rd["doc_type"] not in pack.documents:
        transition(conn, ws_id, "document", doc_id, "failed", "agent:reader", {"problems": rd["problems"]})
        return {"document_id": doc_id, "state": "failed", "problems": rd["problems"]}
    link = (rd["fields"].get(pack.matching.link_by) or {}).get("value")
    confs = [fv["confidence"] for fv in rd["fields"].values() if fv.get("value") is not None]
    confs += [fv["confidence"] for ln in rd["lines"] for fv in ln.values() if fv.get("value") is not None]
    rd.pop("calls", None)
    transition(conn, ws_id, "document", doc_id, "extracted", "agent:reader",
               {"doc_type": rd["doc_type"], "tier": rd["tier"], "problems": rd["problems"][:10], "warnings": rd["warnings"]},
               w["pack_version"], values={"doc_type": rd["doc_type"], "language": rd["language"], "read_json": dumps(rd),
                                          "link_key": _norm_key(link), "min_confidence": min(confs) if confs else 0.0})
    return {"document_id": doc_id, "state": "extracted", "doc_type": rd["doc_type"], "link_key": _norm_key(link)}


def _doc_obj(row) -> Doc:
    rd = loads(row["read_json"], {})
    return Doc(row["id"], row["doc_type"], {k: v.get("value") for k, v in rd.get("fields", {}).items()},
               [{k: v.get("value") for k, v in ln.items()} for ln in rd.get("lines", [])], order=row["seq"])


def _docs_of(conn, ws_id, where):
    seq = literal_column("documents.rowid")  # upload order (SQLite); use an identity column on Postgres
    q = select(documents, seq.label("seq")).where(and_(documents.c.workspace_id == ws_id, where)).order_by(seq)
    return conn.execute(q).mappings().all()


def link_documents(conn: Connection, ws_id: str, actor: str = "agent:matcher") -> list[str]:
    """Attach extracted documents to sets by the pack's link key; fuzzy fallback when the key is missing."""
    w, pack = ws_pack(conn, ws_id)
    touched: set[str] = set()
    rows = _docs_of(conn, ws_id, documents.c.state == "extracted")
    keyless = []
    for r in rows:
        if not r["link_key"]:
            keyless.append(r)
            continue
        set_id = f"set_{ws_id[-6:]}_{r['link_key']}"
        _attach(conn, ws_id, w, set_id, r, "key", actor)
        touched.add(set_id)
    for r in keyless:
        sid = _fuzzy_set(conn, ws_id, pack, r)
        if sid:
            _attach(conn, ws_id, w, sid, r, "fuzzy", actor)
            touched.add(sid)
    return sorted(touched)


def _attach(conn, ws_id, w, set_id, r, method, actor):
    exists = conn.execute(select(match_sets.c.state).where(match_sets.c.id == set_id)).first()
    if exists is None:
        create_with_state(conn, ws_id, "set", {"id": set_id, "workspace_id": ws_id, "link_key": r["link_key"], "link_method": method,
                                               "requested_by": r["uploaded_by"], "updated_at": now_iso()},
                          "linked", actor, {"first_document": r["id"]}, w["pack_version"])
    else:
        state = exists[0]
        if state in ("matched", "exception", "rejected"):
            transition(conn, ws_id, "set", set_id, "linked", actor, {"new_document": r["id"]}, w["pack_version"],
                       values={"requested_by": r["uploaded_by"]})
        elif state == "fix_proposed":
            for p in conn.execute(select(proposals.c.id).where(and_(proposals.c.set_id == set_id, proposals.c.status == "pending"))).all():
                transition(conn, ws_id, "proposal", p[0], "superseded", actor, {"reason": "new document arrived"})
            transition(conn, ws_id, "set", set_id, "linked", actor, {"new_document": r["id"]}, w["pack_version"],
                       values={"requested_by": r["uploaded_by"]})
        elif state in ("approved", "written"):
            log(conn, ws_id, actor, "late_document", "set", set_id, {"document": r["id"]})
    transition(conn, ws_id, "document", r["id"], "linked", actor, {"set_id": set_id, "method": method}, w["pack_version"],
               values={"set_id": set_id})


def _fuzzy_set(conn, ws_id, pack: Pack, r) -> str | None:
    d = _doc_obj(r)
    fz = pack.matching.fuzzy
    my_keys = {ln.get(pack.matching.line_key) for ln in d.lines if ln.get(pack.matching.line_key)}
    my_name = str(d.fields.get("customer_name") or "")
    my_date = None
    for v in d.fields.values():
        if isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            my_date = parse_iso(v)
            break
    best, best_score = None, 0.0
    for s in conn.execute(select(match_sets.c.id).where(match_sets.c.workspace_id == ws_id)).all():
        others = [_doc_obj(x) for x in _docs_of(conn, ws_id, documents.c.set_id == s[0])]
        if not others or any(o.doc_type == d.doc_type and d.doc_type != "tax_invoice" for o in others):
            continue
        keys = {ln.get(pack.matching.line_key) for o in others for ln in o.lines if ln.get(pack.matching.line_key)}
        overlap = len(my_keys & keys) / max(1, len(my_keys))
        if overlap < fz.min_line_overlap:
            continue
        my_cust = _customer_for(conn, ws_id, [d])
        other_custs = {_customer_for(conn, ws_id, [o]) for o in others} - {None}
        if my_cust and other_custs:
            name_ok = my_cust in other_custs
        else:
            name_ok = any(fuzz.token_sort_ratio(my_name.lower(), str(o.fields.get("customer_name") or "").lower()) >= 80
                          for o in others) if my_name else True
        dates = [parse_iso(v) for o in others for v in o.fields.values() if isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v)]
        date_ok = my_date is None or any(x and abs((x - my_date).days) <= fz.date_window_days for x in dates)
        if not (name_ok and date_ok):
            continue
        score = overlap + (0.2 if name_ok else 0)
        if score > best_score:
            best, best_score = s[0], score
    return best


# ---------------- matching ----------------

def set_context(conn, ws_id, pack: Pack) -> SetContext:
    ctx = SetContext()
    for c in pack.matching.checks:
        if c.type == "in_master_data" and c.table == "customers":
            ctx.master[f"customers.{c.column}"] = {r[0] for r in conn.execute(select(getattr(customers.c, c.column))
                                                                             .where(customers.c.workspace_id == ws_id)) if r[0]}
    for inv_no, seller, doc_id in conn.execute(select(invoices.c.invoice_number, invoices.c.seller_trn, invoices.c.document_id)
                                               .where(invoices.c.workspace_id == ws_id)):
        ctx.registered_invoice_keys[(inv_no, seller)] = doc_id or "history"
    return ctx


def evaluate_set(conn: Connection, ws_id: str, set_id: str, gateway: ModelGateway | None = None, actor: str = "agent:matcher") -> dict:
    w, pack = ws_pack(conn, ws_id)
    srow = conn.execute(select(match_sets).where(match_sets.c.id == set_id)).mappings().first()
    if srow is None:
        raise ServiceError("set not found")
    if srow["state"] != "linked":
        return {"set_id": set_id, "state": srow["state"], "skipped": True}
    docs = [_doc_obj(r) for r in _docs_of(conn, ws_id, documents.c.set_id == set_id)]
    pack = apply_overrides(pack, w["settings"])  # tolerances a person approved from learned rules
    ev = evaluate(pack, w["settings"], docs, set_context(conn, ws_id, pack))
    review = []
    for r in _docs_of(conn, ws_id, documents.c.set_id == set_id):
        probs = [p for p in loads(r["read_json"], {}).get("problems", []) if p.startswith(("missing", "line", "rows_missing", "no_lines"))]
        if probs or (r["min_confidence"] is not None and r["min_confidence"] < 0.6):
            review.append({"document_id": r["id"], "doc_type": r["doc_type"], "problems": probs[:5]})
    review += [{"check": x["check_id"], "unknown": True} for x in ev.get("results", []) if x.get("unknown")]
    ev["needs_review"] = review
    if not ev["complete"]:
        conn.execute(update(match_sets).where(match_sets.c.id == set_id).values(results_json=dumps(ev), updated_at=now_iso()))
        return {"set_id": set_id, "state": "linked", "complete": False, "missing": ev["missing"]}
    cust = _customer_for(conn, ws_id, docs)
    transition(conn, ws_id, "set", set_id, "checked", actor, {"failed": [r["check_id"] for r in ev["results"] if not r["passed"]]},
               w["pack_version"], values={"results_json": dumps(ev), "customer_id": cust})
    _register_invoices(conn, ws_id, pack, docs, ev, cust)
    failed = [r for r in ev["results"] if not r["passed"]]
    if not failed:
        transition(conn, ws_id, "set", set_id, "matched", actor, {}, w["pack_version"])
        return {"set_id": set_id, "state": "matched", "failed": []}
    transition(conn, ws_id, "set", set_id, "exception", actor, {"failed": sorted({r["check_id"] for r in failed})}, w["pack_version"])
    facts = facts_for(pack, ev)
    gw = gateway or ModelGateway(sink=call_sink(conn))
    res = gw.call("propose_fix", model_inputs(pack, facts), workspace_id=ws_id)
    g = guard(pack, facts, res.output["proposals"])
    billed = pack.matching.roles.billed.alias
    invoice_doc = next((d for d in docs if pack.alias_for_doc(d.doc_type) == billed), None)
    inv_no = invoice_doc.fields.get("invoice_number") if invoice_doc else None
    dup_ids = ev.get("duplicates", [])
    created, not_repeated = [], 0
    rejected = conn.execute(select(proposals.c.action_id, proposals.c.amount, proposals.c.args_json, proposals.c.decision_note, proposals.c.id)
                            .where(and_(proposals.c.set_id == set_id, proposals.c.status == "rejected"))).all()
    for p in g.accepted:
        action = pack.action(p["action_id"])
        same = next((r for r in rejected if r[0] == action.id and (r[1] or None) == (p.get("amount") or None)
                     and (loads(r[2], {}) or {}).get("invoice_number") == inv_no), None)
        if same:  # a person already said no to exactly this fix on this order: keep their reason, do not ask again
            log(conn, ws_id, actor, "proposal_not_repeated", "set", set_id,
                {"action": action.id, "amount": p.get("amount"), "rejected_proposal": same[4], "reason": same[3]})
            not_repeated += 1
            continue
        pid = "prop_" + uuid.uuid4().hex[:10]
        args = _tool_args(pack, p, facts, inv_no, cust, invoice_doc, dup_ids)
        create_with_state(conn, ws_id, "proposal", {
            "id": pid, "workspace_id": ws_id, "set_id": set_id, "ticket_id": None, "agent": "matcher", "action_id": action.id,
            "tool": action.tool, "args_json": dumps(args), "amount": p.get("amount"), "reason_en": p["reason_en"], "reason_ar": p["reason_ar"],
            "evidence_json": dumps({"failed": [r for r in failed], "guard_note": p.get("guard_note")}), "approval_level": action.approval,
            "requested_by": srow["requested_by"], "created_at": now_iso()}, "pending", "agent:matcher", {"action": action.id, "amount": p.get("amount")},
            w["pack_version"])
        created.append(pid)
    for b in g.blocked:
        log(conn, ws_id, "guard", "proposal_blocked", "set", set_id, b)
    if inv_no:
        amt = sum((Decimal(p.get("amount") or "0") for p in g.accepted), Decimal("0"))
        conn.execute(insert(disputes).values(id="D-" + uuid.uuid4().hex[:10], workspace_id=ws_id, invoice_number=inv_no, customer_id=cust,
                                             reason=",".join(sorted({r["check_id"] for r in failed})), disputed_aed=str(money(amt)),
                                             opened_date=w["as_of"], status="proposed" if created else "open", set_id=set_id, ticket_id=None))
    if created:
        transition(conn, ws_id, "set", set_id, "fix_proposed", actor, {"proposals": created}, w["pack_version"])
    return {"set_id": set_id, "state": "fix_proposed" if created else "exception", "failed": sorted({r["check_id"] for r in failed}),
            "proposals": created, "blocked": len(g.blocked), "not_repeated": not_repeated}


def _customer_for(conn, ws_id, docs: list[Doc]) -> str | None:
    for d in docs:
        for k in ("buyer_trn", "customer_trn"):
            v = d.fields.get(k)
            if v:
                r = conn.execute(select(customers.c.id).where(and_(customers.c.workspace_id == ws_id, customers.c.trn == v))).first()
                if r:
                    return r[0]
    names = [str(d.fields.get("customer_name")) for d in docs if d.fields.get("customer_name")]
    if names:
        best, score = None, 0
        for cid, en, ar in conn.execute(select(customers.c.id, customers.c.name_en, customers.c.name_ar).where(customers.c.workspace_id == ws_id)):
            s = max(fuzz.ratio(names[0].lower(), (en or "").lower()), fuzz.ratio(names[0], ar or ""))
            if s > score:
                best, score = cid, s
        if score >= 85:
            return best
    return None


def _register_invoices(conn, ws_id, pack: Pack, docs: list[Doc], ev: dict, cust):
    dup_ids = set(ev.get("duplicates", []))
    for d in docs:
        if pack.alias_for_doc(d.doc_type) != pack.matching.roles.billed.alias or d.id in dup_ids:
            continue
        f = d.fields
        if not f.get("invoice_number") or not f.get("seller_trn"):
            continue
        exists = conn.execute(select(invoices.c.document_id).where(and_(invoices.c.workspace_id == ws_id, invoices.c.invoice_number == f["invoice_number"],
                                                                         invoices.c.seller_trn == f["seller_trn"]))).first()
        if exists:
            continue
        due = f.get("due_date")
        if not due and f.get("invoice_date"):
            w = get_workspace(conn, ws_id)
            due = (parse_iso(f["invoice_date"]) + timedelta(days=int(w["settings"].get("credit_terms_days", 60)))).isoformat()
        conn.execute(insert(invoices).values(workspace_id=ws_id, invoice_number=f["invoice_number"], seller_trn=f["seller_trn"], customer_id=cust,
                                             buyer_trn=f.get("buyer_trn"), po_number=f.get("po_number"), invoice_date=f.get("invoice_date"),
                                             due_date=due, subtotal=f.get("subtotal"), vat_total=f.get("vat_total"),
                                             total=f.get("total_with_vat") or "0", paid_amount="0", paid_date=None, status="open",
                                             document_id=d.id, source="inbox"))


def _tool_args(pack: Pack, p: dict, facts: dict, inv_no, cust, invoice_doc, dup_ids) -> dict:
    kind = pack.action(p["action_id"]).kind
    base = {"invoice_number": inv_no, "customer_id": cust, "reason": p["reason_en"][:200]}
    if kind == "credit":
        return {**base, "amount": p["amount"], "lines": p.get("lines", [])}
    if kind == "return":
        value = Decimal("0")
        key_f = pack.matching.line_key
        for e in p.get("lines", []):
            for l in facts["lines"]:
                if l["key"] == e.get(key_f):
                    value += Decimal(l["billed_price"]) * int(e.get("qty") or 0)
        return {**base, "lines": p.get("lines", []), "value_aed": str(money(value))}
    if kind == "void":
        return {**base, "document_id": dup_ids[0] if dup_ids else (invoice_doc.id if invoice_doc else None),
                "seller_trn": invoice_doc.fields.get("seller_trn") if invoice_doc else None}
    return {**base, "corrections": [r["detail_en"] for r in facts["failures"] if r.get("detail_en")][:10]}


def process_inbox(conn: Connection, ws_id: str, gateway: ModelGateway | None = None) -> list[dict]:
    out = []
    for sid in link_documents(conn, ws_id):
        out.append(evaluate_set(conn, ws_id, sid, gateway))
    return out


# ---------------- approvals ----------------

def parse_amount(typed) -> Decimal:
    """An amount as a person types it, in English or Arabic: ٣٠٠ and ۳۰۰ are 300, ٫ and a comma before 1-2 final digits are
    the decimal point, other commas group thousands. Anything else is refused, never guessed."""
    t = normalise_digits(str(typed)).strip().replace(" ", "")
    if re.fullmatch(r"\d+,\d{1,2}", t):
        t = t.replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", t):
        t = t.replace(",", "")
    if not re.fullmatch(r"\d+(\.\d+)?", t):
        raise ValueError(f"not an amount: {typed!r}")
    return money(t)


def decide(conn: Connection, ws_id: str, proposal_id: str, user_id: str, decision: str, note: str | None = None,
           amount: str | None = None) -> dict:
    """A person approves (optionally lowering the amount) or rejects a proposal. Approval runs the write tool."""
    w, pack = ws_pack(conn, ws_id)
    role = user_role(conn, ws_id, user_id)
    p = conn.execute(select(proposals).where(and_(proposals.c.id == proposal_id, proposals.c.workspace_id == ws_id))).mappings().first()
    if p is None:
        raise ServiceError("proposal not found")
    if p["status"] != "pending":
        raise ServiceError(f"proposal is already {p['status']}")
    if user_id == p["requested_by"]:
        raise ServiceError("you raised this item, so someone else has to approve it")
    if role not in pack.approval_levels.get(p["approval_level"], []):
        raise ServiceError(f"approval level '{p['approval_level']}' needs one of {pack.approval_levels.get(p['approval_level'])}")
    if decision == "reject":
        if not note or not note.strip():
            raise ServiceError("a rejection needs a reason")
        transition(conn, ws_id, "proposal", proposal_id, "rejected", user_id, {"note": note}, w["pack_version"],
                   values={"approver": user_id, "decided_at": now_iso(), "decision_note": note})
        _settle_set(conn, ws_id, p["set_id"], user_id, w)
        return {"proposal_id": proposal_id, "status": "rejected"}
    if decision != "approve":
        raise ServiceError("decision must be approve or reject")
    args = loads(p["args_json"], {})
    vals = {"approver": user_id, "decided_at": now_iso(), "decision_note": note}
    if amount is not None:
        try:
            new_amt = parse_amount(amount)
        except ValueError:
            raise ServiceError("an edited amount must be a number, for example 300 or 300.50")
        if p["amount"] is None or new_amt <= 0 or new_amt > money(p["amount"]):
            raise ServiceError("an edited amount must be positive and not above the proposed amount")
        vals["amount"] = str(new_amt)
        args["amount"] = str(new_amt)
        if new_amt != money(p["amount"]):  # keep what was proposed, so the record shows both
            ev = loads(p["evidence_json"], {}) or {}
            vals["evidence_json"] = dumps({**ev, "proposed_amount": p["amount"]})
    transition(conn, ws_id, "proposal", proposal_id, "approved", user_id, {"note": note, "amount": vals.get("amount", p["amount"]),
                                                                          "proposed_amount": p["amount"]},
               w["pack_version"], values=vals)
    args["approval_id"] = proposal_id
    try:
        result = ToolGateway(conn, ws_id).call("approvals", p["tool"], args)
    except ToolError as e:
        transition(conn, ws_id, "proposal", proposal_id, "failed", f"tool:{p['tool']}", {"error": str(e)})
        _settle_set(conn, ws_id, p["set_id"], user_id, w)
        return {"proposal_id": proposal_id, "status": "failed", "error": str(e)}
    _settle_set(conn, ws_id, p["set_id"], user_id, w)
    return {"proposal_id": proposal_id, "status": "written", "result": result}


def _settle_set(conn, ws_id, set_id, actor, w):
    if not set_id:
        return
    st = conn.execute(select(match_sets.c.state).where(match_sets.c.id == set_id)).first()
    if not st or st[0] != "fix_proposed":
        return
    ps = [r[0] for r in conn.execute(select(proposals.c.status).where(and_(proposals.c.set_id == set_id,
                                                                           proposals.c.status != "superseded")))]
    if any(s == "pending" for s in ps):
        return
    if any(s == "written" for s in ps):
        transition(conn, ws_id, "set", set_id, "approved", actor, {}, w["pack_version"])
        transition(conn, ws_id, "set", set_id, "written", actor, {}, w["pack_version"])
    else:
        transition(conn, ws_id, "set", set_id, "rejected", actor, {}, w["pack_version"])
