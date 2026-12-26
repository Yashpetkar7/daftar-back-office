"""Score the document reader against labelled sets (field-level precision / recall / F1)."""
from __future__ import annotations

import json
import re
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from rapidfuzz import fuzz

from daftar.engine.reader.pipeline import flat_values, read_document
from daftar.models.gateway import ModelGateway

KEY_FIELDS = {"batch", "expiry", "gtin", "qty", "qty_delivered", "unit_price", "line_total", "subtotal", "vat_total", "total_with_vat"}
FREE_TEXT = {"customer_name", "description"}
MONEY = {"unit_price", "line_total", "subtotal", "vat_total", "total_with_vat"}
NUMERIC = {"qty", "qty_delivered", "vat_rate"}


def field_kinds(pack) -> dict:
    """Which fields are key fields, free text, money and numbers, from the pack's field types (no business words)."""
    key, free, mon, num = set(), set(), set(), set()
    for dt in pack.documents.values():
        for f in dt.fields + dt.line_fields:
            if f.type == "string":
                free.add(f.name)
            if f.type == "money":
                mon.add(f.name)
            if f.type in ("int", "number", "percent"):
                num.add(f.name)
        for f in dt.line_fields:
            if f.type in ("gtin", "batch", "date", "int", "money", "code"):
                key.add(f.name)
        for f in dt.fields:
            if f.type == "money":
                key.add(f.name)
    return {"key": key, "free": free, "money": mon, "numeric": num, "line_key": pack.matching.line_key}


def _eq(field: str, a, b, kinds: dict | None = None) -> bool:
    free = kinds["free"] if kinds else FREE_TEXT
    mon = kinds["money"] if kinds else MONEY
    num = kinds["numeric"] if kinds else NUMERIC
    if a is None or b is None:
        return a is None and b is None
    if field in free:
        na, nb = re.sub(r"\s+", " ", str(a)).strip().lower(), re.sub(r"\s+", " ", str(b)).strip().lower()
        return fuzz.ratio(na, nb) >= 90
    if field in mon:
        try:
            return Decimal(str(a)) == Decimal(str(b))
        except Exception:
            return False
    if field in num:
        try:
            return float(a) == float(b)
        except Exception:
            return False
    return str(a).strip() == str(b).strip()


class Tally:
    def __init__(self, kinds: dict | None = None):
        self.kinds = kinds
        self.tp = self.fp = self.fn = 0
        self.key_ok = self.key_n = 0
        self.made_up = 0

    def add(self, field: str, pred, gold):
        if gold is None and pred is None:
            return
        if gold is None:
            self.fp += 1
            self.made_up += 1
            return
        ok = _eq(field, pred, gold, self.kinds)
        if field in (self.kinds["key"] if self.kinds else KEY_FIELDS):
            self.key_n += 1
            self.key_ok += int(ok)
        if ok:
            self.tp += 1
        else:
            self.fn += 1
            if pred is not None:
                self.fp += 1

    def merge(self, o: "Tally"):
        for k in ("tp", "fp", "fn", "key_ok", "key_n", "made_up"):
            setattr(self, k, getattr(self, k) + getattr(o, k))

    def summary(self) -> dict:
        p = self.tp / (self.tp + self.fp) if self.tp + self.fp else 0.0
        r = self.tp / (self.tp + self.fn) if self.tp + self.fn else 0.0
        f1 = 2 * p * r / (p + r) if p + r else 0.0
        return {"precision": round(p, 4), "recall": round(r, 4), "f1": round(f1, 4),
                "key_exact": round(self.key_ok / self.key_n, 4) if self.key_n else None,
                "made_up_absent": self.made_up, "fields": self.tp + self.fn}




def score_doc(pred: dict, truth: dict, kinds: dict | None = None) -> Tally:
    t = Tally(kinds)
    lk = kinds["line_key"] if kinds else "gtin"
    for k, gold in truth["fields"].items():
        t.add(k, pred["fields"].get(k), gold)
    plines, glines = pred["lines"], truth["lines"]
    by_gtin = {pl.get(lk): pl for pl in plines if pl.get(lk)}
    used = set()
    for i, gl in enumerate(glines):
        pl = by_gtin.get(gl.get(lk))
        if pl is None and i < len(plines) and i not in used:
            pl = plines[i]
        if pl is not None:
            used.add(id(pl))
        for k, gold in gl.items():
            t.add(k, (pl or {}).get(k), gold)
    for pl in plines[len(glines):]:  # extra lines the reader made up
        for k, v in pl.items():
            if v is not None:
                t.fp += 1
    return t


def run(sets_path: Path, pack, master_hint: dict | None, gateway: ModelGateway | None = None, limit: int | None = None) -> dict:
    gw = gateway or ModelGateway()
    kinds = field_kinds(pack)
    groups: dict[str, Tally] = defaultdict(lambda: Tally(kinds))
    total = Tally(kinds)
    type_ok = type_n = 0
    errors = []
    n_sets = 0
    with sets_path.open(encoding="utf-8") as fh:
        for line in fh:
            if limit and n_sets >= limit:
                break
            rec = json.loads(line)
            n_sets += 1
            for d in rec["docs"]:
                r = read_document(d["text"], pack, gw, master_hint)
                flat = flat_values(r)
                type_n += 1
                type_ok += int(flat["doc_type"] == d["doc_type"])
                if flat["doc_type"] != d["doc_type"]:
                    errors.append({"doc_id": d["doc_id"], "error": "doc_type", "got": flat["doc_type"]})
                    flat = {"fields": {}, "lines": []}
                t = score_doc(flat, d["truth"], kinds)
                total.merge(t)
                lang = "en" if d["lang"] == "en" else "ar_bilingual"
                groups[f"{lang}/{d['noise']}"].merge(t)
                groups[f"lang:{lang}"].merge(t)
                groups[f"noise:{d['noise']}"].merge(t)
                groups[f"layout:{d['layout']}"].merge(t)
                if d["lang"] == "en" and d["noise"] == "clean":
                    groups["clean_en"].merge(t)
    calls = gw.log
    by_tier = defaultdict(int)
    for c in calls:
        if c.task == "extract_document":
            by_tier[c.tier] += 1
    est = sum(c.est_cost_usd for c in calls)
    always_strong = sum((c.tokens_in / 1e6 * 2.0 + c.tokens_out / 1e6 * 10.0) for c in calls if c.task == "extract_document" and c.outcome != "failed")
    return {"sets": n_sets, "docs": type_n, "doc_type_accuracy": round(type_ok / type_n, 4) if type_n else None,
            "overall": total.summary(), "groups": {k: v.summary() for k, v in sorted(groups.items())},
            "router": {"extract_calls_by_tier": dict(by_tier), "est_cost_usd_routed": round(est, 4)},
            "errors": errors[:20]}
