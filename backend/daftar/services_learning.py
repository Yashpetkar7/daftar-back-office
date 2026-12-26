"""Learning from corrections, with the database: collect decisions, suggest rules, test them, put them live on approval.

Nothing here changes how a set is checked until a person approves a rule. Every rule is tested twice before anyone
is asked: on the dev test set (scores before and after) and on this workspace's own decided proposals (how many past
rejections would no longer be flagged, and how many approved fixes would be missed).
"""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import and_, desc, select, update
from sqlalchemy.engine import Connection

from daftar.common import now_iso
from daftar.db import documents, dumps, learned_rules, loads, match_sets, proposals, workspaces
from daftar.engine.audit import create_with_state, log, transition
from daftar.engine.learning.rules import Decision, apply_overrides, settings_with, suggest
from daftar.engine.matcher.checks import evaluate
from daftar.services import ServiceError, _doc_obj, _docs_of, generated_dir, get_workspace, set_context, user_role, ws_pack

DECIDERS = ("owner", "approver")  # who may put a learned rule live or take it back
_BASELINE: dict[tuple[str, str], dict] = {}  # (pack id, test set path) -> scores without any rule, computed once


def decisions(conn: Connection, ws_id: str) -> list[Decision]:
    out = []
    for p in conn.execute(select(proposals).where(and_(proposals.c.workspace_id == ws_id,
                                                       proposals.c.status.in_(["rejected", "approved", "written"])))
                          .order_by(proposals.c.created_at)).mappings():
        ev = loads(p["evidence_json"], {}) or {}
        out.append(Decision(p["id"], p["set_id"], p["status"], p["action_id"], ev.get("failed") or [], p["decision_note"],
                            p["amount"], ev.get("proposed_amount")))
    return out


def _fault_checks(pack_id: str) -> dict | None:
    from daftar.gen import fault_checks
    return fault_checks(pack_id)


def _scores(m: dict) -> dict:
    return {k: m.get(k) for k in ("sets", "faulted", "recall", "precision", "fix_correct")} | {
        "missed": (m.get("faulted") or 0) - round((m.get("recall") or 0) * (m.get("faulted") or 0)),
        "per_fault_recall": m.get("per_fault_recall")}


def test_on_dev_set(pack_id: str, settings_patch: dict, limit: int | None = 120) -> dict:
    """The matcher eval on the dev test set, without and with the rule. Same documents, same reader."""
    from daftar.evals import matcher_eval
    g = generated_dir(pack_id)
    sets = g / "dev" / "sets.jsonl" if g else None
    if sets is None or not sets.exists():
        return {"available": False}
    key = (pack_id, str(sets), limit)
    if key not in _BASELINE:
        _BASELINE[key] = _scores(matcher_eval.run(sets, g, limit=limit, pack_id=pack_id, fault_checks=_fault_checks(pack_id)))
    after = _scores(matcher_eval.run(sets, g, limit=limit, pack_id=pack_id, fault_checks=_fault_checks(pack_id),
                                     settings_patch=settings_patch))
    return {"available": True, "sets": _BASELINE[key]["sets"], "before": _BASELINE[key], "after": after}


def replay_history(conn: Connection, ws_id: str, rule: dict) -> dict:
    """Run the rule over this workspace's own decided sets: what it would have changed."""
    w, pack = ws_pack(conn, ws_id)
    new_settings = settings_with(rule, w["settings"])
    before_pack, after_pack = apply_overrides(pack, w["settings"]), apply_overrides(pack, new_settings)
    ctx = set_context(conn, ws_id, pack)
    cleared, missed, unchanged = [], [], 0
    for d in decisions(conn, ws_id):
        if not d.set_id or not any(r["check_id"] == rule["check_id"] for r in d.failures):
            continue
        docs = [_doc_obj(r) for r in _docs_of(conn, ws_id, documents.c.set_id == d.set_id)]
        if not docs:
            continue
        ctx.registered_invoice_keys = {}  # replaying a set is not receiving its invoice again
        b = evaluate(before_pack, w["settings"], docs, ctx)
        a = evaluate(after_pack, new_settings, docs, ctx)
        fails = lambda ev: any(not r["passed"] and r["check_id"] == rule["check_id"] for r in ev.get("results", []))
        if fails(b) and not fails(a):
            (cleared if d.said_no else missed).append(d.proposal_id)
        else:
            unchanged += 1
    return {"rejected_no_longer_flagged": len(cleared), "approved_now_missed": len(missed), "unchanged": unchanged,
            "missed_proposals": missed}


def _same(a: dict, b: dict) -> bool:
    return all(a.get(k) == b.get(k) for k in ("kind", "check_id", "field", "setting", "to"))


