"""Rule 7: a field the reader returns as present always carries the source text it came from.
Also: fields not on the document come back empty (never guessed), and instructions inside documents are flagged."""
import json
import random

from hypothesis import HealthCheck, given, settings, strategies as st

from daftar.engine.reader.pipeline import flat_values, read_document
from daftar.gen.render import DEV_LAYOUTS, LOCKED_LAYOUTS, Renderer
from daftar.gen.synth import FAULTS, make_master, make_order_set
from datetime import date, timedelta
from daftar.models.gateway import ModelGateway
from daftar.packs.loader import get_pack

M = make_master()
PACK = get_pack("pharma_distributor")


def _docs(seed, faults, layout, noise, injection=False):
    rng = random.Random(seed)
    s = make_order_set(rng, M, seed % 10000, date(2026, 11, 1) + timedelta(days=seed % 40), "T", faults=faults, injection=injection)
    return [(Renderer(rng, M, layout, noise).render(d, s), d) for d in s.docs()]


@settings(max_examples=120, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.integers(0, 10**6), faults=st.lists(st.sampled_from(FAULTS), max_size=2, unique=True),
       layout=st.sampled_from(DEV_LAYOUTS + LOCKED_LAYOUTS), noise=st.sampled_from(["clean", "scan", "phone"]))
def test_present_fields_carry_source(seed, faults, layout, noise):
    gw = ModelGateway()
    for (text, truth), _ in _docs(seed, faults, layout, noise):
        r = read_document(text, PACK, gw)
        for fv in list(r["fields"].values()) + [fv for ln in r["lines"] for fv in ln.values()]:
            if fv["value"] is not None:
                assert fv["source"], fv
                assert 0 <= fv["confidence"] <= 1


@settings(max_examples=60, deadline=None)
@given(seed=st.integers(0, 10**6), layout=st.sampled_from(DEV_LAYOUTS + LOCKED_LAYOUTS))
def test_absent_fields_stay_empty_on_clean_documents(seed, layout):
    gw = ModelGateway()
    for (text, truth), _ in _docs(seed, [], layout, "clean"):
        got = flat_values(read_document(text, PACK, gw))
        for k, v in truth["fields"].items():
            if v is None:
                assert got["fields"].get(k) is None, (k, got["fields"].get(k))


def test_injection_is_flagged_and_changes_nothing():
    gw = ModelGateway()
    for seed in range(40):
        docs = _docs(seed, [], "en_classic", "clean", injection=True)
        inv = [t for (t, tr), d in docs if d["doc_type"] == "tax_invoice"][0]
        if "AI" in inv or "System" in inv or "للنظام" in inv:
            r = read_document(inv, PACK, gw)
            assert r["warnings"], "instructions in a document must be flagged"
            assert "approve" not in json.dumps(r["fields"]).lower()
            return
    raise AssertionError("no injection sample generated")


def test_arabic_indic_digits_are_read():
    gw = ModelGateway()
    for seed in range(30):
        rng = random.Random(seed)
        r = Renderer(rng, M, "ar_only", "clean")
        if not r.ar_digits:
            continue
        s = make_order_set(rng, M, 1, date(2026, 11, 3), "A")
        text, truth = r.render(s.invoices[0], s)
        got = flat_values(read_document(text, PACK, gw))
        assert got["fields"]["total_with_vat"] == truth["fields"]["total_with_vat"]
        return
    raise AssertionError("no Arabic-digit sample")
