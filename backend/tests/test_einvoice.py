"""UAE e-invoice readiness: the 41 mandatory fields of a Tax Invoice (Ministry of Finance, V 1.1, 28 Oct 2026, section 4.1)."""
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st

from daftar.engine.einvoice.readiness import FIELDS, check

GOOD_PROFILE = {"seller_name": "Demo LLC", "seller_legal_registration_id": "TL-1", "seller_legal_registration_type": "TL",
                "seller_address_line": "Street 1", "seller_city": "Dubai", "seller_subdivision": "DU", "payment_means_code": "30",
                "invoice_type_code": "380", "business_process_type": "P1", "specification_identifier": "S1",
                "transaction_type_code": "00000000"}
BUYER = {"name": "Pharmacy", "trn": "100888539336003", "address_line": "Shop 1", "city": "Dubai", "emirate": "Dubai"}
INVOICE = {"fields": {"invoice_number": "INV-1", "invoice_date": "2026-12-18", "due_date": "2027-02-16", "seller_trn": "100234567800003",
                      "buyer_trn": "100888539336003", "customer_name": "Pharmacy", "subtotal": "1661.50", "vat_total": "83.08",
                      "total_with_vat": "1744.58"},
           "lines": [{"qty": 10, "unit_price": "114.75", "vat_rate": 5, "line_total": "1147.50"},
                     {"qty": 4, "unit_price": "128.50", "vat_rate": 5, "line_total": "514.00"}]}


def _status(r):
    return {f["no"]: f["status"] for f in r["fields"]}


def test_all_41_fields_from_the_ministry_list_are_checked():
    r = check(INVOICE, GOOD_PROFILE, BUYER, {"default": "BX"})
    assert sorted(_status(r)) == list(range(1, 42)) and len(FIELDS) == 41
    assert r["source"]["version"] == "V 1.1" and "not the official validator" in r["disclaimer"]["en"]
    assert "ليس المدقق الرسمي" in r["disclaimer"]["ar"]


def test_a_complete_invoice_is_ready_with_only_confirmations_left():
    r = check(INVOICE, GOOD_PROFILE, BUYER, {"default": "BX"})
    assert r["ready"], [f for f in r["fields"] if f["status"] in ("missing", "wrong")]
    assert {n for n, s in _status(r).items() if s == "suggested"} == {37, 41}  # tax category and unit code: a person confirms


def test_every_gap_comes_with_a_fix_in_both_languages():
    r = check({"fields": {}, "lines": []}, {}, None)
    gaps = [f for f in r["fields"] if f["status"] in ("missing", "wrong", "suggested")]
    assert not r["ready"] and len(gaps) > 20
    assert all(f["fix_en"] and f["fix_ar"] for f in gaps)


def test_totals_that_do_not_add_up_are_wrong_not_ready():
    bad = {**INVOICE, "fields": {**INVOICE["fields"], "vat_total": "90.00", "total_with_vat": "1751.50"}}
    r = check(bad, GOOD_PROFILE, BUYER, {"default": "BX"})
    s = _status(r)
    assert s[32] == "wrong" and not r["ready"]
    assert "83.08" in next(f for f in r["fields"] if f["no"] == 32)["fix_en"]


@pytest.mark.parametrize("trn", ["12345", "1002345678000031", "ABC234567800003"])
def test_a_tax_number_that_is_not_15_digits_is_wrong(trn):
    r = check({**INVOICE, "fields": {**INVOICE["fields"], "seller_trn": trn}}, GOOD_PROFILE, BUYER, {"default": "BX"})
    assert _status(r)[15] == "wrong"


def test_fixed_values_follow_the_document():
    r = check(INVOICE, {**GOOD_PROFILE, "seller_electronic_identifier": "9999"}, BUYER, {"default": "BX"})
    assert _status(r)[12] == "wrong"  # "For Businesses registered in the UAE, this will be a fixed value 0235."
    r = check(INVOICE, {**GOOD_PROFILE, "seller_legal_registration_type": "XX"}, BUYER, {"default": "BX"})
    assert _status(r)[14] == "wrong"  # TL, EID, PAS or CD


@settings(max_examples=200, deadline=None)
@given(st.lists(st.tuples(st.integers(1, 500), st.decimals(min_value=Decimal("0.25"), max_value=Decimal("999"), places=2),
                          st.sampled_from([0, 5])), min_size=1, max_size=8))
