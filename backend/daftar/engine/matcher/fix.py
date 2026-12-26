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
    return Decimal(str(v)) if v is not None else Decimal("0")


def facts_for(pack: Pack, ev: dict) -> dict:
    """Money facts per product line, computed in code from the documents (never by a model)."""
    failed = [r for r in ev["results"] if not r["passed"] and not r.get("unknown")]
    failed_ids = {r["check_id"] for r in failed}
    lines_out = []
    for g in ev["groups"]:
        inv = g["lines"].get("invoice", [])
        if not inv:
            continue
        po = g["lines"].get("po", [])
        dn = g["lines"].get("dn", [])
        billed_qty = sum(int(l.get("qty") or 0) for l in inv)
        inv_price = _d(inv[0].get("unit_price"))
        rate = inv[0].get("vat_rate") or 0
        delivered = sum(int(l.get("qty_delivered") or 0) for l in dn)
        po_price = _d(po[0].get("unit_price")) if po else None
        fair_qty = min(billed_qty, delivered) if po else 0
        fair_price = min(inv_price, po_price) if po_price is not None else inv_price
        qty_part = money((billed_qty - fair_qty) * inv_price) if billed_qty > fair_qty else Decimal("0.00")
        price_part = money(fair_qty * (inv_price - fair_price)) if inv_price > fair_price else Decimal("0.00")
        uom = (po and delivered > 0 and billed_qty > delivered and billed_qty % delivered == 0 and po_price is not None
               and abs(billed_qty * inv_price - delivered * po_price) <= max(Decimal("1.00"), delivered * po_price * Decimal("0.01")))
        credit = Decimal("0.00") if uom else money(qty_part + vat_of(qty_part, rate) + price_part + vat_of(price_part, rate))
        lines_out.append({
            "key": g["key"], "name": g["name"], "billed_qty": billed_qty, "delivered_qty": delivered, "ordered": bool(po),
            "invoice_price": str(inv_price), "po_price": str(po_price) if po_price is not None else None, "vat_rate": rate,
            "unit_mixup": bool(uom), "credit_aed": str(credit),
            "batches": sorted({l.get("batch") for l in dn if l.get("batch")}),
            "expiry": [{"batch": l.get("batch"), "expiry": l.get("expiry"), "qty": l.get("qty_delivered")} for l in dn],
        })
    vat_over = Decimal("0.00")
    for r in failed:
        if r["check_id"] and r["type"] == "sum_matches" and r.get("left") is not None and r.get("right") is not None:
            diff = money(_d(r["left"]) - _d(r["right"]))
            if diff > 0:
                vat_over = diff
    expiring = []
    for r in failed:
        if r["type"] == "date_after":
            for l in lines_out:
                if l["key"] == r["line_key"]:
                    for e in l["expiry"]:
                        if e["expiry"] == r["left"] and not any(x["batch"] == e["batch"] for x in expiring):
                            expiring.append({"gtin": l["key"], "name": l["name"], **e})
    return {"failed_checks": sorted(failed_ids), "failures": failed, "lines": lines_out, "vat_overcharge_aed": str(vat_over),
            "expiring": expiring}


def allowed_actions(pack: Pack, failed_ids: set[str]) -> set[str]:
    out = set()
    for cid in failed_ids:
        out.update(pack.check(cid).fixes)
    return out


