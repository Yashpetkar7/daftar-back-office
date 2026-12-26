"""The six small additions: search everywhere, Excel export, time-saved counter, payment reminder drafts,
notes and owners on problem orders, and the audit log tamper check."""
import io
import zipfile
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st
from sqlalchemy import select, text

from daftar import db as dbm
from daftar import services_reminders as rem
from daftar.api.app import app
from daftar.engine.audit_seal import GENESIS, entry_hash, verify
from daftar.engine.xlsx import col_name, read_back, workbook
from daftar.services_search import norm

C = TestClient(app)


@pytest.fixture(scope="module")
def live(generated):
    """A pharma workspace with the demo inbox read and checked, through the API."""
    w = C.post("/api/workspaces", json={"name": "Extras", "pack_id": "pharma_distributor", "answers": {}, "seed_demo": True}).json()
    users = {u["role"]: u["id"] for u in w["users"]}
    h = {"X-User-Id": users["owner"]}
    assert C.post(f"/api/workspaces/{w['id']}/demo-inbox/load", headers=h, json={}).status_code == 200
    assert C.post(f"/api/workspaces/{w['id']}/process", headers=h, json={}).status_code == 200
    sets = C.get(f"/api/workspaces/{w['id']}/sets").json()
    problem = next(s for s in sets if s["failed"])
    return {"ws": w["id"], "u": users, "h": h, "sets": sets, "problem": problem}


def H(live, role="owner"):
    return {"X-User-Id": live["u"][role]}


# ---------- 8. tamper check ----------

def test_untouched_log_checks_clean(live):
    r = C.get(f"/api/workspaces/{live['ws']}/audit/check").json()
    assert r["ok"] and r["entries"] > 20 and r["sealed"] == r["entries"] and r["problem_count"] == 0 and len(r["head_hash"]) == 64


def _ws_engine_copy(live):
    """Tamper on a copy of one workspace's audit rows, in memory, so the shared database stays clean."""
    src = dbm.get_engine()
    eng = dbm.get_engine("sqlite:///:memory:")
    with src.connect() as a, eng.begin() as b:
        b.execute(text("DELETE FROM audit")); b.execute(text("DELETE FROM audit_seals"))
        for t in (dbm.audit, dbm.audit_seals):
            rows = [dict(r) for r in a.execute(select(t).where(t.c.workspace_id == live["ws"])).mappings()]
            if rows:
                b.execute(t.insert(), rows)
    return eng


@pytest.mark.parametrize("how,expect", [
    ("UPDATE audit SET actor = 'someone_else' WHERE seq = (SELECT seq FROM audit ORDER BY seq LIMIT 1 OFFSET 5)", "changed"),
    ("UPDATE audit SET detail_json = '{\"amount\": \"1.00\"}' WHERE seq = (SELECT MAX(seq) FROM audit)", "changed"),
    ("DELETE FROM audit WHERE seq = (SELECT seq FROM audit ORDER BY seq LIMIT 1 OFFSET 7)", "removed"),
    ("INSERT INTO audit (workspace_id, ts, actor, kind, entity, entity_id, detail_json) SELECT workspace_id, ts, 'x', 'state', 'set', 'set_fake', '{}' FROM audit LIMIT 1", "added"),
])
def test_any_change_to_the_log_is_named(live, how, expect):
    eng = _ws_engine_copy(live)
    with eng.begin() as c:
        c.execute(text(how))
        r = verify(c, live["ws"])
    assert not r["ok"] and expect in {p["problem"] for p in r["problems"]}


def test_a_rebuilt_chain_is_caught_by_the_saved_head(live):
    saved = C.get(f"/api/workspaces/{live['ws']}/audit/check").json()["head_hash"]
    eng = _ws_engine_copy(live)
    with eng.begin() as c:
        c.execute(text("DELETE FROM audit WHERE seq = (SELECT MAX(seq) FROM audit)"))
        c.execute(text("DELETE FROM audit_seals WHERE seq NOT IN (SELECT seq FROM audit)"))
        assert verify(c, live["ws"])["ok"]  # someone deleted the last entry and its seal: the chain alone looks fine
        r = verify(c, live["ws"], saved)
    assert not r["ok"] and r["matches_saved_head"] is False


