"""Build your own pack, with the database: draft a pack from sample papers, let a person edit and re-check it,
and save it (owner only) so it can be picked at sign-up or in the pack switch.

The draft is checked twice before it can be saved: the pack schema (with every cross-reference), and a dry run that
reads every sample paper with the new pack and runs its checks on them.
"""
from __future__ import annotations

import hashlib
import re
import uuid

import yaml
from sqlalchemy import and_, desc, select, update
from sqlalchemy.engine import Connection

from daftar.common import now_iso
from daftar.config import CUSTOM_PACKS_DIR
from daftar.db import dumps, loads, pack_drafts
from daftar.engine.audit import log
from daftar.engine.matcher.checks import Doc, SetContext, evaluate
from daftar.engine.packgen.draft import MAX_CHARS, MAX_SAMPLES, _slug, build_pack
from daftar.engine.reader.pipeline import flat_values, read_document
from daftar.models.gateway import ModelGateway
from daftar.packs.loader import PackError, available_packs, default_settings, parse_pack, trying_pack
from daftar.services import ServiceError, get_workspace, user_role

SAVERS = ("owner",)


def dry_run(pack, samples: list[dict], gateway: ModelGateway | None = None) -> dict:
    """Read each sample with the new pack, then run its checks on the samples as one set."""
    gw = gateway or ModelGateway()
    out, docs = [], []
    with trying_pack(pack):
        return _dry_run(pack, samples, gw, out, docs)


def _dry_run(pack, samples, gw, out, docs) -> dict:
    for i, s in enumerate(samples):
        r = read_document(s["text"], pack, gw)
        fl = flat_values(r)
        dt = fl["doc_type"]
        want = len(pack.documents[dt].fields) if dt in pack.documents else 0
        got = sum(1 for v in fl["fields"].values() if v is not None)
        out.append({"filename": s.get("filename"), "doc_type": dt, "fields_read": got, "fields_in_pack": want,
                    "lines_read": len(fl["lines"]), "problems": r.get("problems", [])[:8]})
        if dt in pack.documents:
            docs.append(Doc(f"sample{i}", dt, fl["fields"], fl["lines"], i))
    ev = evaluate(pack, default_settings(pack), docs, SetContext()) if docs else {"complete": False, "missing": [], "results": []}
    return {"samples": out, "set_complete": ev["complete"], "missing": ev.get("missing", []),
            "checks": [{"check_id": r["check_id"], "passed": r["passed"], "unknown": r.get("unknown", False),
                        "detail": r.get("detail_en")} for r in ev.get("results", [])]}


def _report(pack_dict: dict, notes: list[str], guesses: list[str], samples: list[dict]) -> tuple[dict, str | None]:
    text = yaml.safe_dump(pack_dict, allow_unicode=True, sort_keys=False, width=140)
    try:
        pack = parse_pack(text, "draft")
    except PackError as e:
        return {"valid": False, "errors": str(e).split("\n")[:20], "guesses": guesses, "notes": notes}, text
    m = pack.matching
    return {"valid": True, "errors": [], "guesses": guesses, "notes": notes,
            "summary": {"documents": [{"id": k, "name": d.name.get("en"), "fields": [{"name": f.name, "type": f.type, "label": f.synonyms[:1]}
                                                                                  for f in d.fields],
                                       "line_fields": [{"name": f.name, "type": f.type, "label": f.synonyms[:1]} for f in d.line_fields]}
                                      for k, d in pack.documents.items()],
                        "link_by": m.link_by, "line_key": m.line_key, "set": m.set,
                        "roles": {k: (v.alias if v else None) for k, v in (("billed", m.roles.billed), ("agreed", m.roles.agreed),
                                                                          ("received", m.roles.received))},
                        "checks": [{"id": c.id, "type": c.type, "label": c.label.get("en")} for c in m.checks]},
            "dry_run": dry_run(pack, samples)}, text


def _pack_id(business_name: str, ws_id: str) -> str:
    base = _slug(business_name, "my_business")[:24]
    return f"custom_{base}_{hashlib.sha256((business_name + ws_id).encode()).hexdigest()[:6]}"


