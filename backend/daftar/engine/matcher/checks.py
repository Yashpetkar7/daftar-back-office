"""Run a pack's declared checks on one document set. Pure functions: no database, no model.

The LLM never decides whether a number matches; this code does. That is what makes results testable.
Check types are engine code (written once, reused by every pack); which checks run, on which
fields, with what tolerance, comes from the pack.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from rapidfuzz import fuzz

from daftar.common import add_months, gtin_valid, line_total, money, parse_iso, trn_valid_format, vat_of
from daftar.packs.loader import resolve_setting
from daftar.packs.schema import Check, Pack


@dataclass
class Doc:
    id: str
    doc_type: str
    fields: dict[str, Any]
    lines: list[dict[str, Any]]
    order: int = 0  # upload order


@dataclass
class Group:
    """All lines across the set's documents for one product (line key)."""
    key: str
    lines: dict[str, list[tuple[Doc, dict]]] = field(default_factory=dict)  # alias -> [(doc, line)]
    aligned_by: str = "key"

    def get(self, alias: str) -> list[tuple[Doc, dict]]:
        return self.lines.get(alias, [])

    def name(self, name_field: str) -> str:
        for alias in self.lines:
            for _, ln in self.lines[alias]:
                if ln.get(name_field):
                    return str(ln[name_field])
        return self.key


@dataclass
class CheckResult:
    check_id: str
    type: str
    severity: str
    passed: bool
    line_key: str | None = None
    doc_id: str | None = None
    left: Any = None
    right: Any = None
    detail_en: str = ""
    detail_ar: str = ""
    unknown: bool = False  # the check could not run because a value was not read: never counts as passed

    def to_dict(self) -> dict:
        return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in self.__dict__.items()}


@dataclass
class SetContext:
    master: dict[str, set[str]] = field(default_factory=dict)  # "customers.trn" -> {values}
    registered_invoice_keys: dict[tuple, str] = field(default_factory=dict)  # key tuple -> document id that registered it


def _ref(pack: Pack, ref: str) -> tuple[str, str, bool]:
    alias, _, fname = ref.partition(".")
    fname = fname.removeprefix("lines.")
    dt = pack.doc_for_alias(alias)
    is_line = any(f.name == fname for f in dt.line_fields)
    return alias, fname, is_line


def split_docs(pack: Pack, docs: list[Doc]) -> tuple[dict[str, list[Doc]], list[Doc]]:
    """Group docs by alias; return (by_alias, duplicate_invoices). Later copies with the same keys are duplicates."""
    by_alias: dict[str, list[Doc]] = {}
    for d in sorted(docs, key=lambda x: x.order):
        a = pack.alias_for_doc(d.doc_type)
        if a:
            by_alias.setdefault(a, []).append(d)
    dups: list[Doc] = []
    dup_check = next((c for c in pack.matching.checks if c.type == "not_duplicate"), None)
    if dup_check:
        seen = set()
        keep = []
        for d in by_alias.get(dup_check.doc, []):
            k = tuple(d.fields.get(x) for x in dup_check.keys or [])
            if k in seen:
                dups.append(d)
            else:
                seen.add(k)
                keep.append(d)
        if dup_check.doc in by_alias:
            by_alias[dup_check.doc] = keep
    return by_alias, dups


def align(pack: Pack, by_alias: dict[str, list[Doc]]) -> list[Group]:
    key, name_f = pack.matching.line_key, pack.matching.line_name
    anchor_type = pack.doc_for_alias(pack.matching.anchor).field(key)
    check_digit = anchor_type is not None and anchor_type.type == "gtin"
    groups: dict[str, Group] = {}
    pending: list[tuple[str, Doc, dict]] = []
    for alias in pack.matching.set:
        for d in by_alias.get(alias, []):
            for ln in d.lines:
                k = ln.get(key)
                if k and (not check_digit or gtin_valid(k)):
                    groups.setdefault(k, Group(k)).lines.setdefault(alias, []).append((d, ln))
                else:
                    pending.append((alias, d, ln))
    for alias, d, ln in pending:
        # fall back to the product name, then give the line its own group
        best, score = None, 0.0
        nm = str(ln.get(name_f) or "")
        for g in groups.values():
            s = fuzz.token_sort_ratio(nm.lower(), g.name(name_f).lower()) if nm else 0
            if s > score:
                best, score = g, s
        if best is not None and score >= 85:
            best.lines.setdefault(alias, []).append((d, ln))
            best.aligned_by = "name"
        else:
            k = f"?{ln.get(key) or nm or id(ln)}"
            groups.setdefault(k, Group(k, aligned_by="none")).lines.setdefault(alias, []).append((d, ln))
    return list(groups.values())


