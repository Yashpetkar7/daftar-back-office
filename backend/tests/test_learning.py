"""Learning from corrections: rules come only from people's decisions, are tested before anyone is asked, and go live
only when an owner or approver approves them."""
import json
from decimal import Decimal

from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st
from sqlalchemy import select

from daftar import db as dbm
from daftar import services as svc
from daftar import services_learning as learn
from daftar.engine.learning.rules import MAX_TOL_PCT, Decision, apply_overrides, settings_with, suggest
from daftar.models.gateway import ModelGateway
from daftar.packs.loader import get_pack

PACK = get_pack("pharma_distributor")


def _price(i, status, pct, note="within our agreed tolerance"):
    right = Decimal("100.00")
    left = right * (1 + Decimal(str(pct)) / 100)
    return Decision(f"p{i}", f"s{i}", status, "credit_note",
                    [{"check_id": "price_matches_po", "passed": False, "left": str(left), "right": str(right), "unknown": False}],
                    note if status == "rejected" else None)


def test_rejections_of_small_differences_suggest_a_tolerance_that_keeps_every_approved_fix():
    ds = [_price(1, "rejected", 3), _price(2, "rejected", 4.6), _price(3, "written", 10)]
    [s] = suggest(PACK, {}, ds)
    assert s["kind"] == "tolerance" and s["check_id"] == "price_matches_po" and s["from"] == 0.5 and s["to"] == 5.0
    assert "you rejected 2 fixes" in s["why_en"] and "10.0%" in s["why_en"] and s["why_ar"]


def test_no_rule_from_one_rejection_or_when_it_would_drop_an_approved_fix():
    assert suggest(PACK, {}, [_price(1, "rejected", 3)]) == []
    assert suggest(PACK, {}, [_price(1, "rejected", 3), _price(2, "rejected", 6), _price(3, "approved", 5)]) == []
    assert suggest(PACK, {}, [_price(1, "rejected", 20), _price(2, "rejected", 25)]) == []  # never looser than the cap


def test_a_rejection_with_other_failed_checks_is_not_evidence():
    d = _price(1, "rejected", 3)
    d.failures.append({"check_id": "batch_matches_dn", "passed": False, "unknown": False})
    assert suggest(PACK, {}, [d, _price(2, "rejected", 4)]) == []


def test_rounding_and_months_rules():
    def vat(i, status, gap):
        return Decision(f"v{i}", f"s{i}", status, "credit_note",
                        [{"check_id": "vat_math", "passed": False, "left": str(Decimal("50.00") + Decimal(str(gap))), "right": "50.00"}])
    [r] = suggest(PACK, {}, [vat(1, "rejected", 0.01), vat(2, "rejected", 0.03), vat(3, "written", 2.5)])
    assert r["kind"] == "rounding" and r["to"] == 0.03

    def exp(i, status, months_left):  # flagged with `months_left` left when the setting is 6
        from datetime import date, timedelta
        limit = date(2027, 7, 1)
        expiry = limit - timedelta(days=round((6 - months_left) * 30.44))
        return Decision(f"e{i}", f"s{i}", status, "expiry_return",
                        [{"check_id": "not_near_expiry", "passed": False, "left": expiry.isoformat(), "right": limit.isoformat()}])
    [m] = suggest(PACK, {"near_expiry_months": 6}, [exp(1, "rejected", 5.4), exp(2, "rejected", 4.6), exp(3, "written", 2.1)])
    assert m["kind"] == "months" and m["setting"] == "near_expiry_months" and m["from"] == 6 and m["to"] == 4


def test_overrides_never_change_the_loaded_pack():
    s = settings_with({"kind": "tolerance", "check_id": "price_matches_po", "field": "tol_pct", "to": 5.0}, {})
    p2 = apply_overrides(PACK, s)
    assert p2.check("price_matches_po").tol_pct == 5.0 and PACK.check("price_matches_po").tol_pct == 0.5
    assert get_pack("pharma_distributor").check("price_matches_po").tol_pct == 0.5