def draft_from_samples(conn: Connection, ws_id: str, user_id: str, business_name: str, samples: list[dict],
                       gateway: ModelGateway | None = None) -> dict:
    get_workspace(conn, ws_id)
    if not samples:
        raise ServiceError("add at least one sample paper")
    if len(samples) > MAX_SAMPLES:
        raise ServiceError(f"at most {MAX_SAMPLES} sample papers")
    for s in samples:
        if len(s["text"]) > MAX_CHARS:
            raise ServiceError(f"{s.get('filename')}: too long for a sample ({MAX_CHARS} characters max)")
    gw = gateway or ModelGateway()
    res = gw.call("draft_pack", {"samples": samples, "business_name": business_name}, workspace_id=ws_id)
    pid = _pack_id(business_name, ws_id)
    pack_dict, notes = build_pack(res.output, business_name, pid)
    report, text = _report(pack_dict, notes, res.output.get("guesses", []), samples)
    did = "draft_" + uuid.uuid4().hex[:10]
    conn.execute(pack_drafts.insert().values(id=did, workspace_id=ws_id, pack_id=pid, business_name=business_name[:120], yaml=text,
                                             report_json=dumps(report), samples_json=dumps(samples), state="draft",
                                             created_by=user_id, created_at=now_iso()))
    log(conn, ws_id, user_id, "pack_drafted", "pack_draft", did, {"pack_id": pid, "samples": [s.get("filename") for s in samples],
                                                                  "valid": report["valid"]})
    return get_draft(conn, ws_id, did)


def _row(conn, ws_id, did):
    r = conn.execute(select(pack_drafts).where(and_(pack_drafts.c.id == did, pack_drafts.c.workspace_id == ws_id))).mappings().first()
    if r is None:
        raise ServiceError("draft not found")
    return r


def get_draft(conn: Connection, ws_id: str, did: str) -> dict:
    r = _row(conn, ws_id, did)
    return {"id": r["id"], "pack_id": r["pack_id"], "business_name": r["business_name"], "yaml": r["yaml"],
            "report": loads(r["report_json"], {}), "state": r["state"], "created_at": r["created_at"],
            "samples": [s.get("filename") for s in loads(r["samples_json"], [])], "saved_at": r["saved_at"]}


def list_drafts(conn: Connection, ws_id: str) -> list[dict]:
    rows = conn.execute(select(pack_drafts.c.id).where(pack_drafts.c.workspace_id == ws_id).order_by(desc(pack_drafts.c.created_at))).all()
    return [get_draft(conn, ws_id, r[0]) for r in rows]


def check_draft(conn: Connection, ws_id: str, did: str, user_id: str, text: str) -> dict:
    """A person edited the YAML: check it again (schema and dry run) and keep the edit."""
    r = _row(conn, ws_id, did)
    if r["state"] != "draft":
        raise ServiceError("this draft is already saved as a pack")
    if len(text) > 200_000:
        raise ServiceError("the pack text is too long")
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise ServiceError(f"not valid YAML: {e}")
    if not isinstance(raw, dict) or (raw.get("meta") or {}).get("id") != r["pack_id"]:
        raise ServiceError(f"keep meta.id as {r['pack_id']}")
    prev = loads(r["report_json"], {})
    report, _ = _report(raw, prev.get("notes", []), prev.get("guesses", []), loads(r["samples_json"], []))
    conn.execute(update(pack_drafts).where(pack_drafts.c.id == did).values(yaml=text, report_json=dumps(report)))
    log(conn, ws_id, user_id, "pack_draft_checked", "pack_draft", did, {"valid": report["valid"]})
    return get_draft(conn, ws_id, did)


def save_draft(conn: Connection, ws_id: str, did: str, user_id: str) -> dict:
    """Owner only, and only a draft that validates: write it as a pack file, so it can be picked like any other pack."""
    if user_role(conn, ws_id, user_id) not in SAVERS:
        raise ServiceError("only the owner can save a drafted pack")
    from daftar import config
    if config.DEMO_MODE:
        raise ServiceError("saving a pack is off in the public demo; download the file instead")
    r = _row(conn, ws_id, did)
    if r["state"] != "draft":
        raise ServiceError("this draft is already saved")
    try:
        pack = parse_pack(r["yaml"], "draft")
    except PackError as e:
        raise ServiceError(f"the draft does not pass the pack check yet: {str(e)[:300]}")
    if pack.meta.id in available_packs():
        raise ServiceError(f"a pack called {pack.meta.id} already exists")
    if not re.fullmatch(r"custom_[a-z0-9_]{3,60}", pack.meta.id):
        raise ServiceError("a drafted pack's id must start with custom_")
    CUSTOM_PACKS_DIR.mkdir(parents=True, exist_ok=True)
    path = CUSTOM_PACKS_DIR / f"{pack.meta.id}.yaml"
    path.write_text("# Drafted in Daftar's pack builder from sample papers, saved by the owner. Check it before relying on it.\n"
                    + r["yaml"], encoding="utf-8")
    conn.execute(update(pack_drafts).where(pack_drafts.c.id == did).values(state="saved", saved_by=user_id, saved_at=now_iso()))
    log(conn, ws_id, user_id, "pack_saved", "pack_draft", did, {"pack_id": pack.meta.id, "file": path.name})
    return get_draft(conn, ws_id, did)