def _num(v) -> Decimal | None:
    if v is None:
        return None
    try:
        return Decimal(str(v))
    except Exception:
        return None


def _agg(pack: Pack, g: Group, alias: str, fname: str):
    vals = [ln.get(fname) for _, ln in g.get(alias)]
    vals = [v for v in vals if v is not None]
    ftype = pack.doc_for_alias(alias).field(fname).type
    if ftype in ("int", "number"):
        return sum((_num(v) or Decimal(0)) for v in vals) if g.get(alias) else None
    if ftype in ("money", "percent"):
        return _num(vals[0]) if vals else None
    return set(map(str, vals)) if vals else None


def evaluate(pack: Pack, settings: dict, docs: list[Doc], ctx: SetContext) -> dict:
    by_alias, dups = split_docs(pack, docs)
    missing = [a for a in pack.matching.set if not by_alias.get(a)]
    if missing:
        return {"complete": False, "missing": missing, "results": [], "groups": []}
    groups = align(pack, by_alias)
    results: list[CheckResult] = []
    for c in pack.matching.checks:
        results += _run_check(pack, settings, c, by_alias, dups, groups, ctx)
    return {"complete": True, "missing": [], "results": [r.to_dict() for r in results],
            "groups": [{"key": g.key, "aligned_by": g.aligned_by, "name": g.name(pack.matching.line_name),
                        "lines": {a: [ln for _, ln in g.get(a)] for a in g.lines}} for g in groups],
            "duplicates": [d.id for d in dups]}


