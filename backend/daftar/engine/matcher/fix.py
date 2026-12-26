"""Propose fixes for a failed set: code computes the facts and amounts, the agent picks and explains.

Flow
  1. facts_for(...)      code: what differs, by how much, which lines, the money involved
  2. model task          "propose_fix": choose actions from the pack's allowed fixes and explain them
  3. guard(...)          code: every action must be allowed for a failed check; every amount is
                         recomputed here and the model's number never wins (INVARIANTS rule 2)
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field

from daftar.common import money, vat_of
from daftar.models.gateway import mock_task
from daftar.packs.schema import Pack


class ProposedFix(BaseModel):
    action_id: str
    reason_en: str = Field(max_length=600)
    reason_ar: str = Field(max_length=600)
    amount: str | None = None
    lines: list[dict] = []


class ProposeOut(BaseModel):
    proposals: list[ProposedFix]


def _d(v) -> Decimal:
    try:
        return Decimal(str(v)) if v is not None else Decimal("0")
    except Exception:  # a value that is not a number (e.g. a pack whose quantity column holds text) counts as 0
        return Decimal("0")


def _i(v) -> int:
    return int(_d(v))


QTY_LIMIT_TYPES = ("lines_vs_field", "period_days")
MONEY_TYPES = ("within_tolerance", "line_present", *QTY_LIMIT_TYPES)
DETAIL_TYPES = ("equals", "trn_format", "in_master_data", "gs1_checksum", "not_duplicate")


def facts_for(pack: Pack, ev: dict) -> dict:
    """Money facts per line, computed in code from the documents (never by a model).

    The pack's matching.roles say which document is billed, which holds the agreed price and which proves what
    was received; the engine knows nothing else about the business.
    """
    roles = pack.matching.roles
    b, ag, rc = roles.billed, roles.agreed, roles.received
    key_f = pack.matching.line_key
    failed = [r for r in ev["results"] if not r["passed"] and not r.get("unknown")]
    failed_ids = {r["check_id"] for r in failed}
    caps: dict[str, int] = {}  # line key -> most that may be billed, from failed quantity-limit checks
    qty_ref = f"{b.alias}.{b.qty}"
    qty_checks = {c.id for c in pack.matching.checks if c.type == "within_tolerance" and c.op == "le"
                  and (c.left or "").replace(".lines.", ".") == qty_ref}
    for r in failed:
        if (r["type"] in QTY_LIMIT_TYPES or r["check_id"] in qty_checks) and r.get("line_key") and r.get("right") is not None:
            lim = int(_d(r["right"]))
            caps[r["line_key"]] = min(caps.get(r["line_key"], lim), lim)
    lines_out = []
    for g in ev["groups"]:
        inv = g["lines"].get(b.alias, [])
        if not inv:
            continue
        agreed = g["lines"].get(ag.alias, []) if ag else []
        recv = g["lines"].get(rc.alias, []) if rc else []
        billed_qty = sum(_i(l.get(b.qty)) for l in inv)
        inv_price = _d(inv[0].get(b.price))
        rate = (inv[0].get(b.vat_rate) or 0) if b.vat_rate else 0
        received = sum(_i(l.get(rc.qty)) for l in recv) if rc else None
        agreed_price = _d(agreed[0].get(ag.price)) if agreed else None
        ordered = bool(agreed) if ag else True
        if not ordered:
            fair_qty = 0
        elif received is not None:
            fair_qty = min(billed_qty, received)
        else:
            fair_qty = billed_qty
        if g["key"] in caps:
            fair_qty = min(fair_qty, caps[g["key"]])
        fair_price = min(inv_price, agreed_price) if agreed_price is not None else inv_price
        qty_part = money((billed_qty - fair_qty) * inv_price) if billed_qty > fair_qty else Decimal("0.00")
        price_part = money(fair_qty * (inv_price - fair_price)) if inv_price > fair_price else Decimal("0.00")
        # same money, different unit (e.g. packs billed as single units): a corrected document, not a credit
        uom = bool(received and ordered and billed_qty > received and billed_qty % received == 0 and agreed_price is not None
                   and abs(billed_qty * inv_price - received * agreed_price) <= max(Decimal("1.00"), received * agreed_price * Decimal("0.01")))
        credit = Decimal("0.00") if uom else money(qty_part + vat_of(qty_part, rate) + price_part + vat_of(price_part, rate))
        lots = []
        if rc and rc.lot:
            lots = [{"lot": l.get(rc.lot), "expiry": l.get(rc.expiry) if rc.expiry else None, "qty": l.get(rc.qty)} for l in recv]
        lines_out.append({
            "key": g["key"], "name": g["name"], "billed_qty": billed_qty, "received_qty": received, "ordered": ordered,
            "billed_price": str(inv_price), "agreed_price": str(agreed_price) if agreed_price is not None else None, "vat_rate": rate,
            "capped_qty": caps.get(g["key"]), "unit_mixup": uom, "credit_aed": str(credit),
            "lots": sorted({x["lot"] for x in lots if x["lot"]}), "lot_expiry": lots,
        })
    vat_over = Decimal("0.00")
    for r in failed:
        if r["type"] == "sum_matches" and r.get("left") is not None and r.get("right") is not None:
            diff = money(_d(r["left"]) - _d(r["right"]))
            if diff > 0:
                vat_over = diff
    expiring = []
    for r in failed:
        if r["type"] == "date_after":
            for l in lines_out:
                if l["key"] == r["line_key"]:
                    for e in l["lot_expiry"]:
                        if e["expiry"] == r["left"] and not any(x["lot"] == e["lot"] for x in expiring):
                            expiring.append({"key": l["key"], "name": l["name"], **e})
    return {"failed_checks": sorted(failed_ids), "failures": failed, "lines": lines_out, "vat_overcharge_aed": str(vat_over),
            "expiring": expiring, "line_key": key_f, "lot_field": rc.lot if rc else None}


def allowed_actions(pack: Pack, failed_ids: set[str]) -> set[str]:
    out = set()
    for cid in failed_ids:
        out.update(pack.check(cid).fixes)
    return out


def model_inputs(pack: Pack, facts: dict) -> dict:
    """What the fix agent sees: the facts, the allowed actions with their kinds, and each check's fixes."""
    allowed = sorted(allowed_actions(pack, set(facts["failed_checks"])))
    return {"facts": facts, "allowed_actions": allowed,
            "action_kinds": {a.id: a.kind for a in pack.actions if a.id in allowed},
            "action_leads": {a.id: a.lead for a in pack.actions if a.id in allowed and a.lead},
            "check_fixes": {c.id: list(c.fixes) for c in pack.matching.checks if c.id in facts["failed_checks"]}}


