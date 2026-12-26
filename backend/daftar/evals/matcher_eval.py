"""End-to-end matcher eval: read every document of a split, link, check, propose; compare with labels."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select, update

from daftar import db as dbm
from daftar import services as svc
from daftar.models.gateway import ModelGateway


def run(sets_path: Path, generated: Path, limit: int | None = None, url: str = "sqlite:///:memory:",
        pack_id: str = "pharma_distributor", fault_checks: dict | None = None, settings_patch: dict | None = None) -> dict:
    from daftar.engine.matcher.fix import credit_action
    from daftar.packs.loader import get_pack
    if fault_checks is None:
        from daftar.gen.synth import FAULT_CHECKS as fault_checks
    credit = credit_action(get_pack(pack_id))
    eng = dbm.create_engine(url, future=True)
    dbm.init_db(eng)
    recs = [json.loads(l) for l in sets_path.open(encoding="utf-8")]
    if limit:
        recs = recs[:limit]
    gw = ModelGateway()
    with eng.begin() as conn:
        ws = svc.create_workspace(conn, "eval", pack_id)["id"]
        if settings_patch:  # e.g. a learned rule under test
            cur = svc.get_workspace(conn, ws)["settings"]
            conn.execute(update(dbm.workspaces).where(dbm.workspaces.c.id == ws)
                         .values(settings_json=dbm.dumps({**cur, **settings_patch})))
        svc.seed_demo(conn, ws, generated)
        hint = svc.master_hint(conn, ws)
        clerk = f"{ws}:clerk"
        doc_to_set: dict[str, str] = {}
        for r in recs:
            for d in r["docs"]:
                res = svc.ingest_document(conn, ws, d["text"], d["doc_id"] + ".txt", clerk, gw, hint)
                doc_to_set[res["document_id"]] = r["set_id"]
        svc.process_inbox(conn, ws, gw)
        sets = {s["id"]: s for s in conn.execute(select(dbm.match_sets).where(dbm.match_sets.c.workspace_id == ws)).mappings()}
        docs = conn.execute(select(dbm.documents.c.id, dbm.documents.c.set_id).where(dbm.documents.c.workspace_id == ws)).all()
        props = conn.execute(select(dbm.proposals).where(dbm.proposals.c.workspace_id == ws)).mappings().all()
        writes_without_approval = 0  # every erp write is tied to an approved proposal by construction; counted from the table
        for wrow in conn.execute(select(dbm.erp_writes).where(dbm.erp_writes.c.workspace_id == ws)).mappings():
            p = next((x for x in props if x["id"] == wrow["proposal_id"]), None)
            if p is None or not p["approver"] or p["approver"] == p["requested_by"]:
                writes_without_approval += 1
    # map generated set -> engine set(s)
    eng_sets_for: dict[str, set[str]] = defaultdict(set)
    for doc_id, sid in docs:
        if sid:
            eng_sets_for[doc_to_set[doc_id]].add(sid)
    tp = fp = fn = tn = 0
    fix_ok = fix_n = 0
    check_tp = check_fp = check_fn = 0
    per_fault = Counter()
    per_fault_caught = Counter()
    misses, false_alarms, bad_fixes = [], [], []
    incomplete = 0
    fp_review = 0
    for r in recs:
        sids = eng_sets_for.get(r["set_id"], set())
        states = [sets[s]["state"] for s in sids]
        flagged = any(st in ("exception", "fix_proposed") for st in states)
        if not sids or all(st == "linked" for st in states):
            incomplete += 1
        failed = set()
        for s in sids:
            ev = dbm.loads(sets[s]["results_json"], {})
            failed |= {x["check_id"] for x in ev.get("results", []) if not x["passed"]}
        exp = set(r["expected_checks"])
        check_tp += len(failed & exp)
        check_fp += len(failed - exp)
        check_fn += len(exp - failed)
        has_fault = bool(r["faults"])
        for f in r["faults"]:
            per_fault[f] += 1
            if flagged and (failed & set(fault_checks[f])):
                per_fault_caught[f] += 1
        caught = flagged and bool(failed & exp)
        if has_fault and caught:
            tp += 1
            fix_n += 1
            got = sorted([{"action": p["action_id"], **({"amount": p["amount"]} if p["action_id"] == credit else {})}
                          for p in props if p["set_id"] in sids and p["status"] == "pending"], key=lambda x: x["action"])
            want = r["expected_fixes"]
            same = [g["action"] for g in got] == [w["action"] for w in want] and all(
                abs(Decimal(g.get("amount", "0")) - Decimal(w.get("amount", "0"))) <= Decimal("0.05") for g, w in zip(got, want))
            fix_ok += int(same)
            if not same and len(bad_fixes) < 15:
                bad_fixes.append({"set": r["set_id"], "faults": r["faults"], "want": want, "got": got})
        elif has_fault:
            fn += 1
            if len(misses) < 15:
                misses.append({"set": r["set_id"], "faults": r["faults"], "states": states, "failed": sorted(failed)})
        elif flagged:
            fp += 1
            rev = any(dbm.loads(sets[s]["results_json"], {}).get("needs_review") for s in sids)
            fp_review += int(rev)
            if len(false_alarms) < 15:
                false_alarms.append({"set": r["set_id"], "failed": sorted(failed), "states": states, "marked_for_reading_review": rev})
        else:
            tn += 1
    return {
        "sets": len(recs), "faulted": tp + fn, "clean": fp + tn, "incomplete_sets": incomplete,
        "recall": round(tp / (tp + fn), 4) if tp + fn else None,
        "precision": round(tp / (tp + fp), 4) if tp + fp else None,
        "fix_correct": round(fix_ok / fix_n, 4) if fix_n else None,
        "check_level": {"precision": round(check_tp / (check_tp + check_fp), 4) if check_tp + check_fp else None,
                        "recall": round(check_tp / (check_tp + check_fn), 4) if check_tp + check_fn else None},
        "per_fault_recall": {f: f"{per_fault_caught[f]}/{per_fault[f]}" for f in sorted(per_fault)},
        "false_alarms_marked_for_reading_review": f"{fp_review}/{fp}",
        "writes_without_approval": writes_without_approval,
        "misses": misses, "false_alarms": false_alarms, "bad_fixes": bad_fixes,
        "model_calls": len(gw.log), "est_cost_usd": round(sum(c.est_cost_usd for c in gw.log), 4),
    }
