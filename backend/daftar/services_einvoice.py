"""E-invoice readiness for a workspace: the profile a person fills once, buyer addresses, and the check per invoice.

Kept apart from services.py so it merges cleanly. The check itself is engine/einvoice/readiness.py (code only).
"""
from __future__ import annotations

from sqlalchemy import and_, select
from sqlalchemy.engine import Connection

from daftar.common import now_iso
from daftar.db import customer_addresses, customers, documents, dumps, einvoice_profiles, invoices, loads
from daftar.engine.audit import log
from daftar.engine.einvoice.readiness import DEFAULT_PROFILE, EMIRATE_CODES, PROFILE_KEYS, REG_TYPES, check
from daftar.services import ServiceError, user_role, ws_pack

EDITABLE = set(PROFILE_KEYS) | {"transaction_type_code", "currency_code", "seller_tax_id"}
EDIT_ROLES = {"owner", "approver", "clerk"}


def get_profile(conn: Connection, ws_id: str) -> dict:
    row = conn.execute(select(einvoice_profiles).where(einvoice_profiles.c.workspace_id == ws_id)).mappings().first()
    saved = loads(row["profile_json"], {}) if row else {}
    return {"saved": saved, "effective": {**DEFAULT_PROFILE, **saved}, "editable": sorted(EDITABLE),
            "registration_types": sorted(REG_TYPES), "emirates": EMIRATE_CODES,
            "updated_by": row["updated_by"] if row else None, "updated_at": row["updated_at"] if row else None}


def save_profile(conn: Connection, ws_id: str, user_id: str, changes: dict) -> dict:
    """A person sets the seller's e-invoice details. Unknown keys and bad values are refused, never stored."""
    role = user_role(conn, ws_id, user_id)
    if role not in EDIT_ROLES:
        raise ServiceError("your role may not change the e-invoice profile")
    bad = sorted(set(changes) - EDITABLE)
    if bad:
        raise ServiceError(f"these are not e-invoice profile fields: {', '.join(bad)}")
    clean = {}
    for k, v in changes.items():
        v = (str(v).strip() if v is not None else "")[:200]
        if k == "seller_legal_registration_type" and v and v not in REG_TYPES:
            raise ServiceError("the registration type must be TL, EID, PAS or CD")
        if k == "seller_subdivision" and v and v not in EMIRATE_CODES and v not in EMIRATE_CODES.values():
            raise ServiceError("choose one of the seven emirates")
        if k == "transaction_type_code" and v and not (len(v) == 8 and set(v) <= {"0", "1"}):
            raise ServiceError("the transaction type is eight flags, each 0 or 1")
        clean[k] = v
    cur = get_profile(conn, ws_id)["saved"]
    new = {k: v for k, v in {**cur, **clean}.items() if v != ""}
    if conn.execute(select(einvoice_profiles.c.workspace_id).where(einvoice_profiles.c.workspace_id == ws_id)).first():
        conn.execute(einvoice_profiles.update().where(einvoice_profiles.c.workspace_id == ws_id)
                     .values(profile_json=dumps(new), updated_by=user_id, updated_at=now_iso()))
    else:
        conn.execute(einvoice_profiles.insert().values(workspace_id=ws_id, profile_json=dumps(new), updated_by=user_id,
                                                       updated_at=now_iso()))
    log(conn, ws_id, user_id, "einvoice_profile_saved", "workspace", ws_id, {"changed": sorted(clean)})
    return get_profile(conn, ws_id)


def save_address(conn: Connection, ws_id: str, user_id: str, customer_id: str, address_line: str | None, city: str | None) -> dict:
    if user_role(conn, ws_id, user_id) not in EDIT_ROLES:
        raise ServiceError("your role may not change customer records")
    if not conn.execute(select(customers.c.id).where(and_(customers.c.workspace_id == ws_id, customers.c.id == customer_id))).first():
        raise ServiceError("customer not found")
    vals = {"address_line": (address_line or "").strip()[:200] or None, "city": (city or "").strip()[:100] or None}
    key = and_(customer_addresses.c.workspace_id == ws_id, customer_addresses.c.customer_id == customer_id)
    if conn.execute(select(customer_addresses.c.customer_id).where(key)).first():
        conn.execute(customer_addresses.update().where(key).values(**vals))
    else:
        conn.execute(customer_addresses.insert().values(workspace_id=ws_id, customer_id=customer_id, **vals))
    log(conn, ws_id, user_id, "customer_address_saved", "customer", customer_id, {})
    return {"customer_id": customer_id, **vals}


def _buyer(conn, ws_id, customer_id: str | None, trn: str | None) -> dict | None:
    q = select(customers).where(customers.c.workspace_id == ws_id)
    q = q.where(customers.c.id == customer_id) if customer_id else q.where(customers.c.trn == trn) if trn else None
    if q is None:
        return None
    c = conn.execute(q).mappings().first()
    if not c:
        return None
    a = conn.execute(select(customer_addresses).where(and_(customer_addresses.c.workspace_id == ws_id,
                                                           customer_addresses.c.customer_id == c["id"]))).mappings().first()
    return {"id": c["id"], "name": c["name_en"], "trn": c["trn"], "emirate": c["emirate"],
            "address_line": a["address_line"] if a else None, "city": a["city"] if a else None,
            "electronic_address": a["electronic_address"] if a else None}