@mock_task("propose_fix", ProposeOut)
def _mock_propose(inputs: dict, tier: str) -> dict:
    """Free stand-in for the agent: a fixed policy over the code-computed facts, driven by action kinds."""
    f = inputs["facts"]
    failed = set(f["failed_checks"])
    allowed = set(inputs["allowed_actions"])
    kinds: dict[str, str] = inputs.get("action_kinds") or {}
    check_fixes: dict[str, list[str]] = inputs.get("check_fixes") or {}
    key_f = f.get("line_key") or "key"
    lot_f = f.get("lot_field") or "lot"
    props: dict[str, dict] = {}

    def of_kind(kind: str, among: list[str] | None = None) -> str | None:
        pool = among if among is not None else sorted(allowed)
        return next((a for a in pool if a in allowed and kinds.get(a) == kind), None)

    def add(action, en, ar, amount=None, lines=None):
        if action is None or action not in allowed:
            return
        p = props.setdefault(action, {"action_id": action, "reason_en": [], "reason_ar": [], "amount": Decimal("0.00"), "lines": []})
        p["reason_en"].append(en)
        p["reason_ar"].append(ar)
        if amount is not None:
            p["amount"] += Decimal(amount)
        p["lines"] += lines or []

    money_failures = [r for r in f["failures"] if r["type"] in MONEY_TYPES]
    money_fixes = sorted({a for r in money_failures for a in check_fixes.get(r["check_id"], [])})
    credit = of_kind("credit", money_fixes)
    correct = of_kind("correct", money_fixes) or of_kind("correct")
    for l in f["lines"]:
        if l["unit_mixup"] and money_failures:
            add(correct, f"{l['name']}: billed {l['billed_qty']} against {l['received_qty']} received at the same value; looks like a unit mix-up.",
                f"{l['name']}: المفوتر {l['billed_qty']} والمستلَم {l['received_qty']} بالقيمة نفسها؛ يبدو أنه خلط في وحدة القياس.")
        elif Decimal(l["credit_aed"]) > 0 and money_failures:
            why, why_ar = [], []
            if not l["ordered"]:
                why.append(f"billed {l['billed_qty']} but not agreed")
                why_ar.append(f"المفوتر {l['billed_qty']} وغير متفق عليه")
            elif l["received_qty"] is not None and l["billed_qty"] > l["received_qty"]:
                why.append(f"billed {l['billed_qty']}, received {l['received_qty']}")
                why_ar.append(f"المفوتر {l['billed_qty']} والمستلَم {l['received_qty']}")
            if l["ordered"] and l.get("capped_qty") is not None and l["billed_qty"] > l["capped_qty"]:
                why.append(f"billed {l['billed_qty']}, allowed {l['capped_qty']}")
                why_ar.append(f"المفوتر {l['billed_qty']} والمسموح {l['capped_qty']}")
            if l["agreed_price"] and Decimal(l["billed_price"]) > Decimal(l["agreed_price"]):
                why.append(f"price {l['billed_price']} vs agreed {l['agreed_price']}")
                why_ar.append(f"السعر المفوتر {l['billed_price']} والمتفق عليه {l['agreed_price']}")
            add(credit, f"{l['name']}: {', '.join(why)}.", f"{l['name']}: {'، '.join(why_ar)}؛ الفرق {l['credit_aed']} درهم.", l["credit_aed"],
                [{key_f: l["key"], "credit_aed": l["credit_aed"]}])
    for r in f["failures"]:
        if r["type"] == "sum_matches":
            fx = check_fixes.get(r["check_id"], [])
            if Decimal(f["vat_overcharge_aed"]) > 0 and of_kind("credit", fx):
                add(of_kind("credit", fx), f"VAT overcharged by AED {f['vat_overcharge_aed']}.", f"ضريبة زائدة بمبلغ {f['vat_overcharge_aed']} درهم.",
                    f["vat_overcharge_aed"], [{"vat": f["vat_overcharge_aed"]}])
            else:
                add(of_kind("correct", fx), "Invoice totals do not add up; ask for a corrected invoice.", "مجاميع الفاتورة غير صحيحة؛ يلزم إصدار فاتورة مصححة.")
    done = set()
    for r in f["failures"]:
        if r["type"] in DETAIL_TYPES and r["check_id"] not in done:
            done.add(r["check_id"])
            fx = [a for a in check_fixes.get(r["check_id"], []) if a in allowed]
            if fx:
                add(fx[0], r["detail_en"] or r["check_id"], r["detail_ar"] or r["check_id"])
    if f["expiring"]:
        ret = of_kind("return")
        add(ret, "Return expiring goods: " + "; ".join(f"{e['name']} {e['lot']} expires {e['expiry']}" for e in f["expiring"]),
            "إرجاع بضاعة بسبب تاريخ الصلاحية: " + "؛ ".join(f"{e['lot']} ({e['expiry']})" for e in f["expiring"]),
            None, [{key_f: e["key"], lot_f: e["lot"], "qty": e["qty"]} for e in f["expiring"]])
    leads = inputs.get("action_leads") or {}
    out = []
    for p in props.values():
        # the reason opens with what the fix does, then why; a card that only repeats the problem says nothing about the decision
        amt = money(p["amount"])
        ld = leads.get(p["action_id"], {})
        lead_en, lead_ar = (ld.get("en", "").replace("{amount}", str(amt)), ld.get("ar", "").replace("{amount}", str(amt)))
        en, ar = " ".join(p["reason_en"]), " ".join(p["reason_ar"])
        if lead_en and lead_en.rstrip(".").lower() not in en.lower():
            en = f"{lead_en} {en}"
        if lead_ar and lead_ar.rstrip(".") not in ar:
            ar = f"{lead_ar} {ar}"
        is_credit = kinds.get(p["action_id"]) == "credit"
        out.append({"action_id": p["action_id"], "reason_en": en[:600], "reason_ar": ar[:600],
                    "amount": str(amt) if is_credit else None, "lines": p["lines"]})
    return {"proposals": out}