@settings(max_examples=300, deadline=None)
@given(rej=st.lists(st.floats(0.6, 15), min_size=0, max_size=6), app=st.lists(st.floats(0.6, 30), min_size=0, max_size=6))
def test_a_suggested_tolerance_covers_every_rejection_and_no_approval(rej, app):
    ds = [_price(i, "rejected", x) for i, x in enumerate(rej)] + [_price(100 + i, "written", x) for i, x in enumerate(app)]
    for s in suggest(PACK, {}, ds):
        assert s["to"] >= max(rej) - 1e-9 and s["to"] <= MAX_TOL_PCT
        assert all(s["to"] < a for a in app)
        assert len(rej) >= 2


def _price_workspace(engine, generated, n=8):
    """A workspace with clean orders whose only problem is a price above the PO: small drifts and large ones."""
    import random
    from datetime import date
    from daftar.gen.render import Renderer
    from daftar.gen.synth import make_master, make_order_set
    m = make_master(7)
    small, large = [], []
    for seed in range(400):
        s = make_order_set(random.Random(seed), m, 70000 + seed, date(2026, 12, 1), "Z", ["price_drift"], split=False,
                           drop_po_on_invoice=False)
        po = {l["gtin"]: Decimal(l["unit_price"]) for l in s.po["lines"]}
        drift = max((Decimal(l["unit_price"]) - po[l["gtin"]]) / po[l["gtin"]] * 100 for l in s.invoices[0]["lines"])
        (small if drift < 9 else large).append(s)
        if len(small) >= n - 2 and len(large) >= 2:
            break
    pick = small[:n - 2] + large[:2]
    gw = ModelGateway()
    with engine.begin() as conn:
        ws = svc.create_workspace(conn, "learn", "pharma_distributor")["id"]
        svc.seed_demo(conn, ws, generated)
        hint = svc.master_hint(conn, ws)
        for s in pick:
            for d in s.docs():
                text, _ = Renderer(random.Random(1), m, "en_classic", "clean").render(d, s)
                svc.ingest_document(conn, ws, text, d["doc_id"] + ".txt", f"{ws}:clerk", gw, hint)
        svc.process_inbox(conn, ws, gw)
    return ws, pick


def _over(p):
    ev = dbm.loads(p["evidence_json"], {})
    pcts = [(Decimal(x["left"]) - Decimal(x["right"])) / Decimal(x["right"]) * 100 for x in ev["failed"] if x["check_id"] == "price_matches_po"]
    return max(pcts) if pcts else None


def test_rule_is_tested_then_live_only_after_approval_and_can_be_taken_back(engine, generated):
    ws, _ = _price_workspace(engine, generated)
    with engine.begin() as conn:
        props = conn.execute(select(dbm.proposals).where(dbm.proposals.c.workspace_id == ws, dbm.proposals.c.status == "pending")).mappings().all()
        small = [p for p in props if _over(p) is not None and _over(p) < 9]
        assert len(small) >= 2, "the dev set should hold at least two small price drifts"
        for p in props:
            if p in small:
                svc.decide(conn, ws, p["id"], f"{ws}:approver", "reject", "inside the tolerance we agreed")
            else:
                svc.decide(conn, ws, p["id"], f"{ws}:approver", "approve")
        before = svc.get_workspace(conn, ws)["settings"]
        [rule] = learn.suggest_rules(conn, ws, "agent:learner")
        assert rule["state"] == "suggested" and rule["change"]["to"] > 0.5
        assert rule["test"]["history"]["rejected_no_longer_flagged"] >= 2 and rule["test"]["history"]["approved_now_missed"] == 0
        assert rule["test"]["dev"]["available"] and rule["test"]["dev"]["before"]["recall"] is not None
        assert svc.get_workspace(conn, ws)["settings"] == before  # a suggestion changes nothing
        assert learn.suggest_rules(conn, ws, "agent:learner") == []  # the same rule is not suggested twice
    with engine.begin() as conn:
        for who in ("clerk", "rep"):
            try:
                learn.decide_rule(conn, ws, rule["id"], f"{ws}:{who}", "approve")
                raise AssertionError(f"{who} must not put a rule live")
            except svc.ServiceError as e:
                assert "only the owner or an approver" in str(e)
        live = learn.decide_rule(conn, ws, rule["id"], f"{ws}:owner", "approve", "agreed with suppliers")
        assert live["state"] == "live"
        tol = svc.get_workspace(conn, ws)["settings"]["check_overrides"]["price_matches_po"]["tol_pct"]
        assert tol == rule["change"]["to"]
        states = [r["to_state"] for r in conn.execute(select(dbm.audit).where(dbm.audit.c.entity == "rule", dbm.audit.c.entity_id == rule["id"])).mappings()]
        assert states == ["suggested", "live"]
        back = learn.decide_rule(conn, ws, rule["id"], f"{ws}:approver", "retire", "season over")
        assert back["state"] == "retired"
        assert svc.get_workspace(conn, ws)["settings"]["check_overrides"]["price_matches_po"]["tol_pct"] == 0.5