@settings(max_examples=300, deadline=None)
@given(st.dictionaries(st.sampled_from(["actor", "kind", "entity_id", "to_state", "detail_json", "ts"]), st.text(max_size=20), min_size=1))
def test_every_field_change_changes_the_hash(change):
    row = {"seq": 7, "workspace_id": "ws_a", "ts": "2026-12-26T10:00:00Z", "actor": "u1", "kind": "state", "entity": "set",
           "entity_id": "set_1", "from_state": "linked", "to_state": "checked", "detail_json": "{}", "pack_version": "0.1.0"}
    h = entry_hash(GENESIS, row)
    other = {**row, **change}
    assert (entry_hash(GENESIS, other) == h) == (other == row)
    assert entry_hash("1" * 64, row) != h


# ---------- 7. notes and owners ----------

def test_notes_and_owner_on_a_problem_order(live):
    sid, ws = live["problem"]["id"], live["ws"]
    r = C.post(f"/api/workspaces/{ws}/sets/{sid}/notes", headers=H(live, "clerk"), json={"text": "  Called the pharmacy, they agree  "})
    assert r.status_code == 200 and r.json()["text"] == "Called the pharmacy, they agree" and r.json()["author_name"]
    r = C.put(f"/api/workspaces/{ws}/sets/{sid}/owner", headers=H(live), json={"owner": live["u"]["clerk"], "due_date": "2027-01-15"})
    assert r.status_code == 200 and r.json()["owner"]["due_date"] == "2027-01-15"
    got = C.get(f"/api/workspaces/{ws}/sets/{sid}/notes").json()
    assert got["owner"]["owner"] == live["u"]["clerk"] and len(got["notes"]) == 1
    assert C.get(f"/api/workspaces/{ws}/owners").json()[sid]["notes"] == 1
    kinds = [a["kind"] for a in C.get(f"/api/workspaces/{ws}/audit", params={"entity_id": sid}).json()]
    assert "note" in kinds and "owner" in kinds


def test_notes_and_owners_refuse_bad_input(live):
    sid, ws = live["problem"]["id"], live["ws"]
    assert C.post(f"/api/workspaces/{ws}/sets/{sid}/notes", headers=H(live), json={"text": "   "}).status_code == 400
    assert C.post(f"/api/workspaces/{ws}/sets/{sid}/notes", headers=H(live), json={"text": "x" * 2001}).status_code == 422
    assert C.post(f"/api/workspaces/{ws}/sets/{sid}/notes", json={"text": "no user"}).status_code == 401
    assert C.put(f"/api/workspaces/{ws}/sets/{sid}/owner", headers=H(live), json={"owner": "u_not_here"}).status_code == 400
    assert C.put(f"/api/workspaces/{ws}/sets/{sid}/owner", headers=H(live), json={"owner": live["u"]["clerk"], "due_date": "15/01/27"}).status_code == 400
    assert C.post(f"/api/workspaces/{ws}/sets/set_nope/notes", headers=H(live), json={"text": "x"}).status_code == 400
    assert C.put(f"/api/workspaces/{ws}/sets/{sid}/owner", headers=H(live), json={"owner": None}).json()["owner"] is None


# ---------- 3. search ----------

