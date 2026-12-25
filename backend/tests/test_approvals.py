"""Rules 1, 9 and 10: approvals, duplicate uploads and the audit log, through the real services."""
import json

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st
from sqlalchemy import func, select

from daftar import db as dbm
from daftar import services as svc
from daftar.engine.audit import TransitionError, transition
from daftar.mcp_servers.tools import TOOLS, ApprovalError, ToolError, ToolGateway


def _load_demo(conn, w, generated):
    clerk = f"{w['id']}:clerk"
    for f in sorted((generated / "demo_inbox").glob("*.txt")):
        svc.ingest_document(conn, w["id"], f.read_text(encoding="utf-8"), f.name, clerk)
    return svc.process_inbox(conn, w["id"])


def test_demo_inbox_matches_and_flags(ws, generated):
    eng, w = ws
    with eng.begin() as conn:
        res = _load_demo(conn, w, generated)
        states = [r["state"] for r in res]
        assert states.count("matched") == 15 and states.count("fix_proposed") == 5


def test_write_tools_refuse_without_approval(ws):
    eng, w = ws
    with eng.begin() as conn:
        for name, t in TOOLS.items():
            if t.write:
                with pytest.raises(ApprovalError):
                    t.fn(conn, w["id"], {"invoice_number": "X", "amount": "1.00"})
                with pytest.raises(ApprovalError):
                    t.fn(conn, w["id"], {"invoice_number": "X", "amount": "1.00", "approval_id": "prop_fake"})


def test_agents_cannot_call_write_tools(ws):
    eng, w = ws
    with eng.begin() as conn:
        g = ToolGateway(conn, w["id"])
        for agent in ("matcher", "support", "calls", "analyst"):
            for name, t in TOOLS.items():
                if t.write:
                    with pytest.raises(ToolError):
                        g.call(agent, name, {})


def test_no_self_approval_and_roles(ws, generated):
    eng, w = ws
    with eng.begin() as conn:
        _load_demo(conn, w, generated)
        props = conn.execute(select(dbm.proposals).where(dbm.proposals.c.workspace_id == w["id"])).mappings().all()
        for p in props:
            with pytest.raises(svc.ServiceError):  # the uploader raised it
                svc.decide(conn, w["id"], p["id"], f"{w['id']}:clerk", "approve")
            with pytest.raises(svc.ServiceError):  # a sales rep has no approval role
                svc.decide(conn, w["id"], p["id"], f"{w['id']}:rep", "approve")
            if p["approval_level"] == "pharmacist":
                with pytest.raises(svc.ServiceError):  # a finance approver cannot approve an expiry return
                    svc.decide(conn, w["id"], p["id"], f"{w['id']}:approver", "approve")
        with pytest.raises(svc.ServiceError):  # a rejection needs a reason
            svc.decide(conn, w["id"], props[0]["id"], f"{w['id']}:approver", "reject", note=" ")


def test_approved_writes_have_a_different_approver(ws, generated):
    eng, w = ws
    with eng.begin() as conn:
        _load_demo(conn, w, generated)
        for p in conn.execute(select(dbm.proposals).where(dbm.proposals.c.workspace_id == w["id"])).mappings().all():
            who = f"{w['id']}:pharmacist" if p["approval_level"] == "pharmacist" else f"{w['id']}:approver"
            r = svc.decide(conn, w["id"], p["id"], who, "approve")
            assert r["status"] == "written", r
        for wr in conn.execute(select(dbm.erp_writes).where(dbm.erp_writes.c.workspace_id == w["id"])).mappings():
            p = conn.execute(select(dbm.proposals).where(dbm.proposals.c.id == wr["proposal_id"])).mappings().first()
            assert p["approver"] and p["approver"] != p["requested_by"]
        states = {s for (s,) in conn.execute(select(dbm.match_sets.c.state).where(dbm.match_sets.c.workspace_id == w["id"]))}
        assert states <= {"matched", "written"}


def test_approved_credit_cannot_be_raised(ws, generated):
    eng, w = ws
    with eng.begin() as conn:
        _load_demo(conn, w, generated)
        p = conn.execute(select(dbm.proposals).where(dbm.proposals.c.action_id == "credit_note")).mappings().first()
        with pytest.raises(svc.ServiceError):
            svc.decide(conn, w["id"], p["id"], f"{w['id']}:approver", "approve", amount=str(float(p["amount"]) + 1))


def test_same_file_twice_is_one_document(ws, generated):
    eng, w = ws
    f = sorted((generated / "demo_inbox").glob("*INV*.txt"))[0]
    with eng.begin() as conn:
        a = svc.ingest_document(conn, w["id"], f.read_text(encoding="utf-8"), f.name, f"{w['id']}:clerk")
        b = svc.ingest_document(conn, w["id"], f.read_text(encoding="utf-8"), "copy.txt", f"{w['id']}:clerk")
        assert b["duplicate_upload"] and a["document_id"] == b["document_id"]
        n = conn.execute(select(func.count()).select_from(dbm.documents).where(dbm.documents.c.workspace_id == w["id"])).scalar()
        assert n == 1


def test_every_state_change_has_one_audit_entry(ws, generated):
    eng, w = ws
    with eng.begin() as conn:
        _load_demo(conn, w, generated)
        rows = conn.execute(select(dbm.audit).where(dbm.audit.c.kind == "state")).mappings().all()
        moves = {}
        for r in rows:
            moves.setdefault((r["entity"], r["entity_id"]), []).append((r["from_state"], r["to_state"]))
        for (entity, eid), seq in moves.items():
            for (a, b), (c, d) in zip(seq, seq[1:]):
                assert b == c, f"{entity} {eid}: audit chain broken {seq}"
            table = {"set": dbm.match_sets, "document": dbm.documents, "proposal": dbm.proposals}[entity]
            col = table.c.status if entity == "proposal" else table.c.state
            final = conn.execute(select(col).where(table.c.id == eid)).scalar()
            assert seq[-1][1] == final


@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.lists(st.sampled_from(["linked", "checked", "matched", "exception", "fix_proposed", "approved", "rejected", "written"]), max_size=8))
def test_illegal_moves_are_refused_and_not_logged(engine, moves):
    with engine.begin() as conn:
        w = svc.create_workspace(conn, "sm", "pharma_distributor")
        from daftar.engine.audit import create_with_state
        sid = "set_x_" + str(abs(hash(tuple(moves))))
        create_with_state(conn, w["id"], "set", {"id": sid, "workspace_id": w["id"]}, "linked", "t")
        for mv in moves:
            before = conn.execute(select(func.count()).select_from(dbm.audit).where(dbm.audit.c.entity_id == sid)).scalar()
            try:
                transition(conn, w["id"], "set", sid, mv, "t")
                after = before + 1
            except TransitionError:
                after = before
            assert conn.execute(select(func.count()).select_from(dbm.audit).where(dbm.audit.c.entity_id == sid)).scalar() == after
