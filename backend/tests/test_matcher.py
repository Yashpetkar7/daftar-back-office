"""Rules 2, 3, 5 and 9, checked on generated order sets (clean documents, so reading is not the variable)."""
import random
from datetime import date, timedelta
from decimal import Decimal

from hypothesis import HealthCheck, given, settings, strategies as st

from daftar.common import add_months, money, vat_of
from daftar.engine.matcher.checks import Doc, SetContext, evaluate
from daftar.engine.matcher.fix import facts_for, guard
from daftar.gen.synth import FAULTS, make_master, make_order_set
from daftar.models.gateway import ModelGateway
from daftar.packs.loader import default_settings, get_pack

M = make_master()
PACK = get_pack("pharma_distributor")
SETTINGS = default_settings(PACK)
CTX = SetContext(master={"customers.trn": {c["trn"] for c in M.customers}})


def _docs(s):
    return [Doc(f"d{i}", d["doc_type"], dict(d["fields"]), [dict(l) for l in d["lines"]], i) for i, d in enumerate(s.docs())]


def _set(seed, faults):
    rng = random.Random(seed)
    return make_order_set(rng, M, seed % 9999, date(2026, 11, 1) + timedelta(days=seed % 40), "P", faults=faults)


sets = st.builds(_set, st.integers(0, 10**6), st.lists(st.sampled_from(FAULTS), max_size=2, unique=True))


@settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(sets)
def test_credit_never_exceeds_disputed_amount(s):
    ev = evaluate(PACK, SETTINGS, _docs(s), CTX)
    if not any(not r["passed"] for r in ev["results"]):
        return
    facts = facts_for(PACK, ev)
    out = ModelGateway().call("propose_fix", {"facts": facts, "allowed_actions": sorted(
        {a for c in facts["failed_checks"] for a in PACK.check(c).fixes})}).output
    g = guard(PACK, facts, out["proposals"])
    inv = s.invoices[0]
    gross = money(Decimal(inv["fields"]["total_with_vat"]))
    for p in g.accepted:
        if p["action_id"] == "credit_note":
            disputed = sum((Decimal(l["credit_aed"]) for l in facts["lines"] if not l["unit_mixup"]), Decimal(0)) + Decimal(facts["vat_overcharge_aed"])
            assert Decimal(p["amount"]) <= money(disputed)
            assert Decimal(p["amount"]) <= gross
            assert Decimal(p["amount"]) > 0


@settings(max_examples=200, deadline=None)
@given(sets, st.decimals(min_value=1, max_value=10**6, places=2))
def test_model_cannot_raise_the_amount(s, inflated):
    ev = evaluate(PACK, SETTINGS, _docs(s), CTX)
    facts = facts_for(PACK, ev)
    allowed = {a for c in facts["failed_checks"] for a in PACK.check(c).fixes}
    if "credit_note" not in allowed:
        return
    code = sum((Decimal(l["credit_aed"]) for l in facts["lines"] if not l["unit_mixup"]), Decimal(0)) + Decimal(facts["vat_overcharge_aed"])
    fake = [{"action_id": "credit_note", "reason_en": "x", "reason_ar": "x", "amount": str(money(code) + inflated), "lines": []}]
    g = guard(PACK, facts, fake)
    for p in g.accepted:
        assert Decimal(p["amount"]) <= money(code)


@settings(max_examples=200, deadline=None)
@given(sets)
def test_totals_add_up_unless_vat_fault(s):
    """Rule 3: generated invoices without a VAT fault always pass the sum check, to 0.01 AED."""
    ev = evaluate(PACK, SETTINGS, _docs(s), CTX)
    vat_fail = [r for r in ev["results"] if r["check_id"] == "vat_math" and not r["passed"]]
    assert bool(vat_fail) == ("vat_error" in s.faults)


@settings(max_examples=200, deadline=None)
@given(sets, st.integers(-200, 400))
def test_stock_inside_the_cutoff_is_never_clean(s, days):
    """Rule 5: any delivered line expiring within the near-expiry cut-off fails a check (set cannot match)."""
    dn = s.dns[0]
    ref = date.fromisoformat(dn["fields"]["delivery_date"])
    dn["lines"][0]["expiry"] = (ref + timedelta(days=days)).isoformat()
    ev = evaluate(PACK, SETTINGS, _docs(s), CTX)
    cutoff = add_months(ref, SETTINGS["near_expiry_months"])
    if date.fromisoformat(dn["lines"][0]["expiry"]) <= cutoff:
        assert any(not r["passed"] and r["check_id"] in ("not_near_expiry", "not_expired") for r in ev["results"])


@settings(max_examples=150, deadline=None)
@given(sets)
def test_every_labelled_fault_is_detected_on_clean_documents(s):
    ev = evaluate(PACK, SETTINGS, _docs(s), CTX)
    failed = {r["check_id"] for r in ev["results"] if not r["passed"]}
    assert set(s.expected_checks) <= failed, (s.faults, failed)
    if not s.faults:
        assert not failed, failed
