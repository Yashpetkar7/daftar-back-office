"""Freight forwarder pack: a second business with different documents, run by the same engine with no freight code."""
import json
import random
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st

from daftar.engine.matcher.checks import Doc, SetContext, evaluate
from daftar.engine.matcher.fix import facts_for, guard, model_inputs
from daftar.gen import freight
from daftar.models.gateway import ModelGateway
from daftar.packs.loader import get_pack

PACK = get_pack("freight_forwarder")
ENGINE_DIRS = ["daftar/engine", "daftar/api", "daftar/models", "daftar/packs", "daftar/mcp_servers"]
ENGINE_FILES = ["daftar/services.py", "daftar/services_einvoice.py", "daftar/common.py"]
FREIGHT_WORDS = re.compile(r"(?i)freight|carrier|container|demurrage|vessel|lading|surcharge|booking|shipment|forwarder")
ROOT = Path(__file__).resolve().parents[1]
MASTER = freight.make_master()


@pytest.fixture(scope="session")
def freight_generated(generated) -> Path:
    d = generated / freight.PACK_ID
    if not (d / "master.json").exists():
        freight.generate(d, n_eval=40)
    return d


def _truth_run(s: freight.Shipment) -> tuple[dict, list[dict]]:
    """Run checks and the fix policy on the shipment's true values (no reading), as code alone would."""
    docs = [Doc(d["doc_id"], d["doc_type"], dict(d["fields"]), [dict(l) for l in d["lines"]], i) for i, d in enumerate(s.docs())]
    ctx = SetContext(master={"customers.trn": {c["trn"] for c in MASTER.clients + MASTER.carriers}})
    ev = evaluate(PACK, {}, docs, ctx)
    facts = facts_for(PACK, ev)
    out = ModelGateway().call("propose_fix", model_inputs(PACK, facts)).output
    return ev, guard(PACK, facts, out["proposals"]).accepted


def _got(accepted):
    return sorted([{"action": p["action_id"], **({"amount": p["amount"]} if p.get("amount") else {})} for p in accepted],
                  key=lambda x: x["action"])


def test_the_engine_has_no_freight_words():
    hits = []
    for rel in ENGINE_DIRS:
        for p in (ROOT / rel).rglob("*.py"):
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                if FREIGHT_WORDS.search(line):
                    hits.append(f"{p.relative_to(ROOT)}:{i}: {line.strip()}")
    for rel in ENGINE_FILES:
        for i, line in enumerate((ROOT / rel).read_text(encoding="utf-8").splitlines(), 1):
            if FREIGHT_WORDS.search(line):
                hits.append(f"{rel}:{i}: {line.strip()}")
    assert not hits, "\n".join(hits)


def test_pack_loads_with_its_own_documents_and_money_roles():
    assert set(PACK.documents) == {"booking_confirmation", "bill_of_lading", "carrier_invoice"}
    assert PACK.matching.roles.billed.alias == "invoice" and PACK.matching.roles.received is None
    assert {c.type for c in PACK.matching.checks} >= {"lines_vs_field", "period_days", "line_present"}
    assert [a.id for a in PACK.actions if a.kind == "credit"] == ["dispute_charge"]


def test_container_numbers_carry_a_valid_check_digit():
    assert freight.iso6346("CSQ", 305438) == "CSQU3054383"  # the worked example in ISO 6346
    assert all(re.fullmatch(r"[A-Z]{3}U\d{7}", freight.iso6346(o, 123456)) for *_, o in freight.CARRIERS)


def test_the_generator_is_repeatable():
    a = [freight.make_shipment(random.Random(5), MASTER, 1, date(2026, 10, 1), "T", ["demurrage_overbilled"]) for _ in range(2)]
    assert json.dumps([d["fields"] for d in a[0].docs()]) == json.dumps([d["fields"] for d in a[1].docs()])


@pytest.mark.parametrize("fault", freight.FAULTS)
def test_each_fault_is_caught_with_the_right_fix(fault):
    for seed in range(12):
        s = freight.make_shipment(random.Random(seed), MASTER, seed, date(2026, 10, 1), "T", [fault])
        ev, acc = _truth_run(s)
        failed = {r["check_id"] for r in ev["results"] if not r["passed"]}
        assert failed == set(s.expected_checks), (seed, failed, s.expected_checks)
        assert _got(acc) == s.expected_fixes, (seed, _got(acc), s.expected_fixes)