def test_a_live_rule_changes_what_is_flagged(engine, generated):
    ws, pick = _price_workspace(engine, generated, n=4)
    rule = {"kind": "tolerance", "check_id": "price_matches_po", "field": "tol_pct", "from": 0.5, "to": 9.5}
    with engine.begin() as conn:
        w = svc.get_workspace(conn, ws)
        conn.execute(dbm.workspaces.update().where(dbm.workspaces.c.id == ws).values(settings_json=dbm.dumps(settings_with(rule, w["settings"]))))
        drift = {}
        for sh in pick:
            po = {l["gtin"]: Decimal(l["unit_price"]) for l in sh.po["lines"]}
            drift[sh.po["fields"]["po_number"]] = max((Decimal(l["unit_price"]) - po[l["gtin"]]) / po[l["gtin"]] * 100
                                                      for l in sh.invoices[0]["lines"])
        seen = {"cleared": 0, "still": 0}
        for sid, key in conn.execute(select(dbm.match_sets.c.id, dbm.match_sets.c.link_key).where(dbm.match_sets.c.workspace_id == ws)).all():
            conn.execute(dbm.match_sets.update().where(dbm.match_sets.c.id == sid).values(state="linked"))
            ev = svc.evaluate_set(conn, ws, sid)  # check the set again under the rule
            po_no = svc.order_number_of_set(conn, sid)
            flagged = "price_matches_po" in (ev.get("failed") or [])
            if drift[po_no] <= Decimal("9.5"):
                assert not flagged, (po_no, drift[po_no], ev)
                seen["cleared"] += 1
            else:
                assert flagged, (po_no, drift[po_no], ev)
                seen["still"] += 1
        assert seen == {"cleared": 2, "still": 2}


def test_declined_rules_are_kept_and_not_suggested_again(engine, generated):
    ws, _ = _price_workspace(engine, generated)
    with engine.begin() as conn:
        for p in conn.execute(select(dbm.proposals).where(dbm.proposals.c.workspace_id == ws, dbm.proposals.c.status == "pending")).mappings().all():
            svc.decide(conn, ws, p["id"], f"{ws}:approver", "reject" if (_over(p) or 99) < 9 else "approve", "small difference")
        [rule] = learn.suggest_rules(conn, ws, "agent:learner", run_dev_test=False)
        learn.decide_rule(conn, ws, rule["id"], f"{ws}:owner", "decline", "we want to see every difference")
        assert learn.suggest_rules(conn, ws, "agent:learner", run_dev_test=False) == []
        assert learn.get_rule(conn, ws, rule["id"])["decision_note"] == "we want to see every difference"


def test_learning_api_lists_counts_and_keeps_decisions_to_owner_and_approver():
    from daftar.api.app import app
    c = TestClient(app)
    ws = c.post("/api/workspaces", json={"name": "learn api", "pack_id": "pharma_distributor"}).json()["id"]
    assert c.get(f"/api/workspaces/{ws}/learning/rules").json() == []
    assert c.get(f"/api/workspaces/{ws}/learning/decisions").json() == {"rejected": 0, "approved": 0, "needed_per_rule": 2}
    assert c.post(f"/api/workspaces/{ws}/learning/suggest", headers={"X-User-Id": f"{ws}:clerk"}).json() == {"new": []}
    r = c.post(f"/api/workspaces/{ws}/learning/rules/rule_x", headers={"X-User-Id": f"{ws}:clerk"}, json={"decision": "approve"})
    assert r.status_code == 403
    r = c.post(f"/api/workspaces/{ws}/learning/rules/rule_x", headers={"X-User-Id": f"{ws}:owner"}, json={"decision": "approve"})
    assert r.status_code == 409 and "not found" in r.json()["detail"]