def _run_check(pack, settings, c: Check, by_alias, dups, groups, ctx) -> list[CheckResult]:
    t = c.type
    lab_en = c.label.get("en", c.id)
    lab_ar = c.label.get("ar", lab_en)
    out: list[CheckResult] = []
    name_f = pack.matching.line_name
    if t in ("within_tolerance", "equals", "line_present"):
        la, lf, _ = _ref(pack, c.left)
        ra, rf, _ = _ref(pack, c.right)
        ftype = pack.doc_for_alias(ra).field(rf).type
        for g in groups:
            if not g.get(la):
                continue
            L, R = _agg(pack, g, la, lf), _agg(pack, g, ra, rf)
            nm = g.name(name_f)
            if t == "line_present":
                ok = bool(g.get(ra))
                out.append(CheckResult(c.id, t, c.severity, ok, g.key, None, nm, None,
                                       "" if ok else f"{nm}: billed but not on the {_doc(pack, ra).lower()}",
                                       "" if ok else f"{nm}: مفوتر وغير موجود في {_doc(pack, ra, 'ar')}"))
                continue
            if t == "equals":
                if R is None:
                    continue
                ok = L is not None and L <= R
                out.append(CheckResult(c.id, t, c.severity, ok, g.key, None, sorted(L or []), sorted(R),
                                       "" if ok else f"{nm}: the {_doc(pack, la).lower()} says {', '.join(sorted(L or []))}, "
                                                     f"the {_doc(pack, ra).lower()} says {', '.join(sorted(R))}",
                                       "" if ok else f"{nm}: {_doc(pack, la, 'ar')} {', '.join(sorted(L or []))} و{_doc(pack, ra, 'ar')} {', '.join(sorted(R))}"))
                continue
            if R is None:
                if ftype in ("int", "number"):
                    R = Decimal(0)
                else:
                    continue
            if L is None:
                out.append(CheckResult(c.id, t, c.severity, False, g.key, None, None, R,
                                       f"{nm}: {_lab(pack, la, lf).lower()} on the {_doc(pack, la).lower()} could not be read; please check",
                                       f"{nm}: لم تتم قراءة {_lab(pack, la, lf, 'ar')}", unknown=True))
                continue
            tol = Decimal(str(c.tol or 0))
            if c.tol_pct is not None:
                tol += abs(R) * Decimal(str(c.tol_pct)) / 100
            ok = (L <= R + tol) if c.op == "le" else (L >= R - tol) if c.op == "ge" else abs(L - R) <= tol
            out.append(CheckResult(c.id, t, c.severity, ok, g.key, None, L, R,
                                   "" if ok else f"{nm}: {_lab(pack, la, lf).lower()} {L} on the {_doc(pack, la).lower()}, "
                                                 f"{_lab(pack, ra, rf).lower()} {R} on the {_doc(pack, ra).lower()}",
                                   "" if ok else f"{nm}: {_lab(pack, la, lf, 'ar')} {L} في {_doc(pack, la, 'ar')} مقابل {R} في {_doc(pack, ra, 'ar')}"))
    elif t in ("lines_vs_field", "period_days"):
        out += _line_qty_check(pack, settings, c, by_alias, groups)
    elif t == "date_after":
        lot_f = pack.matching.roles.received.lot if pack.matching.roles.received else None
        fa, ff, _ = _ref(pack, c.field)
        ra, rf, _ = _ref(pack, c.ref) if c.ref else (None, None, None)
        months = int(resolve_setting(c.min_months, settings) or 0)
        for g in groups:
            for d, ln in g.get(fa):
                exp = parse_iso(ln.get(ff))
                refd = parse_iso(d.fields.get(rf)) if rf else None
                if exp is None or refd is None:
                    out.append(CheckResult(c.id, t, c.severity, False, g.key, d.id, ln.get(ff), d.fields.get(rf) if rf else None,
                                           f"{g.name(name_f)}: {_lab(pack, fa, ff).lower() if exp is None else _lab(pack, ra, rf).lower()} could not be read; please check",
                                           f"تعذرت قراءة {_lab(pack, fa, ff, 'ar') if exp is None else _lab(pack, ra, rf, 'ar')}", unknown=True))
                    continue
                limit = add_months(refd, months)
                ok = exp > limit
                nm = g.name(name_f)
                out.append(CheckResult(c.id, t, c.severity, ok, g.key, d.id, exp.isoformat(), limit.isoformat(),
                                       "" if ok else f"{nm}{(' ' + _lab(pack, fa, lot_f).lower() + ' ' + str(ln.get(lot_f))) if lot_f else ''}: "
                                                     f"{_lab(pack, fa, ff).lower()} {exp.isoformat()}, "
                                                     + (f"before the {_lab(pack, ra, rf).lower()}" if months == 0 else f"within {months} months of the {_lab(pack, ra, rf).lower()}"),
                                       "" if ok else f"{nm}{(' ' + _lab(pack, fa, lot_f, 'ar') + ' ' + str(ln.get(lot_f))) if lot_f else ''}: "
                                                     f"{_lab(pack, fa, ff, 'ar')} {exp.isoformat()}"))
    elif t == "gs1_checksum":
        fa, ff, _ = _ref(pack, c.field)
        for d in by_alias.get(fa, []):
            for ln in d.lines:
                v = ln.get(ff)
                if v is None:
                    continue
                ok = gtin_valid(str(v))
                out.append(CheckResult(c.id, t, c.severity, ok, str(v), d.id, v, None,
                                       "" if ok else f"GTIN {v} fails its check digit", "" if ok else f"الرقم {v} غير صحيح"))
    elif t in ("trn_format", "in_master_data"):
        fa, ff, _ = _ref(pack, c.field)
        for d in by_alias.get(fa, []):
            v = d.fields.get(ff)
            if t == "trn_format":
                ok = trn_valid_format(v)
            else:
                ok = v is not None and str(v) in ctx.master.get(f"{c.table}.{c.column}", set())
            out.append(CheckResult(c.id, t, c.severity, ok, None, d.id, v, None,
                                   "" if ok else f"{ff} {v or '(missing)'} {'is not 15 digits' if t == 'trn_format' else _not_known(pack, c)}",
                                   "" if ok else f"{ff} {v or '(مفقود)'} غير صحيح"))
    elif t == "sum_matches":
        for d in by_alias.get(c.doc, []):
            out += _sum_check(pack, c, d)
    elif t == "not_duplicate":
        for d in by_alias.get(c.doc, []) + dups:
            k = tuple(d.fields.get(x) for x in c.keys or [])
            reg = ctx.registered_invoice_keys.get(k)
            is_dup = d in dups or (reg is not None and reg != d.id)
            out.append(CheckResult(c.id, t, c.severity, not is_dup, None, d.id, list(k), None,
                                   "" if not is_dup else f"invoice {k[0]} was already received",
                                   "" if not is_dup else f"سبق استلام الفاتورة {k[0]}"))
    return out


