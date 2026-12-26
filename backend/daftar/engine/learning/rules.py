"""Learning from corrections: turn people's decisions on proposed fixes into suggested rule changes.

Pure functions, no database. A suggestion only ever *proposes* a change to a check's tolerance or a pack setting;
it goes live only after a person approves it (services_learning.decide_rule), and before that it is tested on the
dev set and on the workspace's own past decisions.

Three kinds, all chosen by check type, never by business:
  tolerance  within_tolerance checks that have a percentage tolerance: people keep rejecting fixes for small
             differences, so suggest a tolerance that covers every rejected difference and no approved one
  rounding   sum_matches checks: people keep rejecting "totals do not add up" for differences of a few fils,
             so suggest an amount tolerance that covers them and no approved one
  months     date_after checks whose months come from an onboarding answer: people keep rejecting flags with
             more months left than the setting, so suggest a lower setting that keeps every approved flag

A suggestion needs at least MIN_EVIDENCE rejections where that check was the only reason the set failed, and it
is never looser than the caps below.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from daftar.packs.schema import Check, Pack

MIN_EVIDENCE = 2
MAX_TOL_PCT = 10.0
MAX_ROUNDING_AED = 1.00
MIN_MONTHS = 1


@dataclass
class Decision:
    proposal_id: str
    set_id: str | None
    status: str  # rejected, approved, written
    action_id: str
    failures: list[dict] = field(default_factory=list)  # the set's failed check results when the fix was proposed
    note: str | None = None
    amount: str | None = None
    proposed_amount: str | None = None

    @property
    def said_no(self) -> bool:
        return self.status == "rejected"

    @property
    def said_yes(self) -> bool:
        return self.status in ("approved", "written")


def _d(v) -> Decimal | None:
    try:
        return Decimal(str(v))
    except Exception:
        return None


def _sole(d: Decision, check_id: str) -> list[dict]:
    """The failed results of `check_id` when it was the only check that failed (unknown results aside)."""
    real = [r for r in d.failures if not r.get("unknown")]
    if real and all(r["check_id"] == check_id for r in real):
        return real
    return []


def _setting_name(c: Check) -> str | None:
    if isinstance(c.min_months, str):
        m = re.fullmatch(r"\{([a-z0-9_]+)\}", c.min_months)
        return m.group(1) if m else None
    return None


def _pct_over(r: dict) -> float | None:
    L, R = _d(r.get("left")), _d(r.get("right"))
    if L is None or R is None or R == 0:
        return None
    return float((L - R) / abs(R) * 100)


def _months_left(r: dict, months_setting: int) -> float | None:
    """How many months were left before the date when it was flagged: setting less the gap to the limit."""
    try:
        exp, limit = date.fromisoformat(r["left"]), date.fromisoformat(r["right"])
    except Exception:
        return None
    return months_setting - (limit - exp).days / 30.44


def _label(c: Check, lang: str) -> str:
    return c.label.get(lang) or c.label.get("en") or c.id


def suggest(pack: Pack, settings: dict, decisions: list[Decision]) -> list[dict]:
    """Rule changes the decisions support. Each item says what changes, from what to what, and why."""
    out: list[dict] = []
    overrides = (settings or {}).get("check_overrides", {})
    for c in pack.matching.checks:
        no = [(d, _sole(d, c.id)) for d in decisions if d.said_no]
        no = [(d, rs) for d, rs in no if rs]
        yes = [(d, [r for r in d.failures if r["check_id"] == c.id and not r.get("unknown")]) for d in decisions if d.said_yes]
        yes = [(d, rs) for d, rs in yes if rs]
        if len(no) < MIN_EVIDENCE:
            continue
        if c.type == "within_tolerance" and c.tol_pct is not None:
            cur = float(overrides.get(c.id, {}).get("tol_pct", c.tol_pct))
            rej = [p for _, rs in no for p in (_pct_over(r) for r in rs) if p is not None]
            app = [p for _, rs in yes for p in (_pct_over(r) for r in rs) if p is not None]
            if len(rej) < MIN_EVIDENCE:
                continue
            new = math.ceil(max(rej) * 2) / 2  # next half percent
            if new <= cur or new > MAX_TOL_PCT or (app and new >= min(app)):
                continue
            out.append({"kind": "tolerance", "check_id": c.id, "field": "tol_pct", "from": cur, "to": new,
                        "evidence": {"rejected": len(no), "rejected_range_pct": [round(min(rej), 2), round(max(rej), 2)],
                                     "approved": len(yes), "smallest_approved_pct": round(min(app), 2) if app else None,
                                     "proposals": [d.proposal_id for d, _ in no],
                                     "reasons": [d.note for d, _ in no if d.note][:5]},
                        "why_en": f"{_label(c, 'en')}: you rejected {len(no)} fixes for differences of {min(rej):.1f}% to {max(rej):.1f}%"
                                  + (f" and approved fixes from {min(app):.1f}%" if app else "")
                                  + f". Accept differences up to {new:.1f}% (now {cur:.1f}%).",
                        "why_ar": f"{_label(c, 'ar')}: رفضتم {len(no)} اقتراحات لفروق بين {min(rej):.1f}% و{max(rej):.1f}%"
                                  + (f" ووافقتم على فروق من {min(app):.1f}%" if app else "")
                                  + f". قبول الفروق حتى {new:.1f}% (حاليًا {cur:.1f}%)."})
        elif c.type == "sum_matches":
            cur = float(overrides.get(c.id, {}).get("tol", c.tol or 0))
            def gap(r):
                L, R = _d(r.get("left")), _d(r.get("right"))
                return float(abs(L - R)) if L is not None and R is not None else None
            rej = [g for _, rs in no for g in (gap(r) for r in rs) if g is not None]
            app = [g for _, rs in yes for g in (gap(r) for r in rs) if g is not None]
            if len(rej) < MIN_EVIDENCE:
                continue
            new = round(math.ceil(max(rej) * 100) / 100, 2)
            if new <= cur or new > MAX_ROUNDING_AED or (app and new >= min(app)):
                continue
            out.append({"kind": "rounding", "check_id": c.id, "field": "tol", "from": cur, "to": new,
                        "evidence": {"rejected": len(no), "rejected_range_aed": [min(rej), max(rej)], "approved": len(yes),
                                     "smallest_approved_aed": min(app) if app else None,
                                     "proposals": [d.proposal_id for d, _ in no], "reasons": [d.note for d, _ in no if d.note][:5]},
                        "why_en": f"{_label(c, 'en')}: you rejected {len(no)} fixes for gaps of AED {min(rej):.2f} to {max(rej):.2f}. "
                                  f"Accept rounding gaps up to AED {new:.2f} (now {cur:.2f}).",
                        "why_ar": f"{_label(c, 'ar')}: رفضتم {len(no)} اقتراحات لفروق بين {min(rej):.2f} و{max(rej):.2f} درهم. "
                                  f"قبول فروق التقريب حتى {new:.2f} درهم (حاليًا {cur:.2f})."})
        elif c.type == "date_after" and _setting_name(c):
            name = _setting_name(c)
            try:
                cur = int(settings.get(name))
            except (TypeError, ValueError):
                continue
            rej = [m for _, rs in no for m in (_months_left(r, cur) for r in rs) if m is not None]
            app = [m for _, rs in yes for m in (_months_left(r, cur) for r in rs) if m is not None]
            if len(rej) < MIN_EVIDENCE:
                continue
            new = int(math.floor(min(rej)))
            if new >= cur or new < MIN_MONTHS or (app and max(app) >= new):
                continue
            out.append({"kind": "months", "check_id": c.id, "setting": name, "from": cur, "to": new,
                        "evidence": {"rejected": len(no), "rejected_months_left": [round(min(rej), 1), round(max(rej), 1)],
                                     "approved": len(yes), "most_months_left_approved": round(max(app), 1) if app else None,
                                     "proposals": [d.proposal_id for d, _ in no], "reasons": [d.note for d, _ in no if d.note][:5]},
                        "why_en": f"{_label(c, 'en')}: you rejected {len(no)} flags with {min(rej):.1f} to {max(rej):.1f} months left"
                                  + (f" and approved ones with up to {max(app):.1f} months" if app else "")
                                  + f". Flag only within {new} months (now {cur}).",
                        "why_ar": f"{_label(c, 'ar')}: رفضتم {len(no)} تنبيهات مع بقاء {min(rej):.1f} إلى {max(rej):.1f} شهر"
                                  + (f" ووافقتم على تنبيهات حتى {max(app):.1f} شهر" if app else "")
                                  + f". التنبيه فقط خلال {new} أشهر (حاليًا {cur})."})
    return out


def apply_overrides(pack: Pack, settings: dict | None) -> Pack:
    """The pack with this workspace's approved check changes applied. The cached pack is never changed."""
    ov: dict[str, dict[str, Any]] = (settings or {}).get("check_overrides") or {}
    if not ov:
        return pack
    allowed = {"tol_pct", "tol"}
    checks = [c.model_copy(update={k: v for k, v in ov.get(c.id, {}).items() if k in allowed}) if c.id in ov else c
              for c in pack.matching.checks]
    return pack.model_copy(update={"matching": pack.matching.model_copy(update={"checks": checks})})


def settings_with(rule: dict, settings: dict) -> dict:
    """The workspace settings once `rule` is live (or, with to/from swapped, once it is taken back)."""
    s = {**(settings or {})}
    if rule["kind"] in ("tolerance", "rounding"):
        ov = {k: dict(v) for k, v in (s.get("check_overrides") or {}).items()}
        ov.setdefault(rule["check_id"], {})[rule["field"]] = rule["to"]
        s["check_overrides"] = ov
    elif rule["kind"] == "months":
        s[rule["setting"]] = rule["to"]
    return s