@mock_task("propose_fix", ProposeOut)
def _mock_propose(inputs: dict, tier: str) -> dict:
    """Free stand-in for the agent: a fixed policy over the code-computed facts."""
    f = inputs["facts"]
    failed = set(f["failed_checks"])
    allowed = set(inputs["allowed_actions"])
    props: dict[str, dict] = {}

    def add(action, en, ar, amount=None, lines=None):
        if action not in allowed:
            return
        p = props.setdefault(action, {"action_id": action, "reason_en": [], "reason_ar": [], "amount": Decimal("0.00"), "lines": []})
        p["reason_en"].append(en)
        p["reason_ar"].append(ar)
        if amount is not None:
            p["amount"] += Decimal(amount)
        p["lines"] += lines or []

    money_checks = {r["check_id"] for r in f["failures"] if r["type"] in ("within_tolerance", "line_present")}
    for l in f["lines"]:
        if l["unit_mixup"] and money_checks:
            add("reinvoice", f"{l['name']}: billed {l['billed_qty']} units against {l['delivered_qty']} boxes at the same value; looks like boxes vs strips.",
                f"{l['name']}: المفوتر {l['billed_qty']} والمسلَّم {l['delivered_qty']} بالقيمة نفسها؛ يبدو أنه خلط بين العلب والشرائط.")
        elif Decimal(l["credit_aed"]) > 0 and money_checks:
            why, why_ar = [], []
            if l["billed_qty"] > l["delivered_qty"]:
                why.append(f"billed {l['billed_qty']}, delivered {l['delivered_qty']}" if l["ordered"] else f"billed {l['billed_qty']} but never ordered")
                why_ar.append(f"المفوتر {l['billed_qty']} والمسلَّم {l['delivered_qty']}" if l["ordered"]
                              else f"المفوتر {l['billed_qty']} والصنف لم يُطلب")
            if l["po_price"] and Decimal(l["invoice_price"]) > Decimal(l["po_price"]):
                why.append(f"price {l['invoice_price']} vs PO {l['po_price']}")
                why_ar.append(f"السعر في الفاتورة {l['invoice_price']} وفي أمر الشراء {l['po_price']}")
            add("credit_note", f"{l['name']}: {', '.join(why)}.", f"{l['name']}: {'، '.join(why_ar)}؛ الفرق {l['credit_aed']} درهم.", l["credit_aed"],
                [{"gtin": l["key"], "credit_aed": l["credit_aed"]}])
    if "vat_math" in failed:
        if Decimal(f["vat_overcharge_aed"]) > 0:
            add("credit_note", f"VAT overcharged by AED {f['vat_overcharge_aed']}.", f"ضريبة زائدة بمبلغ {f['vat_overcharge_aed']} درهم.",
                f["vat_overcharge_aed"], [{"vat": f["vat_overcharge_aed"]}])
        else:
            add("reinvoice", "Invoice totals do not add up; issue a corrected invoice.", "مجاميع الفاتورة غير صحيحة؛ يلزم إصدار فاتورة مصححة.")
    for cid, act in (("batch_matches_dn", "reinvoice"), ("buyer_trn_known", "reinvoice"), ("buyer_trn_format", "reinvoice"),
                     ("gtin_valid", "reinvoice"), ("not_duplicate", "void_duplicate")):
        if cid in failed:
            r = next(x for x in f["failures"] if x["check_id"] == cid)
            add(act, r["detail_en"] or cid, r["detail_ar"] or cid)
    if f["expiring"]:
        add("expiry_return", "Return expiring stock: " + "; ".join(f"{e['name']} batch {e['batch']} expires {e['expiry']}" for e in f["expiring"]),
            "إرجاع بضاعة بسبب تاريخ الصلاحية: " + "؛ ".join(f"{e['batch']} ({e['expiry']})" for e in f["expiring"]),
            None, [{"gtin": e["gtin"], "batch": e["batch"], "qty": e["qty"]} for e in f["expiring"]])
    out = []
    for p in props.values():
        # the reason opens with what the fix does, then why; a card that only repeats the problem says nothing about the decision
        amt = money(p["amount"])
        lead_en, lead_ar = {
            "credit_note": (f"Credit AED {amt} to the customer.", f"إشعار دائن للعميل بمبلغ {amt} درهم."),
            "reinvoice": ("Issue a corrected invoice.", "إصدار فاتورة مصححة."),
            "void_duplicate": ("Void the second copy of the invoice; the first one stays.", "إلغاء النسخة المكررة من الفاتورة، وتبقى الأولى."),
        }.get(p["action_id"], ("", ""))
        en, ar = " ".join(p["reason_en"]), " ".join(p["reason_ar"])
        if lead_en and lead_en.rstrip(".").lower() not in en.lower():
            en = f"{lead_en} {en}"
        if lead_ar and lead_ar.rstrip(".") not in ar:
            ar = f"{lead_ar} {ar}"
        out.append({"action_id": p["action_id"], "reason_en": en[:600], "reason_ar": ar[:600],
                    "amount": str(money(p["amount"])) if p["action_id"] == "credit_note" else None, "lines": p["lines"]})
    return {"proposals": out}


class GuardResult(BaseModel):
    accepted: list[dict]
    blocked: list[dict]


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
        if a == "credit_note":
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