def _doc(pack: Pack, alias: str, lang: str = "en") -> str:
    """A document type's name from the pack, for messages people read."""
    n = pack.doc_for_alias(alias).name
    return n.get(lang) or n.get("en") or alias


def _lab(pack: Pack, alias: str | None, fname: str | None, lang: str = "en") -> str:
    """A field's label from the pack, for messages people read."""
    if not alias or not fname:
        return fname or ""
    f = pack.doc_for_alias(alias).field(fname)
    return (f.label.get(lang) or f.label.get("en") or fname) if f else fname


def _not_known(pack: Pack, c: Check) -> str:
    ent = pack.entities.get(c.table or "")
    return f"is not in {(ent.label.get('en') if ent else c.table) or c.table} (master data)".replace("  ", " ")


def _resolve_free(c: Check, settings: dict, docs: dict[str, list[Doc]]) -> int | None:
    """Days that are not charged: a number, an onboarding answer, or a header field on one of the set's documents."""
    f = c.free
    if isinstance(f, int):
        return f
    if isinstance(f, str) and f.startswith("{"):
        v = resolve_setting(f, settings)
        return int(v) if v is not None else None
    if isinstance(f, str):
        a, _, fname = f.partition(".")
        for d in docs.get(a, []):
            v = d.fields.get(fname)
            if v is not None:
                try:
                    return int(Decimal(str(v)))
                except Exception:
                    return None
    return None


def _line_qty_check(pack: Pack, settings: dict, c: Check, by_alias, groups: list[Group]) -> list[CheckResult]:
    """Quantities on selected lines must not exceed a limit taken from the set.

    lines_vs_field  the summed quantity of the selected lines of each group is compared with a header number on
                    another document (op le: not more than; ge: not less than; abs: equal).
    period_days     the summed quantity is a count of days, and must not exceed the days from `start` to `end`
                    (both counted) less the `free` days.
    """
    la, lf, _ = _ref(pack, c.left)
    name_f = pack.matching.line_name
    out: list[CheckResult] = []
    where = {k: {str(x).upper() for x in v} for k, v in (c.where or {}).items()}
    if c.type == "lines_vs_field":
        ra, rf, _ = _ref(pack, c.right)
        rdocs = by_alias.get(ra, [])
        limit = next((_num(d.fields.get(rf)) for d in rdocs if d.fields.get(rf) is not None), None)
        how_en = f"{_lab(pack, ra, rf).lower()} on the {pack.doc_for_alias(ra).name.get('en', ra).lower()}"
    else:
        sa, sf, _ = _ref(pack, c.start)
        ea, ef, _ = _ref(pack, c.end)
        st = next((parse_iso(d.fields.get(sf)) for d in by_alias.get(sa, []) if d.fields.get(sf)), None)
        en = next((parse_iso(d.fields.get(ef)) for d in by_alias.get(ea, []) if d.fields.get(ef)), None)
        free = _resolve_free(c, settings, by_alias)
        mult: Decimal | None = Decimal(1)
        if c.per:
            pa, pf, _ = _ref(pack, c.per)
            mult = next((_num(d.fields.get(pf)) for d in by_alias.get(pa, []) if d.fields.get(pf) is not None), None)
        limit = None
        if st is not None and en is not None and free is not None and mult is not None and en >= st:
            limit = Decimal(max(0, (en - st).days + 1 - free)) * mult
        how_en = (f"{(en - st).days + 1 if st and en and en >= st else '?'} days from {_lab(pack, sa, sf).lower()} to {_lab(pack, ea, ef).lower()}, "
                  f"less {free if free is not None else '?'} free" + (f", times {mult} {_lab(pack, pa, pf).lower()}" if c.per else ""))
    for g in groups:
        sel = [ln for _, ln in g.get(la) if all(str(ln.get(k) or "").upper() in vals for k, vals in where.items())]
        if not sel:
            continue
        nm = g.name(name_f)
        qtys = [_num(ln.get(lf)) for ln in sel]
        if limit is None or any(q is None for q in qtys):
            out.append(CheckResult(c.id, c.type, c.severity, False, g.key, None, None, None,
                                   f"{nm}: {'the limit' if limit is None else lf} could not be read; please check",
                                   f"{nm}: تعذرت قراءة القيمة؛ يرجى المراجعة", unknown=True))
            continue
        L = sum(qtys, Decimal(0))
        ok = (L <= limit) if c.op == "le" else (L >= limit) if c.op == "ge" else L == limit
        out.append(CheckResult(c.id, c.type, c.severity, ok, g.key, None, L, limit,
                               "" if ok else f"{nm}: {la} bills {L}, the limit is {limit} ({how_en})",
                               "" if ok else f"{nm}: المفوتر {L} والحد المسموح {limit}"))
    return out


