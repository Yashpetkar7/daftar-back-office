"""HTTP API for the Daftar web app.

Run:  uvicorn daftar.api.app:app --reload --port 8000   (from backend/)

Auth for the capstone demo is a header, X-User-Id, naming one of the workspace's demo users.
It is NOT real authentication: before any real customer data, replace it with proper sign-in
(see docs/ROADMAP.md). Every query is still scoped by workspace id.
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from typing import Any

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import and_, desc, func, select

from daftar import config
from daftar import db as dbm
from daftar import demo
from daftar import services as svc
from daftar.engine.reader.pdf_text import PdfError, pdf_to_text
from daftar.config import DATA_DIR, EVALS_DIR
from daftar.engine.analyst.agent import ask
from daftar.engine.analyst.guard import SqlRejected, check_and_rewrite, run_readonly
from daftar.engine.audit import TransitionError
from daftar.engine.calls.agent import handle_call
from daftar.engine.reader.pipeline import read_document  # noqa: F401 (registers stand-in tasks)
from daftar.engine.support.agent import handle_ticket
from daftar.mcp_servers.tools import ToolError
from daftar.models.gateway import ModelGateway
from daftar.packs.loader import PackError, available_packs, fill_template, get_pack

app = FastAPI(title="Daftar API", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=config.WEB_ORIGINS, allow_credentials=False,
                   allow_methods=["*"], allow_headers=["*"])
MAX_UPLOAD = 2_000_000


@app.middleware("http")
async def demo_limits(request: Request, call_next):
    """In public demo mode, rate-limit each visitor (by address). Off otherwise."""
    if config.DEMO_MODE and request.url.path.startswith("/api/"):
        visitor = demo.visitor_of(request.headers.get("x-forwarded-for"), request.client.host if request.client else None)
        demo.purge_if_due(dbm.get_engine())
        why = demo.LIMITER.check(visitor, request.method, request.url.path)
        if why:
            return JSONResponse({"detail": why}, status_code=429)
    return await call_next(request)


@contextmanager
def tx():
    eng = dbm.get_engine()
    with eng.begin() as conn:
        try:
            yield conn
        except demo.DemoLimit as e:
            raise HTTPException(status_code=429, detail=str(e)) from e
        except (svc.ServiceError, PackError, TransitionError, ToolError, SqlRejected, ValueError) as e:
            raise HTTPException(status_code=400, detail=str(e)) from e


def _user(conn, ws_id: str, x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(401, "X-User-Id header required (demo auth)")
    try:
        svc.user_role(conn, ws_id, x_user_id)
    except svc.ServiceError:
        raise HTTPException(403, "unknown user for this workspace")
    return x_user_id


def _gw(conn) -> ModelGateway:
    return ModelGateway(sink=svc.call_sink(conn))


def pack_summary(p) -> dict:
    return {"id": p.meta.id, "version": p.meta.version, "name": p.meta.name, "description": p.meta.description,
            "onboarding": [q.model_dump() for q in p.onboarding], "menu": [m.model_dump() for m in p.ui.menu],
            "accent": p.ui.accent, "banner": p.ui.banner, "labels": p.ui.labels, "samples": p.ui.samples, "demo_note": p.ui.demo_note,
            "documents": {k: {"name": v.name} for k, v in p.documents.items()},
            "checks": [{"id": c.id, "label": c.label, "severity": c.severity} for c in p.matching.checks],
            "tickets": [{"id": t.id, "label": t.label} for t in p.tickets],
            "actions": [{"id": a.id, "label": a.label, "approval": a.approval} for a in p.actions],
            "kpis": [{"id": k.id, "label": k.label, "format": k.format} for k in p.analytics.kpis],
            "roles": p.roles, "approval_levels": p.approval_levels, "evidence": evidence_columns(p),
            "set_documents": [{"alias": a, "name": p.doc_for_alias(a).name} for a in p.matching.set]}


def evidence_columns(p) -> list[dict]:
    """One column per document of a set, with the line fields worth showing side by side (from the pack, any business)."""
    m = p.matching
    out = []
    for alias in m.set:
        dt = p.doc_for_alias(alias)
        fields = [{"name": f.name, "label": f.label} for f in dt.line_fields
                  if f.name not in (m.line_key, m.line_name) and f.type != "string" and f.name != "line_total"]
        if dt.line_fields:  # a document with no lines (e.g. one that only states a count) is shown in the check's own words
            out.append({"alias": alias, "name": dt.name, "fields": fields})
    return out


@app.get("/api/health")
def health():
    return {"ok": True, "model_backend": "mock"}


@app.get("/api/packs")
def list_packs():
    return [pack_summary(p) for p in sorted(available_packs().values(), key=lambda p: (p.meta.order, p.meta.id))]


@app.get("/api/packs/{pack_id}")
def get_pack_api(pack_id: str):
    try:
        return pack_summary(get_pack(pack_id))
    except PackError as e:
        raise HTTPException(404, str(e))


class WorkspaceIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    pack_id: str
    answers: dict[str, Any] = {}
    seed_demo: bool = True


@app.get("/api/scores")
def scores():
    """The latest scorecard for each pack and test set, and the latest attack run, for the public scores page."""
    res = EVALS_DIR / "results"
    out: dict[str, Any] = {"scorecards": [], "attacks": None}
    if not res.exists():
        return out
    latest: dict[str, Any] = {}
    for p in sorted(res.glob("*.json")):
        tag = p.stem.split("_", 1)[1] if "_" in p.stem else p.stem
        latest[tag] = p
    for tag, p in sorted(latest.items()):
        r = json.loads(p.read_text(encoding="utf-8"))
        if tag == "attacks":
            out["attacks"] = r
            continue
        out["scorecards"].append({"pack": r.get("pack"), "split": r.get("split"), "commit": r.get("commit"), "ran_at": r.get("ran_at"),
                                  "headline": {k: v for k, v in (r.get("headline") or {}).items() if v is not None},
                                  "targets": r.get("targets") or {},
                                  "per_fault_recall": (r.get("matcher") or {}).get("per_fault_recall")})
    return out


@app.get("/api/demo")
def demo_info():
    return demo.info()


@app.post("/api/workspaces/{ws_id}/demo/reset")
def demo_reset(ws_id: str, x_user_id: str | None = Header(None)):
    """Public demo only: a fresh workspace with the same name, pack and demo data; the old one is deleted with all its rows."""
    if not config.DEMO_MODE:
        raise HTTPException(404, "starting over is only offered in the public demo")
    with tx() as conn:
        _user(conn, ws_id, x_user_id)
        old = svc.get_workspace(conn, ws_id)
        demo.check_new_workspace(conn)
        w = svc.create_workspace(conn, old["name"], old["pack_id"], {k: v for k, v in old["settings"].items() if k != "check_overrides"})
        svc.seed_demo(conn, w["id"])
        demo.delete_workspace(conn, ws_id)
        return svc.get_workspace(conn, w["id"])


@app.post("/api/workspaces")
def create_ws(body: WorkspaceIn):
    with tx() as conn:
        demo.check_new_workspace(conn)
        w = svc.create_workspace(conn, body.name, body.pack_id, body.answers)
        if body.seed_demo:
            svc.seed_demo(conn, w["id"])
        return svc.get_workspace(conn, w["id"])


@app.get("/api/workspaces/{ws_id}")
def get_ws(ws_id: str):
    with tx() as conn:
        w = svc.get_workspace(conn, ws_id)
        w["pack"] = pack_summary(get_pack(w["pack_id"]))
        return w


class PackSwitchIn(BaseModel):
    pack_id: str
    answers: dict[str, Any] = {}
    seed_demo: bool = False  # also load the new pack's demo data (clients, history, charge codes)


@app.post("/api/workspaces/{ws_id}/pack")
def switch(ws_id: str, body: PackSwitchIn, x_user_id: str | None = Header(None)):
    with tx() as conn:
        u = _user(conn, ws_id, x_user_id)
        if svc.user_role(conn, ws_id, u) != "owner":
            raise HTTPException(403, "only the owner can change the business pack")
        return svc.switch_pack(conn, ws_id, body.pack_id, u, body.answers, seed=body.seed_demo)


@app.get("/api/workspaces/{ws_id}/kpis")
def kpis(ws_id: str):
    with tx() as conn:
        w, pack = svc.ws_pack(conn, ws_id)
        allowed = {v.name for v in pack.analytics.views}
        out = []
        for k in pack.analytics.kpis:
            try:
                sql = check_and_rewrite(fill_template(k.sql, w["settings"]), allowed, ws_id)
                _, rows = run_readonly(conn.connection.driver_connection, sql, allowed)
                v = rows[0][0] if rows else None
            except SqlRejected as e:
                v = None
            out.append({"id": k.id, "label": k.label, "format": k.format, "value": v})
        return out


class DocIn(BaseModel):
    filename: str | None = None
    text: str = Field(min_length=1, max_length=MAX_UPLOAD)


def _doc_summary(r) -> dict:
    rd = dbm.loads(r["read_json"], {}) or {}
    return {"id": r["id"], "filename": r["filename"], "doc_type": r["doc_type"], "language": r["language"], "state": r["state"],
            "set_id": r["set_id"], "link_key": r["link_key"], "min_confidence": r["min_confidence"], "created_at": r["created_at"],
            "uploaded_by": r["uploaded_by"], "problems": rd.get("problems", []), "warnings": rd.get("warnings", []), "tier": rd.get("tier")}


@app.post("/api/workspaces/{ws_id}/documents")
def upload_json(ws_id: str, body: DocIn, x_user_id: str | None = Header(None)):
    with tx() as conn:
        u = _user(conn, ws_id, x_user_id)
        demo.check_new_document(conn, ws_id)
        return svc.ingest_document(conn, ws_id, body.text, body.filename, u, _gw(conn))


@app.post("/api/workspaces/{ws_id}/documents/file")
async def upload_file(ws_id: str, file: UploadFile = File(...), x_user_id: str | None = Header(None)):
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "file too large (2 MB max)")
    name = (file.filename or "").lower()
    if name.endswith(".pdf") or data.startswith(b"%PDF"):
        try:
            pdf = pdf_to_text(data)
        except PdfError as e:
            raise HTTPException(415, f"this PDF cannot be read: {e}")
        if not pdf.has_text:
            raise HTTPException(422, "this PDF has no text in it, so it is probably a scan. Scans and photos are read by "
                                     "the hosted vision model, which is added at the end of the build.")
        text = pdf.text
    elif not name.endswith((".txt", ".md", ".csv")):
        raise HTTPException(415, "for now upload text files (.txt) or PDFs that contain text. Photos are read by the hosted "
                                 "vision model, which is added at the end of the build.")
    else:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(415, "the file is not UTF-8 text")
    with tx() as conn:
        u = _user(conn, ws_id, x_user_id)
        demo.check_new_document(conn, ws_id)
        return svc.ingest_document(conn, ws_id, text, file.filename, u, _gw(conn))


@app.get("/api/workspaces/{ws_id}/documents")
def list_docs(response: Response, ws_id: str, limit: int = Query(200, ge=1, le=1000), offset: int = Query(0, ge=0)):
    """One page of documents. X-Total-Count says how many exist, so a screen never says 200 when there are 207."""
    with tx() as conn:
        where = dbm.documents.c.workspace_id == ws_id
        response.headers["X-Total-Count"] = str(conn.execute(select(func.count()).select_from(dbm.documents).where(where)).scalar())
        rows = conn.execute(select(dbm.documents).where(where)
                            .order_by(desc(dbm.documents.c.created_at), desc(dbm.documents.c.id)).limit(limit).offset(offset)).mappings().all()
        return [_doc_summary(r) for r in rows]


@app.get("/api/workspaces/{ws_id}/documents/{doc_id}")
def get_doc(ws_id: str, doc_id: str):
    with tx() as conn:
        r = conn.execute(select(dbm.documents).where(and_(dbm.documents.c.workspace_id == ws_id, dbm.documents.c.id == doc_id))).mappings().first()
        if not r:
            raise HTTPException(404, "document not found")
        return {**_doc_summary(r), "read": dbm.loads(r["read_json"], {}), "raw_text": r["raw_text"]}


@app.post("/api/workspaces/{ws_id}/process")
def process(ws_id: str, x_user_id: str | None = Header(None)):
    with tx() as conn:
        _user(conn, ws_id, x_user_id)
        return svc.process_inbox(conn, ws_id, _gw(conn))


@app.get("/api/workspaces/{ws_id}/demo-inbox")
def demo_inbox(ws_id: str):
    with tx() as conn:
        g = svc.generated_dir(svc.get_workspace(conn, ws_id)["pack_id"])
    d = g / "demo_inbox" if g else None
    return sorted(p.name for p in d.glob("*.txt")) if d and d.exists() else []


@app.post("/api/workspaces/{ws_id}/demo-inbox/load")
def demo_inbox_load(ws_id: str, x_user_id: str | None = Header(None), only: str | None = None):
    with tx() as conn:
        g = svc.generated_dir(svc.get_workspace(conn, ws_id)["pack_id"])
    d = g / "demo_inbox" if g else None
    files = sorted(d.glob("*.txt")) if d and d.exists() else []
    if only:
        files = [f for f in files if f.name == only]
    with tx() as conn:
        u = _user(conn, ws_id, x_user_id)
        demo.check_new_document(conn, ws_id, len(files))
        gw = _gw(conn)
        hint = svc.master_hint(conn, ws_id)
        res = [svc.ingest_document(conn, ws_id, f.read_text(encoding="utf-8"), f.name, u, gw, hint) for f in files]
        return {"uploaded": len(res), "results": res}


def _set_view(conn, ws_id, s, pack) -> dict:
    ev = dbm.loads(s["results_json"], {}) or {}
    failed = [r for r in ev.get("results", []) if not r["passed"]]
    docs = conn.execute(select(dbm.documents.c.id, dbm.documents.c.doc_type, dbm.documents.c.filename, dbm.documents.c.min_confidence)
                        .where(dbm.documents.c.set_id == s["id"])).mappings().all()
    cust = None
    if s["customer_id"]:
        cust = conn.execute(select(dbm.customers.c.name_en, dbm.customers.c.name_ar).where(and_(
            dbm.customers.c.workspace_id == ws_id, dbm.customers.c.id == s["customer_id"]))).mappings().first()
    return {"id": s["id"], "order_number": svc.order_number_of_set(conn, s["id"]) or s["link_key"],
            "link_key": s["link_key"], "state": s["state"], "link_method": s["link_method"], "updated_at": s["updated_at"],
            "customer": dict(cust) if cust else None, "complete": ev.get("complete", False), "missing": ev.get("missing", []),
            "failed": failed, "needs_review": ev.get("needs_review", []), "documents": [dict(d) for d in docs]}


@app.get("/api/workspaces/{ws_id}/sets")
def list_sets(ws_id: str, state: str | None = None):
    with tx() as conn:
        w, pack = svc.ws_pack(conn, ws_id)
        q = select(dbm.match_sets).where(dbm.match_sets.c.workspace_id == ws_id)
        if state:
            q = q.where(dbm.match_sets.c.state.in_(state.split(",")))
        return [_set_view(conn, ws_id, s, pack) for s in conn.execute(q.order_by(desc(dbm.match_sets.c.updated_at))).mappings()]


@app.get("/api/workspaces/{ws_id}/sets/{set_id}")
def get_set(ws_id: str, set_id: str):
    with tx() as conn:
        w, pack = svc.ws_pack(conn, ws_id)
        s = conn.execute(select(dbm.match_sets).where(and_(dbm.match_sets.c.workspace_id == ws_id, dbm.match_sets.c.id == set_id))).mappings().first()
        if not s:
            raise HTTPException(404, "set not found")
        v = _set_view(conn, ws_id, s, pack)
        ev = dbm.loads(s["results_json"], {}) or {}
        v["results"] = ev.get("results", [])
        v["groups"] = ev.get("groups", [])
        v["proposals"] = [_prop(p) for p in conn.execute(select(dbm.proposals).where(dbm.proposals.c.set_id == set_id)).mappings()]
        docs = conn.execute(select(dbm.documents).where(dbm.documents.c.set_id == set_id)).mappings().all()
        v["documents"] = [{**_doc_summary(d), "read": dbm.loads(d["read_json"], {}), "raw_text": d["raw_text"]} for d in docs]
        return v


def _prop(p) -> dict:
    return {k: (dbm.loads(p[k], {}) if k.endswith("_json") else p[k]) for k in p.keys()}


@app.get("/api/workspaces/{ws_id}/approvals")
def approvals(ws_id: str, status: str = "pending"):
    with tx() as conn:
        rows = conn.execute(select(dbm.proposals).where(and_(dbm.proposals.c.workspace_id == ws_id, dbm.proposals.c.status.in_(status.split(","))))
                            .order_by(desc(dbm.proposals.c.created_at))).mappings().all()
        out = []
        for p in rows:
            v = _prop(p)
            srow = conn.execute(select(dbm.match_sets.c.link_key, dbm.match_sets.c.results_json)
                                .where(dbm.match_sets.c.id == p["set_id"])).first() if p["set_id"] else None
            # the same warning the order sheet shows: some values were hard to read, so compare with the original first
            v["needs_review"] = bool((dbm.loads(srow[1], {}) or {}).get("needs_review")) if srow else False
            v["order_number"] = (svc.order_number_of_set(conn, p["set_id"]) or srow[0]) if srow else None
            out.append(v)
        return out


class DecisionIn(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    note: str | None = Field(default=None, max_length=1000)
    amount: str | None = None


@app.post("/api/workspaces/{ws_id}/approvals/{prop_id}")
def decide(ws_id: str, prop_id: str, body: DecisionIn, x_user_id: str | None = Header(None)):
    with tx() as conn:
        u = _user(conn, ws_id, x_user_id)
        return svc.decide(conn, ws_id, prop_id, u, body.decision, body.note, body.amount)


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=500)


@app.post("/api/workspaces/{ws_id}/analyst")
def analyst(ws_id: str, body: AskIn, x_user_id: str | None = Header(None)):
    with tx() as conn:
        _user(conn, ws_id, x_user_id)
        w, pack = svc.ws_pack(conn, ws_id)
        custs = [dict(r) for r in conn.execute(select(dbm.customers).where(dbm.customers.c.workspace_id == ws_id)).mappings()]
        out = ask(conn, w, pack, body.question, _gw(conn), custs)
        svc.log(conn, ws_id, x_user_id, "analyst_question", "analyst", "q", {"question": body.question[:200], "refused": out["refused"],
                                                                             "sql": out.get("sql")})
        return out


class TicketIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    customer_id: str | None = None


@app.post("/api/workspaces/{ws_id}/tickets")
def new_ticket(ws_id: str, body: TicketIn, x_user_id: str | None = Header(None)):
    with tx() as conn:
        u = _user(conn, ws_id, x_user_id)
        w, pack = svc.ws_pack(conn, ws_id)
        return handle_ticket(conn, w, pack, body.text, u, _gw(conn), body.customer_id)


@app.get("/api/workspaces/{ws_id}/tickets")
def list_tickets(ws_id: str):
    with tx() as conn:
        rows = conn.execute(select(dbm.tickets).where(dbm.tickets.c.workspace_id == ws_id).order_by(desc(dbm.tickets.c.created_at))).mappings()
        return [{**dict(r), "resolution": dbm.loads(r["resolution_json"], {})} for r in rows]


@app.get("/api/workspaces/{ws_id}/outbox")
def outbox(ws_id: str):
    with tx() as conn:
        return [dict(r) for r in conn.execute(select(dbm.outbox).where(dbm.outbox.c.workspace_id == ws_id).order_by(desc(dbm.outbox.c.created_at))).mappings()]


class CallIn(BaseModel):
    transcript: str = Field(min_length=1, max_length=20000)
    customer_id: str | None = None


@app.post("/api/workspaces/{ws_id}/calls")
def new_call(ws_id: str, body: CallIn, x_user_id: str | None = Header(None)):
    with tx() as conn:
        u = _user(conn, ws_id, x_user_id)
        w = svc.get_workspace(conn, ws_id)
        prods = [dict(r) for r in conn.execute(select(dbm.products).where(dbm.products.c.workspace_id == ws_id)).mappings()]
        custs = [dict(r) for r in conn.execute(select(dbm.customers).where(dbm.customers.c.workspace_id == ws_id)).mappings()]
        return handle_call(conn, w, body.transcript, u, _gw(conn), prods, custs, body.customer_id)


@app.get("/api/workspaces/{ws_id}/calls")
def list_calls(ws_id: str):
    with tx() as conn:
        rows = conn.execute(select(dbm.draft_orders).where(dbm.draft_orders.c.workspace_id == ws_id).order_by(desc(dbm.draft_orders.c.created_at))).mappings()
        return [{**dict(r), "lines": dbm.loads(r["lines_json"], [])} for r in rows]


@app.get("/api/workspaces/{ws_id}/customers")
def list_customers(ws_id: str):
    with tx() as conn:
        return [dict(r) for r in conn.execute(select(dbm.customers).where(dbm.customers.c.workspace_id == ws_id)).mappings()]


@app.get("/api/workspaces/{ws_id}/stock")
def stock(ws_id: str, months: float = 6):
    with tx() as conn:
        rows = conn.execute(dbm.text("SELECT gtin, product_name_en, product_name_ar, batch, expiry, qty_on_hand, value_aed, months_to_expiry "
                                     "FROM v_near_expiry_stock WHERE workspace_id = :ws AND months_to_expiry < :m ORDER BY months_to_expiry LIMIT 300"),
                            {"ws": ws_id, "m": months}).mappings()
        # expired batches are listed too, but marked, so a total of "expires within N months" never adds stock that already expired
        return [{**dict(r), "expired": (r["months_to_expiry"] or 0) < 0} for r in rows]


@app.get("/api/workspaces/{ws_id}/stock/summary")
def stock_summary(ws_id: str, months: float = 6):
    """The same two numbers everywhere: stock that expires within N months (as Today and Ask Daftar count it) and stock already expired."""
    with tx() as conn:
        q = ("SELECT COUNT(*) AS batches, ROUND(COALESCE(SUM(value_aed), 0), 2) AS value_aed FROM v_near_expiry_stock "
             "WHERE workspace_id = :ws AND months_to_expiry >= :lo AND months_to_expiry < :hi")
        near = conn.execute(dbm.text(q), {"ws": ws_id, "lo": 0, "hi": months}).mappings().first()
        gone = conn.execute(dbm.text(q), {"ws": ws_id, "lo": -10_000, "hi": 0}).mappings().first()
        return {"months": months, "expiring": dict(near), "expired": dict(gone)}


@app.get("/api/workspaces/{ws_id}/audit")
def audit(response: Response, ws_id: str, limit: int = Query(200, ge=1, le=2000), offset: int = Query(0, ge=0),
          entity_id: str | None = None):
    """Newest first, one page at a time. X-Total-Count says how many entries exist; `label` is what a person
    recognises (the order number as printed, the file name, the fix and its order), never an internal id."""
    with tx() as conn:
        cond = dbm.audit.c.workspace_id == ws_id
        if entity_id:
            cond = and_(cond, dbm.audit.c.entity_id == entity_id)
        response.headers["X-Total-Count"] = str(conn.execute(select(func.count()).select_from(dbm.audit).where(cond)).scalar())
        rows = conn.execute(select(dbm.audit).where(cond).order_by(desc(dbm.audit.c.seq)).limit(limit).offset(offset)).mappings().all()
        labels = svc.audit_labels(conn, ws_id, [(r["entity"], r["entity_id"]) for r in rows])
        return [{**dict(r), "detail": dbm.loads(r["detail_json"], {}), "label": labels.get((r["entity"], r["entity_id"]))} for r in rows]


@app.get("/api/workspaces/{ws_id}/control")
def control(ws_id: str):
    with tx() as conn:
        c = dbm
        n_docs = conn.execute(select(func.count()).select_from(c.documents).where(c.documents.c.workspace_id == ws_id)).scalar()
        n_read = conn.execute(select(func.count()).select_from(c.documents).where(and_(c.documents.c.workspace_id == ws_id,
                                                                                      c.documents.c.state != "failed"))).scalar()
        states = dict(conn.execute(select(c.match_sets.c.state, func.count()).where(c.match_sets.c.workspace_id == ws_id)
                                   .group_by(c.match_sets.c.state)).all())
        done = sum(v for k, v in states.items() if k != "linked")
        auto = states.get("matched", 0)
        by_check: dict[str, int] = {}
        for (rj,) in conn.execute(select(c.match_sets.c.results_json).where(and_(c.match_sets.c.workspace_id == ws_id,
                                                                                  c.match_sets.c.state.in_(["exception", "fix_proposed"])))):
            for r in (dbm.loads(rj, {}) or {}).get("results", []):
                if not r["passed"]:
                    by_check[r["check_id"]] = by_check.get(r["check_id"], 0) + 1
        calls = conn.execute(select(c.model_calls.c.task, c.model_calls.c.tier, func.count(), func.sum(c.model_calls.c.est_cost_usd))
                             .where(c.model_calls.c.workspace_id == ws_id).group_by(c.model_calls.c.task, c.model_calls.c.tier)).all()
        est = sum(r[3] or 0 for r in calls)
        writes = conn.execute(select(func.count()).select_from(c.erp_writes).where(c.erp_writes.c.workspace_id == ws_id)).scalar()
        pend = conn.execute(select(func.count()).select_from(c.proposals).where(and_(c.proposals.c.workspace_id == ws_id,
                                                                                    c.proposals.c.status == "pending"))).scalar()
        cards = sorted((EVALS_DIR / "results").glob("*_dev.json"))
        score = json.loads(cards[-1].read_text())["headline"] if cards else None
        locked = sorted((EVALS_DIR / "results").glob("*_locked.json"))
        return {"documents": n_docs, "documents_read": n_read, "documents_not_recognised": n_docs - n_read, "sets_by_state": states, "auto_match_rate": round(auto / done, 3) if done else None,
                "open_exceptions_by_check": by_check, "pending_approvals": pend, "writes": writes,
                "model_calls": [{"task": r[0], "tier": r[1], "calls": r[2], "est_cost_usd": round(r[3] or 0, 5)} for r in calls],
                "est_model_cost_usd": round(est, 4), "est_cost_per_document_usd": round(est / n_docs, 5) if n_docs else None,
                "actual_cost_usd": 0.0, "latest_dev_scorecard": score,
                "latest_locked_scorecard": json.loads(locked[-1].read_text())["headline"] if locked else None}


# ---------------- feature routes kept in their own files ----------------
from daftar.api.routes_einvoice import router as _einvoice_router  # noqa: E402

app.include_router(_einvoice_router)
from daftar.api.routes_learning import router as _learning_router  # noqa: E402

app.include_router(_learning_router)
from daftar.api.routes_packgen import router as _packgen_router  # noqa: E402

app.include_router(_packgen_router)
# the small additions: search, Excel export, time saved, payment reminders, notes and owners, audit tamper check
from daftar.api.routes_auditcheck import router as _auditcheck_router  # noqa: E402
from daftar.api.routes_export import router as _export_router  # noqa: E402
from daftar.api.routes_notes import router as _notes_router  # noqa: E402
from daftar.api.routes_reminders import router as _reminders_router  # noqa: E402
from daftar.api.routes_search import router as _search_router  # noqa: E402
from daftar.api.routes_timesaved import router as _timesaved_router  # noqa: E402

for _r in (_auditcheck_router, _export_router, _notes_router, _reminders_router, _search_router, _timesaved_router):
    app.include_router(_r)
