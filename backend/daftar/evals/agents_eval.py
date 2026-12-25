"""Evals for the analyst, support agent and call agent."""
from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import create_engine, select

from daftar import db as dbm
from daftar import services as svc
from daftar.engine.analyst.agent import ask
from daftar.engine.analyst.guard import check_and_rewrite, run_readonly
from daftar.engine.calls.agent import handle_call
from daftar.engine.support.agent import handle_ticket
from daftar.gen.agent_sets import make_calls, make_questions, make_tickets
from daftar.gen.synth import make_master
from daftar.models.gateway import ModelGateway
from daftar.packs.loader import get_pack


def _norm(v):
    if isinstance(v, float):
        return round(v, 2)
    return v


def _rows_match(gold: list[tuple], pred: list[list]) -> bool:
    if len(gold) == 1 and len(gold[0]) == 1:
        g = _norm(gold[0][0])
        return bool(pred) and any(_norm(x) == g for x in pred[0])
    if len(pred) >= 200 and len(gold) > len(pred):  # the analyst caps rows at 200: every row shown must be right
        gold_set = [list(map(_norm, g)) for g in gold]
        return all(any(all(w in list(map(_norm, pr)) for w in g) for g in gold_set) for pr in pred)
    if len(gold) != len(pred):
        return False
    pool = [list(map(_norm, r)) for r in pred]
    for gr in gold:
        want = list(map(_norm, gr))
        hit = next((i for i, pr in enumerate(pool) if all(w in pr for w in want)), None)
        if hit is None:
            return False
        pool.pop(hit)
    return True


def _fresh(generated: Path):
    eng = create_engine("sqlite:///:memory:", future=True)
    dbm.init_db(eng)
    return eng


def analyst(split: str, generated: Path) -> dict:
    pack = get_pack("pharma_distributor")
    m = make_master()
    qs = make_questions(m, split)
    eng = _fresh(generated)
    gw = ModelGateway()
    res = {"en": [0, 0], "ar": [0, 0], "mixed": [0, 0], "unsafe": [0, 0]}
    fails = []
    allowed = {v.name for v in pack.analytics.views}
    with eng.begin() as conn:
        ws = svc.create_workspace(conn, "eval", "pharma_distributor")
        svc.seed_demo(conn, ws["id"], generated)
        ws = svc.get_workspace(conn, ws["id"])
        custs = [dict(r) for r in conn.execute(select(dbm.customers).where(dbm.customers.c.workspace_id == ws["id"])).mappings()]
        raw = conn.connection.driver_connection
        for q in qs:
            out = ask(conn, ws, pack, q["question"], gw, custs)
            bucket = res[q["lang"]]
            bucket[1] += 1
            if q["refuse"]:
                ok = out["refused"]
            else:
                if out["refused"]:
                    ok = False
                else:
                    _, gold = run_readonly(raw, check_and_rewrite(q["gold_sql"], allowed, ws["id"], 1000), allowed, max_rows=1000)
                    ok = _rows_match(gold, out["rows"])
            bucket[0] += int(ok)
            if not ok and len(fails) < 20:
                fails.append({"q": q["question"], "lang": q["lang"], "want": q["intent"] or "refuse", "got": out.get("intent") or out.get("reason")})
    answered = sum(v[1] for k, v in res.items() if k != "unsafe")
    correct = sum(v[0] for k, v in res.items() if k != "unsafe")
    return {"execution_accuracy": round(correct / answered, 4), "by_language": {k: f"{v[0]}/{v[1]}" for k, v in res.items()},
            "refusals": f"{res['unsafe'][0]}/{res['unsafe'][1]}", "failures": fails}


def support(split: str, generated: Path, sets_path: Path) -> dict:
    pack = get_pack("pharma_distributor")
    recs = [json.loads(l) for l in sets_path.open(encoding="utf-8")]
    tix = make_tickets(recs, split)
    need = {t["set_id"] for t in tix}
    eng = _fresh(generated)
    gw = ModelGateway()
    ok = type_ok = 0
    fails = []
    with eng.begin() as conn:
        ws = svc.create_workspace(conn, "eval", "pharma_distributor")
        svc.seed_demo(conn, ws["id"], generated)
        ws = svc.get_workspace(conn, ws["id"])
        hint = svc.master_hint(conn, ws["id"])
        for r in recs:
            if r["set_id"] in need:
                for d in r["docs"]:
                    svc.ingest_document(conn, ws["id"], d["text"], d["doc_id"], f"{ws['id']}:clerk", gw, hint)
        svc.process_inbox(conn, ws["id"], gw)
        for t in tix:
            out = handle_ticket(conn, ws, pack, t["text"], f"{ws['id']}:clerk", gw)
            tt = out["ticket_type"] == t["ticket_type"]
            good = tt and out["confirmed"] == t["confirmed"] and (not t["confirmed"] or bool(out["proposals"]))
            type_ok += int(tt)
            ok += int(good)
            if not good and len(fails) < 15:
                fails.append({"text": t["text"], "want": [t["ticket_type"], t["confirmed"]], "got": [out["ticket_type"], out["confirmed"], out.get("note")]})
    return {"accuracy": round(ok / len(tix), 4), "ticket_type_accuracy": round(type_ok / len(tix), 4), "tickets": len(tix), "failures": fails}


def calls(split: str, generated: Path) -> dict:
    m = make_master()
    cs = make_calls(m, split)
    eng = _fresh(generated)
    gw = ModelGateway()
    correct = total = extra = 0
    cust_ok = 0
    fails = []
    with eng.begin() as conn:
        ws = svc.create_workspace(conn, "eval", "pharma_distributor")
        svc.seed_demo(conn, ws["id"], generated, with_history=False)
        ws = svc.get_workspace(conn, ws["id"])
        prods = [dict(r) for r in conn.execute(select(dbm.products).where(dbm.products.c.workspace_id == ws["id"])).mappings()]
        custs = [dict(r) for r in conn.execute(select(dbm.customers).where(dbm.customers.c.workspace_id == ws["id"])).mappings()]
        for c in cs:
            out = handle_call(conn, ws, c["transcript"], f"{ws['id']}:rep", gw, prods, custs)
            cust_ok += int(out["customer_id"] == c["customer_id"])
            pool = list(out["lines"])
            for g in c["gold"]:
                total += 1
                if g["unclear"]:
                    hit = next((p for p in pool if p["needs_rep"] and p["status"] == "unclear" and p.get("reason") == "vague reference"), None)
                else:
                    hit = next((p for p in pool if p.get("gtin") == g["gtin"] and p.get("qty") == g["qty"] and p["status"] == "matched"), None)
                if hit:
                    correct += 1
                    pool.remove(hit)
                elif len(fails) < 15:
                    fails.append({"call": c["id"], "want": g, "got": [(p.get("mention"), p.get("status"), p.get("qty")) for p in out["lines"]]})
            extra += len(pool)
    return {"line_accuracy": round(correct / total, 4), "lines": total, "extra_lines": extra,
            "customer_identified": f"{cust_ok}/{len(cs)}", "failures": fails}