class GuardResult(BaseModel):
    accepted: list[dict]
    blocked: list[dict]


def credit_action(pack: Pack) -> str | None:
    return next((a.id for a in pack.actions if a.kind == "credit"), None)


def guard(pack: Pack, facts: dict, proposals: list[dict]) -> GuardResult:
    """Code has the last word on which actions are allowed and on every amount."""
    allowed = allowed_actions(pack, set(facts["failed_checks"]))
    code_credit = money(sum((Decimal(l["credit_aed"]) for l in facts["lines"] if not l["unit_mixup"]), Decimal("0"))
                        + Decimal(facts["vat_overcharge_aed"]))
    accepted, blocked = [], []
    seen = set()
    for p in proposals:
        a = p["action_id"]
        if a not in allowed:
            blocked.append({**p, "blocked_reason": f"{a} is not an allowed fix for the failed checks"})
            continue
        if a in seen:
            blocked.append({**p, "blocked_reason": "duplicate action"})
            continue
        seen.add(a)
        if a == credit_action(pack):
            proposed = money(p.get("amount") or "0")
            if proposed <= 0 or code_credit <= 0:
                blocked.append({**p, "blocked_reason": "no positive disputed amount computed by code"})
                continue
            note = None
            if proposed != code_credit:
                note = f"model proposed {proposed}; code computed {code_credit}; code amount used"
            p = {**p, "amount": str(min(proposed, code_credit) if proposed < code_credit else code_credit), "guard_note": note}
            if money(p["amount"]) > code_credit:  # unreachable by construction; kept as the explicit contract
                raise AssertionError("credit note exceeds disputed amount")
        accepted.append(p)
    return GuardResult(accepted=accepted, blocked=blocked)
