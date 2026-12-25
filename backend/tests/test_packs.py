"""Rule 8: loading any pack file either passes the schema or fails loudly; no partial pack is ever active."""
import copy
from pathlib import Path

import pytest
import yaml
from hypothesis import given, settings, strategies as st

from daftar.config import PACKS_DIR
from daftar.packs.loader import PackError, available_packs, get_pack, load_pack_file, parse_pack, validate_answers
from daftar.packs.schema import Pack

FIX = Path(__file__).parent / "fixtures" / "packs"
RAW = yaml.safe_load((PACKS_DIR / "pharma_distributor.yaml").read_text(encoding="utf-8"))


def test_pharma_pack_loads():
    p = get_pack("pharma_distributor")
    assert isinstance(p, Pack) and p.meta.id == "pharma_distributor"
    assert {c.id for c in p.matching.checks} >= {"qty_billed_le_delivered", "batch_matches_dn", "not_near_expiry", "vat_math"}


def test_new_pack_needs_no_engine_code():
    packs = available_packs(FIX)
    assert "mini_wholesale" in packs


@pytest.mark.parametrize("mutation", [
    lambda r: r["matching"].update(link_by="nope"),
    lambda r: r["matching"]["checks"][0].update(type="made_up"),
    lambda r: r["matching"]["checks"][0].update(fixes=["no_such_action"]),
    lambda r: r["actions"][0].update(approval="nobody"),
    lambda r: r["actions"][0].update(max_auto_amount_aed=500),
    lambda r: r["tickets"][0].update(evidence=["ghost"]),
    lambda r: r["matching"]["checks"][5].update(min_months="{not_a_question}"),
    lambda r: r.pop("ui"),
    lambda r: r["meta"].update(version="one"),
])
def test_broken_packs_fail_loudly(mutation):
    r = copy.deepcopy(RAW)
    mutation(r)
    with pytest.raises(PackError):
        parse_pack(yaml.safe_dump(r, allow_unicode=True))


paths = st.sampled_from(["meta", "matching", "actions", "documents", "tickets", "analytics", "ui", "onboarding", "roles"])


@settings(max_examples=150, deadline=None)
@given(section=paths, junk=st.one_of(st.none(), st.integers(), st.text(max_size=8), st.lists(st.integers(), max_size=2), st.dictionaries(st.text(max_size=4), st.integers(), max_size=2)))
def test_any_mutation_is_all_or_nothing(section, junk):
    r = copy.deepcopy(RAW)
    r[section] = junk
    try:
        p = parse_pack(yaml.safe_dump(r, allow_unicode=True))
    except PackError:
        return
    assert isinstance(p, Pack)  # if it loaded at all, it is a whole, valid pack


def test_not_yaml_fails_loudly():
    with pytest.raises(PackError):
        parse_pack("meta: [unclosed")
    with pytest.raises(PackError):
        parse_pack("- a list\n- not a pack")


def test_onboarding_answers_are_typed():
    p = get_pack("pharma_distributor")
    assert validate_answers(p, {"near_expiry_months": 3})["near_expiry_months"] == 3
    for bad in ({"near_expiry_months": "six"}, {"credit_terms_days": 45}, {"repacks": "yes"}, {"unknown": 1}):
        with pytest.raises(PackError):
            validate_answers(p, bad)
