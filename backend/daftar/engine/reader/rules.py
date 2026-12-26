"""Rule-based document reading: the free stand-in for the hosted vision model, and the baseline it must beat.

Everything it knows about a business comes from the pack: document types, keywords, field labels
and types. It reads text (typed PDFs, text exports, OCR output).

Two strengths, so the router has something to choose between:
  fast    exact label matching, numeric OCR repair only
  strong  also fuzzy/contained labels, code repair, batch repair against master data
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from rapidfuzz import fuzz

from daftar.common import gtin_valid, normalise_digits, parse_date_text
from daftar.packs.schema import DocumentType, FieldSpec, Pack

OCR_TO_DIGIT = str.maketrans({"O": "0", "o": "0", "l": "1", "I": "1", "S": "5", "B": "8"})
NUMERIC_TYPES = {"gtin", "trn", "int", "money", "number", "percent"}
SEG_SPLIT = re.compile(r"\s{4,}")
CELL_SPLIT = re.compile(r"\s{2,}")


def norm_label(s: str) -> str:
    s = normalise_digits(s).lower().strip()
    s = s.strip(" :：.-|")
    s = re.sub(r"\s+", " ", s)
    return s


class LabelIndex:
    """Maps label text to field names for one document type (header or line fields)."""

    def __init__(self, fields: list[FieldSpec]):
        self.fields = {f.name: f for f in fields}
        self.exact: dict[str, str] = {}
        for f in fields:
            for lab in [*f.synonyms, *f.label.values(), f.name.replace("_", " ")]:
                k = norm_label(lab)
                if k and k not in self.exact:
                    self.exact[k] = f.name

    def match(self, text: str, tier: str) -> str | None:
        t = norm_label(text)
        if not t:
            return None
        if t in self.exact:  # a label that itself holds a slash, e.g. "B/L No"
            return self.exact[t]
        parts = [norm_label(p) for p in re.split(r"\s/\s|/", t)] if "/" in t else [t]
        if "/" in t and re.search(r"\s/\s", t):  # bilingual "English / عربي": try each side whole before splitting further
            sides = [norm_label(p) for p in re.split(r"\s/\s", t)]
            for p in sides:
                if p in self.exact:
                    return self.exact[p]
        votes: list[str] = []
        for p in parts:
            if p in self.exact:
                votes.append(self.exact[p])
        if votes:
            return votes[0]
        if tier != "strong":
            return None
        # OCR folding for labels: digits that look like letters inside words (8arcode -> barcode)
        folded = [re.sub(r"(?<=[a-z])[0158]|[0158](?=[a-z])", lambda m: {"0": "o", "1": "l", "5": "s", "8": "b"}[m.group(0)], p) for p in parts]
        for p in folded:
            if p in self.exact:
                return self.exact[p]
        parts = parts + folded
        best, best_len = None, 0
        for p in parts:
            for k, fname in self.exact.items():
                if len(k) < 3:
                    continue
                if re.search(r"(?:^|\s)" + re.escape(k) + r"(?:$|\s)", p) and len(k) > best_len:
                    best, best_len = fname, len(k)
        if best:
            return best
        for p in parts:
            for k, fname in self.exact.items():
                if len(k) >= 4 and fuzz.ratio(p, k) >= 90:
                    return fname
        return None


# ---------------- value parsing ----------------

def repair_numeric(s: str) -> tuple[str, bool]:
    fixed = s.translate(OCR_TO_DIGIT)
    return fixed, fixed != s


def repair_code(tok: str) -> tuple[str, bool]:
    """A confusable letter touching a digit inside a code becomes that digit (not the first character)."""
    chars = list(tok)
    changed = True
    any_change = False
    conf = {"O": "0", "l": "1", "S": "5", "B": "8", "I": "1"}
    # the run of letters a code starts with is a prefix (e.g. "ABC26...") and is left alone
    first_digit = next((i for i, ch in enumerate(chars) if not ch.isalpha()), len(chars))
    while changed:
        changed = False
        for i, ch in enumerate(chars):
            if i == 0 or i < first_digit or ch not in conf:
                continue
            left = chars[i - 1].isdigit()
            right = i + 1 < len(chars) and chars[i + 1].isdigit()
            if left or right:
                chars[i] = conf[ch]
                changed = any_change = True
    return "".join(chars), any_change


def parse_money(s: str) -> str | None:
    t = normalise_digits(s)
    t = re.sub(r"(?i)aed|درهم|dhs?", "", t).strip()
    t, _ = repair_numeric(t)
    m = re.search(r"-?\d[\d,]*(?:\.\d+)?", t)
    if not m:
        return None
    v = m.group(0)
    if re.fullmatch(r"-?\d+,\d{2}", v):
        v = v.replace(",", ".")
    v = v.replace(",", "")
    try:
        return str(Decimal(v).quantize(Decimal("0.01")))
    except InvalidOperation:
        return None


def parse_value(ftype: str, raw: str, tier: str) -> tuple[Any, float]:
    """Return (value, confidence) for raw text of a given field type; (None, 0) if it cannot be read."""
    s = normalise_digits(raw).strip()
    if not s:
        return None, 0.0
    repaired = False
    if ftype in NUMERIC_TYPES:
        s, repaired = repair_numeric(s)
    conf = 0.75 if repaired else 0.95
    if ftype == "date":
        s2, repaired = repair_code("#" + s)
        s = s2[1:]
        conf = 0.75 if repaired else 0.95
        d, _ = parse_date_text(s)
        return (d.isoformat(), conf) if d else (None, 0.0)
    if ftype == "money":
        v = parse_money(s)
        return (v, conf) if v is not None else (None, 0.0)
    if ftype in ("int",):
        m = re.search(r"-?\d+", s.replace(",", ""))
        return (int(m.group(0)), conf) if m else (None, 0.0)
    if ftype == "percent":
        m = re.search(r"\d+(?:\.\d+)?", s)
        if not m:
            return None, 0.0
        v = float(m.group(0))
        return (int(v) if v.is_integer() else v), conf
    if ftype == "number":
        m = re.search(r"-?\d+(?:\.\d+)?", s.replace(",", ""))
        return (float(m.group(0)), conf) if m else (None, 0.0)
    if ftype == "gtin":
        m = re.search(r"\d{8,14}", s.replace(" ", ""))
        if not m:
            return None, 0.0
        v = m.group(0)
        return v, (conf if gtin_valid(v) else 0.4)
    if ftype == "trn":
        digits = re.sub(r"\D", "", s)
        if not digits:
            return None, 0.0
        return digits, (conf if len(digits) == 15 else 0.5)
    if ftype in ("code", "batch"):
        m = re.search(r"[A-Za-z0-9][A-Za-z0-9\-/]*[A-Za-z0-9]|[A-Za-z0-9]", s)
        if not m:
            return None, 0.0
        v = m.group(0)
        if tier == "strong" and ftype == "code":
            v, ch = repair_code(v)
            if ch:
                conf = 0.75
        return v, conf
    # string
    v = re.sub(r"\s+", " ", raw).strip()
    return (v, 0.9) if v else (None, 0.0)


# ---------------- classification ----------------

def classify(text: str, pack: Pack, tier: str) -> tuple[str | None, float, str]:
    t = normalise_digits(text)
    lines = [l for l in t.split("\n") if l.strip()]
    head = "\n".join(lines[:6]).lower()
    body = t.lower()
    scores: dict[str, float] = {}
    for did, dt in pack.documents.items():
        sc = 0.0
        for kw in sorted(dt.keywords, key=len, reverse=True):
            k = kw.lower()
            if k in head:
                sc += 3 + len(k) / 10
            elif k in body:
                sc += 0.5
        idx = LabelIndex(dt.fields)
        for l in lines[:20]:
            for seg in SEG_SPLIT.split(l):
                if ":" in seg:
                    left, _, right = seg.partition(":")
                    f = idx.match(left, tier) or idx.match(right, tier)
                    if f and dt.field(f) and dt.field(f).required:
                        sc += 0.6
        scores[did] = sc
    if not scores or max(scores.values()) <= 0:
        return None, 0.0, "unknown"
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    best, s1 = ranked[0]
    s2 = ranked[1][1] if len(ranked) > 1 else 0.0
    conf = round(min(0.99, 0.5 + (s1 - s2) / (s1 + 1e-9) * 0.5), 3)
    ar = len(re.findall(r"[\u0600-\u06FF]", t))
    lat = len(re.findall(r"[A-Za-z]", t))
    lang = "ar" if ar > lat * 2 else "en" if lat > ar * 2 else "mixed"
    return best, conf, lang


# ---------------- extraction ----------------

def _segments(line: str):
    """Yield the label/value candidates of each segment of a line: [(label, value), (value-first RTL form)]."""
    for seg in SEG_SPLIT.split(line):
        seg = seg.strip()
        if ":" not in seg:
            continue
        left, _, right = seg.partition(":")
        yield [(left, right), (right, left)]


def _is_table_line(line: str) -> bool:
    return line.count("|") >= 3


def extract(text: str, doc: DocumentType, tier: str) -> dict:
    """Read header fields and line items. Fields not seen are returned as None (never guessed)."""
    raw_lines = text.split("\n")
    hidx = LabelIndex(doc.fields)
    lidx = LabelIndex(doc.line_fields)
    fields: dict[str, dict] = {f.name: {"value": None, "confidence": 0.0, "source": None} for f in doc.fields}
    used_lines: set[int] = set()
    table_start = _find_table(raw_lines, lidx, tier)
    table_rows = set()
    lines_out: list[dict] = []
    if table_start is not None:
        lines_out, table_rows = _read_table(raw_lines, table_start, lidx, doc, tier)
    else:
        lines_out, table_rows = _read_item_blocks(raw_lines, lidx, doc, tier)

    for i, line in enumerate(raw_lines):
        if i in table_rows or not line.strip():
            continue
        found = False
        for options in _segments(line):
            for label, value in options:
                fname = hidx.match(label, tier)
                if not fname or fields[fname]["value"] is not None:
                    continue
                v, c = parse_value(hidx.fields[fname].type, value, tier)
                if v is None:
                    continue
                fields[fname] = {"value": v, "confidence": c, "source": line.strip()}
                used_lines.add(i)
                found = True
                break
        if found:
            continue
        # label on its own line, value on the next line
        fname = hidx.match(line, tier)
        if fname and fields[fname]["value"] is None and i + 1 < len(raw_lines):
            nxt = raw_lines[i + 1]
            if nxt.strip() and hidx.match(nxt, tier) is None and (i + 1) not in table_rows:
                v, c = parse_value(hidx.fields[fname].type, nxt, tier)
                if v is not None:
                    fields[fname] = {"value": v, "confidence": round(c * 0.95, 3), "source": f"{line.strip()} / {nxt.strip()}"}
    gaps = row_gaps(lines_out)
    return {"fields": fields, "lines": lines_out, "row_gaps": gaps}


def _cells(line: str) -> list[str]:
    if _is_table_line(line):
        parts = line.strip().strip("|").split("|")
        return [p.strip() for p in parts]
    return [c.strip() for c in CELL_SPLIT.split(line.strip()) if c.strip()]


def _find_table(lines: list[str], lidx: LabelIndex, tier: str) -> int | None:
    for i, line in enumerate(lines):
        cells = _cells(line)
        if len(cells) < 3:
            continue
        if sum(1 for c in cells if re.search(r"[:：]\s*\S", c)) * 2 >= len(cells):
            continue  # "Label: value  Label: value" is one item written as a form, not a table header
        hits = sum(1 for c in cells if lidx.match(c, tier))
        if hits >= 3 and hits >= len(cells) // 2:
            return i
    return None


def _read_table(lines, start, lidx, doc, tier):
    header = _cells(lines[start])
    colmap = [lidx.match(c, tier) for c in header]
    rows_used = {start}
    out = []
    desc_col = next((j for j, f in enumerate(colmap) if f and lidx.fields[f].type == "string"), None)
    for i in range(start + 1, len(lines)):
        line = lines[i]
        if not line.strip():
            if out:
                break
            continue
        if re.fullmatch(r"[\s|\-:=]+", line):
            rows_used.add(i)
            continue
        cells = _cells(line)
        if len(cells) < 3:
            break
        if len(cells) > len(colmap) and desc_col is not None:
            extra = len(cells) - len(colmap)
            cells = cells[:desc_col] + [" ".join(cells[desc_col:desc_col + extra + 1])] + cells[desc_col + extra + 1:]
        rows_used.add(i)
        item: dict[str, dict] = {}
        nums = [normalise_digits(cells[j]).strip() for j, f in enumerate(colmap) if f is None and j < len(cells)]
        if nums and nums[0].isdigit():
            item["_row_no"] = int(nums[0])
        for j, f in enumerate(colmap):
            if f is None or j >= len(cells):
                continue
            v, c = parse_value(lidx.fields[f].type, cells[j], tier)
            item[f] = {"value": v, "confidence": c if v is not None else 0.0, "source": line.strip() if v is not None else None}
        _finish_item(item, doc)
        out.append(item)
    return out, rows_used


def row_gaps(lines: list[dict]) -> int:
    """Rows numbered 1..n on the document: a gap means a row was lost (fold, glare, cut-off photo)."""
    nums = [ln.pop("_row_no") for ln in lines if "_row_no" in ln]
    if len(nums) < 1:
        return 0
    expected = set(range(1, max(nums) + 1))
    return len(expected - set(nums))


ITEM_START = re.compile(r"^\s*(\d+)\)\s*(.+)$")


def _read_item_blocks(lines, lidx, doc, tier):
    """Items written as '1) description' then 'Label: value  Label: value' on the next line."""
    out, used = [], set()
    i = 0
    desc_field = next((f.name for f in doc.line_fields if f.type == "string"), None)
    while i < len(lines):
        m = ITEM_START.match(normalise_digits(lines[i]))
        if not m or i + 1 >= len(lines):
            i += 1
            continue
        item: dict[str, dict] = {}
        if desc_field:
            item[desc_field] = {"value": m.group(2).strip(), "confidence": 0.85, "source": lines[i].strip()}
        kv_line = lines[i + 1]
        for seg in CELL_SPLIT.split(kv_line.strip()):
            if ":" not in seg:
                continue
            lab, _, val = seg.partition(":")
            f = lidx.match(lab, tier)
            if f and f not in item:
                v, c = parse_value(lidx.fields[f].type, val, tier)
                item[f] = {"value": v, "confidence": c if v is not None else 0.0, "source": kv_line.strip() if v is not None else None}
        if len(item) >= 3:
            _finish_item(item, doc)
            out.append(item)
            used.update({i, i + 1})
            i += 2
        else:
            i += 1
    return out, used


def _finish_item(item: dict, doc: DocumentType) -> None:
    for f in doc.line_fields:
        item.setdefault(f.name, {"value": None, "confidence": 0.0, "source": None})


CONFUSABLE = {("5", "S"), ("S", "5"), ("8", "B"), ("B", "8"), ("0", "O"), ("O", "0"), ("1", "l"), ("l", "1")}


def repair_against_known(value: str, known: list[str]) -> str | None:
    """If value differs from exactly one known code only by OCR-confusable characters, return that code."""
    if not value or value in known:
        return None
    cand = [k for k in known if len(k) == len(value) and all(a == b or (a, b) in CONFUSABLE for a, b in zip(value, k))]
    return cand[0] if len(cand) == 1 else None