def test_search_finds_orders_customers_and_papers(live):
    ws, num = live["ws"], live["problem"]["order_number"]
    r = C.get(f"/api/workspaces/{ws}/search", params={"q": num.lower().replace("-", " ")}).json()
    orders = next(g for g in r["groups"] if g["group"] == "orders")["hits"]
    assert any(h["id"] == live["problem"]["id"] and h["screen"] == "exceptions" for h in orders)
    assert any(g["group"] == "papers" for g in r["groups"])
    name = live["problem"]["customer"]["name_ar"]
    r = C.get(f"/api/workspaces/{ws}/search", params={"q": name.replace("ة", "ه")}).json()
    assert any(g["group"] in ("customers", "orders") for g in r["groups"])
    assert C.get(f"/api/workspaces/{ws}/search", params={"q": "a"}).status_code == 400
    assert C.get(f"/api/workspaces/{ws}/search", params={"q": "zzqqxx-none"}).json()["total"] == 0


def test_search_stays_in_its_workspace(live):
    other = C.post("/api/workspaces", json={"name": "Other", "pack_id": "pharma_distributor", "answers": {}, "seed_demo": False}).json()
    r = C.get(f"/api/workspaces/{other['id']}/search", params={"q": live["problem"]["order_number"]}).json()
    assert r["total"] == 0


@given(st.text(max_size=40))
def test_norm_is_stable(s):
    assert norm(norm(s)) == norm(s)


# ---------- 4. Excel export ----------

@pytest.mark.parametrize("kind", ["exceptions", "approvals", "audit"])
def test_exports_open_and_hold_the_screen_rows(live, kind):
    r = C.get(f"/api/workspaces/{live['ws']}/export/{kind}", headers=H(live))
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert r.headers["content-disposition"].endswith('.xlsx"')
    [rows] = read_back(r.content)
    assert len(rows) > 1 and all(len(x) == len(rows[0]) for x in rows[1:])
    if kind == "exceptions":
        assert live["problem"]["order_number"] in {x[0] for x in rows[1:]}


def test_export_needs_a_person_and_is_logged(live):
    assert C.get(f"/api/workspaces/{live['ws']}/export/audit").status_code == 401
    assert C.get(f"/api/workspaces/{live['ws']}/export/passwords", headers=H(live)).status_code == 400
    C.get(f"/api/workspaces/{live['ws']}/export/approvals", headers=H(live), params={"lang": "ar"})
    log = C.get(f"/api/workspaces/{live['ws']}/audit", params={"limit": 5}).json()
    assert any(a["kind"] == "export" and a["detail"]["what"] == "approvals" for a in log)


@settings(max_examples=150, deadline=None)
@given(st.lists(st.lists(st.one_of(st.none(), st.text(max_size=30), st.integers(-10**9, 10**9),
                                   st.decimals(allow_nan=False, allow_infinity=False, places=2, min_value=-10**6, max_value=10**6)),
                         min_size=3, max_size=3), max_size=20))
def test_xlsx_round_trip_keeps_every_value_as_written(rows):
    data = workbook([("S", ["a", "b", "c"], rows)])
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.testzip() is None
        assert b"<f>" not in z.read("xl/worksheets/sheet1.xml")  # never a formula
    back = read_back(data)[0]
    assert back[0] == ["a", "b", "c"] and len(back) == len(rows) + 1


def test_col_names():
    assert [col_name(i) for i in (0, 25, 26, 701, 702)] == ["A", "Z", "AA", "ZZ", "AAA"]


# ---------- 5. time saved ----------

def test_time_saved_counts_with_shown_assumptions(live):
    ws = live["ws"]
    r = C.get(f"/api/workspaces/{ws}/time-saved").json()
    c, a = r["counts"], r["assumptions"]
    assert a["are_defaults"] and c["orders_checked"] >= len([s for s in live["sets"] if s["state"] != "linked"]) - 1
    want = c["orders_checked"] * (a["order_minutes_by_hand"] - a["order_minutes_with_daftar"]) + \
        c["problems_found"] * (a["problem_minutes_by_hand"] - a["problem_minutes_with_daftar"])
    assert r["minutes_saved"] == want and str(c["orders_checked"]) in r["formula"]
    r2 = C.put(f"/api/workspaces/{ws}/time-saved/assumptions", headers=H(live, "approver"),
               json={"order_minutes_by_hand": 20, "hourly_cost_aed": 80}).json()
    assert r2["assumptions"]["order_minutes_by_hand"] == 20 and not r2["assumptions"]["are_defaults"] and r2["value_aed"] is not None