def suggest_rules(conn: Connection, ws_id: str, actor: str, run_dev_test: bool = True) -> list[dict]:
    """Look at the decisions so far and add any new rule they support, already tested, as a suggestion."""
    w, pack = ws_pack(conn, ws_id)
    existing = [loads(r["change_json"], {}) for r in conn.execute(select(learned_rules).where(
        and_(learned_rules.c.workspace_id == ws_id, learned_rules.c.pack_id == pack.meta.id,
             learned_rules.c.state.in_(["suggested", "live", "declined"])))).mappings()]
    created = []
    for s in suggest(pack, w["settings"], decisions(conn, ws_id)):
        change = {k: s[k] for k in ("kind", "check_id", "field", "setting", "from", "to") if k in s}
        if any(_same(change, e) for e in existing):
            continue
        patch = {k: v for k, v in settings_with(change, w["settings"]).items() if k in ("check_overrides", change.get("setting"))}
        test = {"history": replay_history(conn, ws_id, change)}
        if run_dev_test:
            test["dev"] = test_on_dev_set(pack.meta.id, patch)
        rid = "rule_" + uuid.uuid4().hex[:10]
        create_with_state(conn, ws_id, "rule", {"id": rid, "workspace_id": ws_id, "pack_id": pack.meta.id, "kind": s["kind"],
                                                "check_id": s["check_id"], "change_json": dumps(change),
                                                "evidence_json": dumps(s["evidence"]), "why_en": s["why_en"], "why_ar": s["why_ar"],
                                                "test_json": dumps(test), "created_at": now_iso()},
                          "suggested", actor, {"change": change, "evidence": s["evidence"]}, w["pack_version"])
        created.append(rid)
    log(conn, ws_id, actor, "rules_searched", "workspace", ws_id, {"new": created}, pack_version=w["pack_version"])
    return [get_rule(conn, ws_id, r) for r in created]


def _view(r) -> dict:
    return {"id": r["id"], "pack_id": r["pack_id"], "kind": r["kind"], "check_id": r["check_id"], "state": r["state"],
            "change": loads(r["change_json"], {}), "evidence": loads(r["evidence_json"], {}), "why_en": r["why_en"],
            "why_ar": r["why_ar"], "test": loads(r["test_json"], {}), "created_at": r["created_at"],
            "decided_by": r["decided_by"], "decided_at": r["decided_at"], "decision_note": r["decision_note"]}


def get_rule(conn: Connection, ws_id: str, rule_id: str) -> dict:
    r = conn.execute(select(learned_rules).where(and_(learned_rules.c.id == rule_id, learned_rules.c.workspace_id == ws_id))).mappings().first()
    if r is None:
        raise ServiceError("rule not found")
    return _view(r)


def list_rules(conn: Connection, ws_id: str) -> list[dict]:
    return [_view(r) for r in conn.execute(select(learned_rules).where(learned_rules.c.workspace_id == ws_id)
                                           .order_by(desc(learned_rules.c.created_at))).mappings()]


def _set_settings(conn: Connection, ws_id: str, settings: dict) -> None:
    conn.execute(update(workspaces).where(workspaces.c.id == ws_id).values(settings_json=dumps(settings)))


def decide_rule(conn: Connection, ws_id: str, rule_id: str, user_id: str, decision: str, note: str | None = None) -> dict:
    """approve: the rule goes live; decline: it is kept as declined and not suggested again; retire: a live rule is taken back."""
    w, pack = ws_pack(conn, ws_id)
    role = user_role(conn, ws_id, user_id)
    if role not in DECIDERS:
        raise ServiceError("only the owner or an approver can change how Daftar checks")
    r = get_rule(conn, ws_id, rule_id)
    if r["pack_id"] != pack.meta.id:
        raise ServiceError("this rule belongs to another business pack")
    ch = r["change"]
    if decision == "approve":
        if r["state"] != "suggested":
            raise ServiceError(f"rule is already {r['state']}")
        cur = ((w["settings"].get("check_overrides") or {}).get(ch["check_id"], {}).get(ch.get("field"))
               if ch["kind"] in ("tolerance", "rounding") else w["settings"].get(ch.get("setting")))
        base_from = ch["from"]
        if cur is not None and float(cur) != float(base_from):
            raise ServiceError("the setting changed since this rule was suggested; look for rules again")
        _set_settings(conn, ws_id, settings_with(ch, w["settings"]))
        transition(conn, ws_id, "rule", rule_id, "live", user_id, {"change": ch, "note": note}, w["pack_version"],
                   values={"decided_by": user_id, "decided_at": now_iso(), "decision_note": note})
    elif decision == "decline":
        if r["state"] != "suggested":
            raise ServiceError(f"rule is already {r['state']}")
        transition(conn, ws_id, "rule", rule_id, "declined", user_id, {"note": note}, w["pack_version"],
                   values={"decided_by": user_id, "decided_at": now_iso(), "decision_note": note})
    elif decision == "retire":
        if r["state"] != "live":
            raise ServiceError("only a live rule can be taken back")
        cur = ((w["settings"].get("check_overrides") or {}).get(ch["check_id"], {}).get(ch.get("field"))
               if ch["kind"] in ("tolerance", "rounding") else w["settings"].get(ch.get("setting")))
        if cur is not None and float(cur) != float(ch["to"]):
            raise ServiceError("a newer rule changed this check since; take that one back first")
        back = {**ch, "to": ch["from"]}
        _set_settings(conn, ws_id, settings_with(back, w["settings"]))
        transition(conn, ws_id, "rule", rule_id, "retired", user_id, {"restored": back, "note": note}, w["pack_version"],
                   values={"decided_by": user_id, "decided_at": now_iso(), "decision_note": note})
    else:
        raise ServiceError("decision must be approve, decline or retire")
    return get_rule(conn, ws_id, rule_id)