def check_document(conn: Connection, ws_id: str, document_id: str) -> dict:
    w, pack = ws_pack(conn, ws_id)
    if not pack.einvoice:
        raise ServiceError("this business pack has no e-invoice check")
    d = conn.execute(select(documents).where(and_(documents.c.workspace_id == ws_id, documents.c.id == document_id))).mappings().first()
    if not d:
        raise ServiceError("document not found")
    if d["doc_type"] != pack.einvoice.document:
        raise ServiceError("only tax invoices are checked for e-invoicing")
    rd = loads(d["read_json"], {}) or {}
    flat = {"fields": {k: (v or {}).get("value") for k, v in rd.get("fields", {}).items()},
            "lines": [{k: (v or {}).get("value") for k, v in ln.items()} for ln in rd.get("lines", [])]}
    inv_no = flat["fields"].get("invoice_number")
    inv = conn.execute(select(invoices).where(and_(invoices.c.workspace_id == ws_id, invoices.c.invoice_number == inv_no))).mappings().first() \
        if inv_no else None
    buyer = _buyer(conn, ws_id, inv["customer_id"] if inv else None, flat["fields"].get("buyer_trn"))
    res = check(flat, get_profile(conn, ws_id)["saved"], buyer, {"default": pack.einvoice.unit_code},
                paid=inv["paid_amount"] if inv else None)
    return {"document_id": document_id, "filename": d["filename"], "invoice_number": inv_no,
            "customer": buyer and {"id": buyer["id"], "name": buyer["name"]}, **res}


def summary(conn: Connection, ws_id: str, limit: int = 200) -> dict:
    """Every tax invoice in the workspace: ready or not, and the gaps that come up most."""
    w, pack = ws_pack(conn, ws_id)
    if not pack.einvoice:
        return {"available": False, "invoices": []}
    rows = conn.execute(select(documents.c.id).where(and_(documents.c.workspace_id == ws_id,
                                                          documents.c.doc_type == pack.einvoice.document))
                        .order_by(documents.c.created_at.desc()).limit(limit)).all()
    out, gaps = [], {}
    for (did,) in rows:
        r = check_document(conn, ws_id, did)
        out.append({"document_id": did, "filename": r["filename"], "invoice_number": r["invoice_number"],
                    "customer": r["customer"], "ready": r["ready"], "counts": r["counts"]})
        for f in r["fields"]:
            if f["status"] in ("missing", "wrong"):
                g = gaps.setdefault(f["no"], {"no": f["no"], "name_en": f["name_en"], "name_ar": f["name_ar"], "invoices": 0,
                                              "fix_en": f["fix_en"], "fix_ar": f["fix_ar"], "source": f["source"]})
                g["invoices"] += 1
    r0 = check({"fields": {}, "lines": []}, {}, None)
    return {"available": True, "invoices": out, "ready": sum(1 for x in out if x["ready"]), "total": len(out),
            "top_gaps": sorted(gaps.values(), key=lambda g: (-g["invoices"], g["no"])), "source": r0["source"],
            "disclaimer": r0["disclaimer"]}


CITY_OF = {"Abu Dhabi": "Abu Dhabi", "Ajman": "Ajman", "Dubai": "Dubai", "Fujairah": "Fujairah", "Ras Al Khaimah": "Ras Al Khaimah",
           "Sharjah": "Sharjah", "Umm Al Quwain": "Umm Al Quwain"}


def seed_demo_einvoice(conn: Connection, ws_id: str, master: dict) -> None:
    """Synthetic demo values only. The values an e-invoicing provider gives (invoice type code, business process,
    specification identifier) are left empty on purpose: the demo shows them as gaps with their fix."""
    s = master["seller"]
    conn.execute(einvoice_profiles.delete().where(einvoice_profiles.c.workspace_id == ws_id))
    conn.execute(einvoice_profiles.insert().values(workspace_id=ws_id, updated_by="system", updated_at=now_iso(), profile_json=dumps({
        "seller_name": s["name_en"], "seller_legal_registration_id": "DEMO-TL-000001", "seller_legal_registration_type": "TL",
        "seller_address_line": s["address"].split(",")[0], "seller_city": "Dubai", "seller_subdivision": "DU", "payment_means_code": "30"})))
    conn.execute(customer_addresses.delete().where(customer_addresses.c.workspace_id == ws_id))
    rows = []
    for c in master["customers"]:
        if c["id"].endswith("7"):  # about one customer in ten has no address yet, so the gap shows up in the demo
            continue
        area = c["name_en"].split(" - ")[1] if " - " in c["name_en"] else c["emirate"]
        rows.append({"workspace_id": ws_id, "customer_id": c["id"], "address_line": f"{area} branch",
                     "city": CITY_OF.get(c["emirate"], c["emirate"]), "electronic_address": None})
    if rows:
        conn.execute(customer_addresses.insert(), rows)