def test_time_saved_assumptions_are_guarded(live):
    ws = live["ws"]
    assert C.put(f"/api/workspaces/{ws}/time-saved/assumptions", headers=H(live, "clerk"), json={"order_minutes_by_hand": 5}).status_code == 400
    assert C.put(f"/api/workspaces/{ws}/time-saved/assumptions", headers=H(live), json={"order_minutes_by_hand": -1}).status_code == 400
    assert C.put(f"/api/workspaces/{ws}/time-saved/assumptions", headers=H(live),
                 json={"order_minutes_by_hand": 2, "order_minutes_with_daftar": 3}).status_code == 400


# ---------- 6. payment reminders ----------

def test_reminder_drafts_cover_overdue_invoices_only_and_send_nothing(live):
    ws = live["ws"]
    od = C.get(f"/api/workspaces/{ws}/reminders/overdue").json()
    assert od and all(i["days_overdue"] > 0 for c in od for i in c["invoices"])
    c = next(x for x in od if x["invoices"])
    outbox_before = len(C.get(f"/api/workspaces/{ws}/outbox").json())
    for lang in ("en", "ar"):
        d = C.post(f"/api/workspaces/{ws}/reminders", headers=H(live, "clerk"), json={"customer_id": c["customer_id"], "language": lang}).json()
        assert d["state"] == "draft" and d["tone"] == c["tone"] and d["total_aed"] == c["total_aed"]
        for i in c["invoices"]:
            assert i["invoice_number"] in d["body"]
        assert "IBAN" not in d["body"] and "iban" not in d["body"].lower()
    assert len(C.get(f"/api/workspaces/{ws}/outbox").json()) == outbox_before  # nothing queued to send
    e = C.patch(f"/api/workspaces/{ws}/reminders/{d['id']}", headers=H(live), json={"body": "Edited text"}).json()
    assert e["body"] == "Edited text"
    m = C.post(f"/api/workspaces/{ws}/reminders/{d['id']}/mark", headers=H(live), json={"outcome": "marked_sent"}).json()
    assert m["state"] == "marked_sent"
    assert C.patch(f"/api/workspaces/{ws}/reminders/{d['id']}", headers=H(live), json={"body": "again"}).status_code == 400
    assert C.post(f"/api/workspaces/{ws}/reminders", headers=H(live), json={"customer_id": "C_none"}).status_code == 400


def test_disputed_invoices_are_left_out_of_reminders(live):
    with dbm.get_engine().connect() as conn:
        for c in rem.overdue(conn, live["ws"]):
            assert not ({i["invoice_number"] for i in c["invoices"]} & {i["invoice_number"] for i in c["disputed"]})


@settings(max_examples=200, deadline=None)
@given(st.lists(st.tuples(st.from_regex(r"INV-[0-9]{4}", fullmatch=True), st.integers(1, 200),
                          st.decimals(min_value=Decimal("0.01"), max_value=Decimal("99999.99"), places=2)), min_size=1, max_size=6),
       st.sampled_from(["en", "ar"]))
def test_every_invoice_and_the_total_appear_in_the_draft(invs, lang):
    items = [{"invoice_number": n, "due_date": "2026-11-01", "outstanding_aed": str(a), "days_overdue": d} for n, d, a in invs]
    tone = rem.tone_for(max(d for _, d, _ in invs))
    subject, body = rem.compose("Biz", "Sara", "Cust", "عميل", items, tone, lang)
    total = f"{sum(a for _, _, a in invs):,.2f}"
    assert total in body and all(i["invoice_number"] in body for i in items) and subject