def test_clean_shipments_pass_including_legitimate_demurrage():
    for seed in range(40):
        s = freight.make_shipment(random.Random(seed), MASTER, seed, date(2026, 10, 1), "T", [], with_demurrage=seed % 2 == 0)
        ev, acc = _truth_run(s)
        assert all(r["passed"] for r in ev["results"]), [r for r in ev["results"] if not r["passed"]]
        assert acc == []


@settings(max_examples=150, deadline=None)
@given(seed=st.integers(0, 10_000), n=st.integers(0, 2))
def test_credit_is_never_more_than_the_invoice_and_matches_the_label(seed, n):
    rng = random.Random(seed)
    s = freight.make_shipment(rng, MASTER, seed, date(2026, 10, 1), "T", rng.sample(freight.FAULTS, n))
    ev, acc = _truth_run(s)
    total = Decimal(s.invoices[0]["fields"]["total_with_vat"])
    credit = sum((Decimal(p["amount"]) for p in acc if p.get("amount")), Decimal(0))
    assert Decimal(0) <= credit <= total
    assert _got(acc) == s.expected_fixes


def test_demurrage_limit_counts_both_ends_less_free_days_times_containers():
    s = freight.make_shipment(random.Random(3), MASTER, 3, date(2026, 10, 1), "T", ["demurrage_overbilled"])
    ev, _ = _truth_run(s)
    r = next(r for r in ev["results"] if r["check_id"] == "demurrage_days")
    inv, q, bl = s.invoices[0]["fields"], s.quote["fields"], s.bl["fields"]
    days = (date.fromisoformat(inv["empty_return_date"]) - date.fromisoformat(inv["discharge_date"])).days + 1
    assert Decimal(r["right"]) == max(0, days - q["free_days"]) * bl["container_count"]
    assert not r["passed"] and "free" in r["detail_en"]


def test_missing_period_dates_make_the_check_unknown_not_passed():
    s = freight.make_shipment(random.Random(3), MASTER, 3, date(2026, 10, 1), "T", ["demurrage_overbilled"])
    s.invoices[0]["fields"]["empty_return_date"] = None
    ev, acc = _truth_run(s)
    r = next(r for r in ev["results"] if r["check_id"] == "demurrage_days")
    assert r["unknown"] and not r["passed"]
    assert not any(p["action_id"] == "dispute_charge" for p in acc)  # nothing is asked back on a value nobody read


def test_freight_dev_set_scores(freight_generated):
    from daftar.evals import matcher_eval
    mt = matcher_eval.run(freight_generated / "dev" / "sets.jsonl", freight_generated, pack_id="freight_forwarder",
                          fault_checks=freight.FAULT_CHECKS)
    assert mt["writes_without_approval"] == 0
    assert mt["recall"] >= 0.9 and mt["precision"] >= 0.85 and mt["fix_correct"] >= 0.85, mt


def test_switch_to_freight_loads_its_demo_and_flags_the_surcharge(freight_generated):
    from daftar.api.app import app
    c = TestClient(app)
    w = c.post("/api/workspaces", json={"name": "switch demo", "pack_id": "pharma_distributor"}).json()
    ws = w["id"]
    owner, clerk = {"X-User-Id": f"{ws}:owner"}, {"X-User-Id": f"{ws}:clerk"}
    assert c.post(f"/api/workspaces/{ws}/pack", headers=clerk, json={"pack_id": "freight_forwarder"}).status_code == 403
    r = c.post(f"/api/workspaces/{ws}/pack", headers=owner, json={"pack_id": "freight_forwarder", "seed_demo": True})
    assert r.status_code == 200 and r.json()["pack_id"] == "freight_forwarder"
    names = c.get(f"/api/workspaces/{ws}/demo-inbox").json()
    assert len(names) == 36 and names[0].startswith("01_BKG_")
    assert c.post(f"/api/workspaces/{ws}/demo-inbox/load", headers=clerk).json()["uploaded"] == 36
    c.post(f"/api/workspaces/{ws}/process", headers=clerk)
    props = c.get(f"/api/workspaces/{ws}/approvals", headers=clerk).json()
    first = [p for p in props if p.get("order_number") and p["order_number"].endswith("00950X")]
    assert first and first[0]["action_id"] == "dispute_charge" and Decimal(first[0]["amount"]) > 0
    assert "credit AED" in first[0]["reason_en"] and "not agreed" in first[0]["reason_en"]
    custs = c.get(f"/api/workspaces/{ws}/customers", headers=clerk)
    if custs.status_code == 200:
        assert any(x.get("type") == "carrier" for x in custs.json())
