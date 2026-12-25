"""Small shared helpers: money, GS1 check digits, TRNs, dates and Arabic text normalisation.

Money rule (one rule, everywhere): amounts are Decimal, rounded half-up to 0.01 AED.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENT = Decimal("0.01")


def money(x) -> Decimal:
    """Round to fils (0.01 AED), half up. Raises on NaN/inf/garbage."""
    try:
        d = x if isinstance(x, Decimal) else Decimal(str(x))
    except (InvalidOperation, ValueError) as e:
        raise ValueError(f"not a money amount: {x!r}") from e
    if not d.is_finite():
        raise ValueError(f"not a finite amount: {x!r}")
    return d.quantize(CENT, rounding=ROUND_HALF_UP)


def line_total(qty: int, unit_price) -> Decimal:
    return money(Decimal(qty) * money(unit_price))


def vat_of(amount, rate_pct) -> Decimal:
    return money(money(amount) * Decimal(str(rate_pct)) / Decimal(100))


# ---------------- GS1 ----------------

def gs1_check_digit(body: str) -> int:
    """Check digit for a GS1 key body (GTIN-8/12/13/14 without its last digit)."""
    if not body.isdigit():
        raise ValueError("GS1 body must be digits")
    total = 0
    for i, ch in enumerate(reversed(body)):
        total += int(ch) * (3 if i % 2 == 0 else 1)
    return (10 - total % 10) % 10


def gtin_valid(code: str | None) -> bool:
    if not code or not isinstance(code, str) or not code.isdigit() or len(code) not in (8, 12, 13, 14):
        return False
    return gs1_check_digit(code[:-1]) == int(code[-1])


def make_gtin(body12: str) -> str:
    return body12 + str(gs1_check_digit(body12))


# ---------------- TRN ----------------

TRN_RE = re.compile(r"^\d{15}$")


def trn_valid_format(trn: str | None) -> bool:
    return bool(trn) and isinstance(trn, str) and bool(TRN_RE.match(trn))


# ---------------- dates ----------------

def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    y += d.year
    m += 1
    day = min(d.day, calendar.monthrange(y, m)[1])
    return date(y, m, day)


def months_between(a: date, b: date) -> float:
    """Months from a to b (b later => positive), approximate to 30.44 days."""
    return (b - a).days / 30.4375


def parse_iso(s: str | None) -> date | None:
    if not s:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


# ---------------- Arabic normalisation ----------------

ARABIC_INDIC = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"


def to_arabic_digits(s: str) -> str:
    return "".join(ARABIC_DIGITS[int(c)] if c.isdigit() and c.isascii() else c for c in s)


def normalise_digits(s: str) -> str:
    """Arabic-Indic and Persian digits -> ASCII; Arabic decimal/thousands separators -> . and nothing."""
    return s.translate(ARABIC_INDIC).replace("٫", ".").replace("٬", "").replace("،", ",")


AR_MONTHS = {
    # Levantine/Gulf Gregorian names and Egyptian-style names
    "يناير": 1, "كانون الثاني": 1, "فبراير": 2, "شباط": 2, "مارس": 3, "آذار": 3, "أبريل": 4, "ابريل": 4, "نيسان": 4,
    "مايو": 5, "أيار": 5, "يونيو": 6, "حزيران": 6, "يوليو": 7, "تموز": 7, "أغسطس": 8, "اغسطس": 8, "آب": 8,
    "سبتمبر": 9, "أيلول": 9, "أكتوبر": 10, "اكتوبر": 10, "تشرين الأول": 10, "نوفمبر": 11, "تشرين الثاني": 11,
    "ديسمبر": 12, "كانون الأول": 12,
}
EN_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}
EN_MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_name) if m})
AR_MONTH_NAMES = ["", "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]


_DATE_PATTERNS = [
    (re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b"), "ymd"),
    (re.compile(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})\b"), "dmy"),
    (re.compile(r"\b(\d{1,2})[ \-]([A-Za-z]{3,9})[ \-,]+(\d{4})\b"), "d_mon_y"),
    (re.compile(r"\b([A-Za-z]{3,9}) (\d{1,2}),? (\d{4})\b"), "mon_d_y"),
    (re.compile(r"\b(\d{1,2})[/.\-](\d{4})\b"), "my"),  # expiry style 03/2027 -> last day of month
]


def parse_date_text(text: str) -> tuple[date | None, str | None]:
    """Find the first date in text (UAE convention: day before month). Returns (date, matched text)."""
    t = normalise_digits(text)
    for name, num in sorted(AR_MONTHS.items(), key=lambda kv: -len(kv[0])):
        if name in t:
            m = re.search(r"(\d{1,2})\s*" + re.escape(name) + r"\s*,?\s*(\d{4})", t)
            if m:
                try:
                    return date(int(m.group(2)), num, int(m.group(1))), m.group(0)
                except ValueError:
                    pass
            m = re.search(re.escape(name) + r"\s*(\d{4})", t)
            if m:
                y = int(m.group(1))
                return date(y, num, calendar.monthrange(y, num)[1]), m.group(0)
    for rx, kind in _DATE_PATTERNS:
        m = rx.search(t)
        if not m:
            continue
        try:
            if kind == "ymd":
                return date(int(m.group(1)), int(m.group(2)), int(m.group(3))), m.group(0)
            if kind == "dmy":
                return date(int(m.group(3)), int(m.group(2)), int(m.group(1))), m.group(0)
            if kind == "d_mon_y":
                mon = EN_MONTHS.get(m.group(2).lower())
                if mon:
                    return date(int(m.group(3)), mon, int(m.group(1))), m.group(0)
            if kind == "mon_d_y":
                mon = EN_MONTHS.get(m.group(1).lower())
                if mon:
                    return date(int(m.group(3)), mon, int(m.group(2))), m.group(0)
            if kind == "my":
                mon, y = int(m.group(1)), int(m.group(2))
                if 1 <= mon <= 12:
                    return date(y, mon, calendar.monthrange(y, mon)[1]), m.group(0)
        except ValueError:
            continue
    return None, None


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None).isoformat() + "Z"


def daterange(start: date, days: int):
    for i in range(days):
        yield start + timedelta(days=i)
