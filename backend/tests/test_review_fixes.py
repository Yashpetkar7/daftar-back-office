"""Fixes for what the four independent screen reviewers found on Dec 26 (behaviour, Arabic, look, accessibility).

Each test states a promise the screens make, and fails on the Dec 25 code. One block per fix, in the order of the work order.
"""
import pytest
from sqlalchemy import select

from daftar import db as dbm
from daftar import services as svc
from daftar.engine.analyst.agent import ask
from daftar.models.gateway import ModelGateway
from daftar.packs.loader import get_pack


# ---------------- 1. Ask Daftar: a question mark never changes who is asked about ----------------
def _ask(ws, q):
    eng, w = ws
    with eng.begin() as conn:
        custs = [dict(r) for r in conn.execute(select(dbm.customers).where(dbm.customers.c.workspace_id == w["id"])).mappings()]
        return ask(conn, svc.get_workspace(conn, w["id"]), get_pack(w["pack_id"]), q, ModelGateway(), custs)


@pytest.mark.parametrize("end", ["", "؟", " ؟", "?", ".", "؟!", "،"])
@pytest.mark.parametrize("en_name,ar_name", [("Al Noor", "النور"), ("Al Fajr", "الفجر"), ("Al Jazeera", "الجزيرة")])
def test_a_question_mark_never_changes_who_is_asked_about(ws, en_name, ar_name, end):
    en = _ask(ws, f"How much does {en_name} owe{end}")
    ar = _ask(ws, f"كم المبلغ المستحق على {ar_name}{end}")
    everybody = _ask(ws, "How much is overdue in total?")
    assert not en["refused"] and not ar["refused"], (en.get("answer"), ar.get("answer"))
    assert ar["rows"] == en["rows"] and ar["rows"] != everybody["rows"]


@pytest.mark.parametrize("q", ["How much does Sunshine Pharmacy owe?", "كم المبلغ المستحق على صيدلية الشمس؟",
                               "كم المبلغ المستحق على صيدلية الشمس", "كم رصيد عيادة القمر؟", "كم حساب مستشفى الربيع؟"])
def test_an_unknown_customer_is_said_to_be_unknown(ws, q):
    r = _ask(ws, q)
    assert r["refused"] and r.get("reason") == "customer_not_found", (q, r.get("answer"))


@pytest.mark.parametrize("q", ["كم المبلغ المستحق على كل صيدلية؟", "من هي الصيدليات المتأخرة أكثر من 60 يومًا؟",
                               "كم المبلغ المتأخر على الصيدليات؟", "كم المبلغ المتنازع عليه؟"])
def test_a_question_about_all_customers_is_not_mistaken_for_one(ws, q):
    assert _ask(ws, q).get("reason") != "customer_not_found"