def _sum_check(pack: Pack, c: Check, d: Doc) -> list[CheckResult]:
    probs, probs_ar = [], []
    tol = Decimal(str(c.tol or 0))  # rounding a person accepted (0 unless a learned rule says otherwise)

    def off(a, b) -> bool:
        return abs(money(a) - money(b)) > tol
    sub = Decimal("0.00")
    vat = Decimal("0.00")
    for ln in d.lines:
        b = pack.matching.roles.billed
        q, p, lt, r = ln.get(b.qty), ln.get(b.price), ln.get("line_total"), ln.get(b.vat_rate) if b.vat_rate else None
        if q is None or p is None:
            continue
        try:
            calc = line_total(int(q), p)
        except (ValueError, TypeError):
            continue
        if lt is not None and off(lt, calc):
            k = ln.get(pack.matching.line_key)
            probs.append(f"line {ln.get(pack.matching.line_name) or k}: {q} x {p} = {calc}, invoice says {lt}")
            probs_ar.append(f"السطر {k}: المبلغ الصحيح {calc}، والمذكور في الفاتورة {lt}")
        base = money(lt) if lt is not None else calc
        sub += base
        vat += vat_of(base, r or 0)
    f = d.fields
    stated_sub, stated_vat, stated_tot = _num(f.get("subtotal")), _num(f.get("vat_total")), _num(f.get("total_with_vat"))
    if stated_sub is not None and off(stated_sub, sub):
        probs.append(f"subtotal should be {money(sub)}, invoice says {stated_sub}")
        probs_ar.append(f"المجموع الصحيح {money(sub)}، والمذكور في الفاتورة {stated_sub}")
    if stated_vat is not None and off(stated_vat, vat):
        probs.append(f"VAT should be {money(vat)}, invoice says {stated_vat}")
        probs_ar.append(f"الضريبة الصحيحة {money(vat)}، والمذكورة في الفاتورة {stated_vat}")
    if stated_tot is not None and stated_sub is not None and stated_vat is not None and off(stated_tot, stated_sub + stated_vat):
        probs.append(f"total should be {money(stated_sub + stated_vat)}, invoice says {stated_tot}")
        probs_ar.append(f"الإجمالي الصحيح {money(stated_sub + stated_vat)}، والمذكور في الفاتورة {stated_tot}")
    ok = not probs
    return [CheckResult(c.id, c.type, c.severity, ok, None, d.id, str(stated_vat) if stated_vat is not None else None, str(money(vat)),
                        "; ".join(probs), "؛ ".join(probs_ar))]