def test_amounts_are_computed_in_code_and_agree_with_a_correct_invoice(rows):
    from daftar.common import money
    lines = [{"qty": q, "unit_price": str(p), "vat_rate": v, "line_total": str(money(q * p))} for q, p, v in rows]
    sub = sum((money(q * p) for q, p, _ in rows), Decimal("0"))
    vat = money(sum((money(q * p) * v / 100 for q, p, v in rows), Decimal("0")))
    inv = {"fields": {**INVOICE["fields"], "subtotal": str(money(sub)), "vat_total": str(vat), "total_with_vat": str(money(sub + vat))},
           "lines": lines}
    r = check(inv, GOOD_PROFILE, BUYER, {"default": "BX"})
    assert all(_status(r)[n] == "ok" for n in (30, 31, 32, 33, 34)), [f for f in r["fields"] if 30 <= f["no"] <= 34]


@pytest.fixture(scope="module")
def demo(generated):
    from daftar.api.app import app
    c = TestClient(app)
    ws = c.post("/api/workspaces", json={"name": "einv", "pack_id": "pharma_distributor"}).json()["id"]
    H = {"X-User-Id": f"{ws}:clerk"}
    c.post(f"/api/workspaces/{ws}/demo-inbox/load", headers=H)
    c.post(f"/api/workspaces/{ws}/process", headers=H)
    return c, ws


def test_the_demo_shows_gaps_until_the_provider_values_are_set(demo):
    c, ws = demo
    s = c.get(f"/api/workspaces/{ws}/einvoice/summary").json()
    assert s["available"] and s["total"] == 21 and s["ready"] == 0  # 20 orders, one invoice sent twice
    assert {g["no"] for g in s["top_gaps"]} >= {3, 7, 8}  # set by the e-invoicing provider, left empty in the demo
    owner = {"X-User-Id": f"{ws}:owner"}
    r = c.put(f"/api/workspaces/{ws}/einvoice/profile", headers=owner,
              json={"changes": {"invoice_type_code": "380", "business_process_type": "P1", "specification_identifier": "S1"}})
    assert r.status_code == 200
    s2 = c.get(f"/api/workspaces/{ws}/einvoice/summary").json()
    assert s2["ready"] > 0 and {3, 7, 8}.isdisjoint({g["no"] for g in s2["top_gaps"]})


def test_a_missing_buyer_address_is_fixed_from_the_screen(demo):
    c, ws = demo
    s = c.get(f"/api/workspaces/{ws}/einvoice/summary").json()
    for inv in s["invoices"]:
        d = c.get(f"/api/workspaces/{ws}/einvoice/documents/{inv['document_id']}").json()
        st_ = {f["no"]: f["status"] for f in d["fields"]}
        if st_[26] == "missing" and d["customer"]:
            r = c.put(f"/api/workspaces/{ws}/einvoice/customers/{d['customer']['id']}/address",
                      headers={"X-User-Id": f"{ws}:clerk"}, json={"address_line": "Shop 4", "city": "Sharjah"})
            assert r.status_code == 200
            d2 = c.get(f"/api/workspaces/{ws}/einvoice/documents/{inv['document_id']}").json()
            assert {f["no"]: f["status"] for f in d2["fields"]}[26] == "ok"
            return
    pytest.skip("every demo buyer has an address")


def test_only_some_roles_may_change_the_profile_and_values_are_checked(demo):
    c, ws = demo
    assert c.put(f"/api/workspaces/{ws}/einvoice/profile", headers={"X-User-Id": f"{ws}:rep"},
                 json={"changes": {"seller_city": "Ajman"}}).status_code == 400
    assert c.put(f"/api/workspaces/{ws}/einvoice/profile", headers={"X-User-Id": f"{ws}:owner"},
                 json={"changes": {"seller_legal_registration_type": "XX"}}).status_code == 400
    assert c.put(f"/api/workspaces/{ws}/einvoice/profile", headers={"X-User-Id": f"{ws}:owner"},
                 json={"changes": {"password": "x"}}).status_code == 400
    assert c.put(f"/api/workspaces/{ws}/einvoice/profile", json={"changes": {}}).status_code == 401


def test_only_tax_invoices_are_checked(demo):
    c, ws = demo
    po = next(d for d in c.get(f"/api/workspaces/{ws}/documents?limit=1000").json() if d["doc_type"] == "purchase_order")
    assert c.get(f"/api/workspaces/{ws}/einvoice/documents/{po['id']}").status_code == 400
