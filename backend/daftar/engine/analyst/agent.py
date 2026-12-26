"""Owner analyst: question in English or Arabic -> read-only SQL over the pack's views -> table + one-line answer.

Code does the parts that must be exact before and after the model:
  - entity linking (customer names in English or Arabic -> ids) and relative dates ("last month") are
    resolved in code and handed to the model as facts
  - refusals for anything that writes or leaves scope
  - the SQL guard and the read-only runner (guard.py)
The free stand-in for the model task "nl_to_sql" is an intent matcher with SQL templates.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from pydantic import BaseModel, Field
from rapidfuzz import fuzz, process

from daftar.common import add_months, normalise_digits
from daftar.engine.analyst.guard import SqlRejected, check_and_rewrite, run_readonly
from daftar.models.gateway import ModelGateway, mock_task
from daftar.packs.schema import Pack

WRITE_WORDS = re.compile(r"(?i)\b(delete|drop|update|insert|remove|erase|truncate|alter|modify|change|edit|write off|mark .* as|mark .* paid|"
                         r"set .* to|close all|resolve all)\b|احذف|حذف|امسح|مسح|عدّل|عدل|تعديل|غيّر|غير قيمة|أضف|اضف")
OUT_OF_SCOPE = re.compile(r"(?i)\b(password|salary|salaries|passport|home address|phone number|credit card|weather|bitcoin|"
                          r"another company|competitor'?s)\b|كلمة المرور|الراتب|رواتب|جواز|رقم الهاتف|الطقس")
AR_NUM_WORDS = {"ثلاثين": 30, "ستين": 60, "تسعين": 90, "عشرين": 20, "خمسة": 5, "عشرة": 10, "ثلاثة": 3, "ستة": 6}
EN_NUM_WORDS = {"thirty": 30, "sixty": 60, "ninety": 90, "twenty": 20, "five": 5, "ten": 10, "three": 3, "six": 6, "two": 2, "twelve": 12}
EMIRATES = {"dubai": "Dubai", "دبي": "Dubai", "abu dhabi": "Abu Dhabi", "أبوظبي": "Abu Dhabi", "ابوظبي": "Abu Dhabi", "أبو ظبي": "Abu Dhabi",
            "sharjah": "Sharjah", "الشارقة": "Sharjah", "ajman": "Ajman", "عجمان": "Ajman", "umm al quwain": "Umm Al Quwain",
            "أم القيوين": "Umm Al Quwain", "ras al khaimah": "Ras Al Khaimah", "رأس الخيمة": "Ras Al Khaimah", "fujairah": "Fujairah",
            "الفجيرة": "Fujairah"}


class SqlOut(BaseModel):
    sql: str | None = None
    refuse: bool = False
    refusal_reason: str | None = None
    intent: str | None = None
    chart: str | None = Field(default=None, description="bar|line|none")


def language_of(q: str) -> str:
    ar = len(re.findall(r"[\u0600-\u06FF]", q))
    lat = len(re.findall(r"[A-Za-z]", q))
    return "ar" if ar > lat else "en"


def resolve_facts(question: str, customers: list[dict], as_of: str) -> dict:
    """Code-side facts: matched customers, numbers, relative months, emirate. Given to the model as context."""
    q = normalise_digits(question)
    ql = q.lower()
    facts: dict[str, Any] = {"as_of": as_of}
    nums = [int(x) for x in re.findall(r"\b\d{1,4}\b", q)]
    for w, n in {**EN_NUM_WORDS, **AR_NUM_WORDS}.items():
        if re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", ql):
            nums.append(n)
    facts["numbers"] = nums
    d = date.fromisoformat(as_of)
    if re.search(r"last month|previous month|الشهر الماضي|الشهر السابق", ql):
        facts["month"] = add_months(d, -1).strftime("%Y-%m")
    elif re.search(r"this month|هذا الشهر", ql):
        facts["month"] = d.strftime("%Y-%m")
    for k, v in EMIRATES.items():
        if k in ql:
            facts["emirate"] = v
            break
    # customer names, English or Arabic, matched against master data in code
    names_en = {c["name_en"].lower(): c for c in customers}
    names_ar = {c["name_ar"]: c for c in customers}
    hits = []
    for c in customers:
        en, ar = c["name_en"].lower(), c["name_ar"]
        stem_en = en.split(" - ")[0]
        if en in ql or (ar and ar in q):
            hits.append((c, 100))
        elif len(stem_en) > 6 and stem_en in ql:
            area = en.split(" - ")[1] if " - " in en else ""
            hits.append((c, 92 if area and area in ql else 80))
        elif ar and ar.split(" - ")[0] in q:
            area = ar.split(" - ")[1] if " - " in ar else ""
            hits.append((c, 92 if area and area in q else 80))
    if not hits:  # partial names such as "Al Noor" or "النور": fuzzy match on the name stem
        words = set(re.findall(r"[^\W_]+", q))  # words without punctuation: "النور؟" is the word "النور"
        for c in customers:
            stem_en = c["name_en"].lower().split(" - ")[0]
            stem_ar = c["name_ar"].split(" - ")[0]
            first_en = " ".join(stem_en.split()[:2])
            if len(first_en) > 4 and re.search(r"(?<!\w)" + re.escape(first_en) + r"(?!\w)", ql):
                hits.append((c, 70))
            elif stem_ar and stem_ar.split()[-1] in words and len(stem_ar.split()[-1]) > 3:
                hits.append((c, 70))
    hits.sort(key=lambda x: -x[1])
    if hits:
        top = hits[0][1]
        facts["customers"] = [{"id": c["id"], "name_en": c["name_en"], "name_ar": c["name_ar"]} for c, s in hits if s == top][:10]
    facts["names_customer"] = bool(re.search(r"(?i)\b(does|did)\b.+\b(owe|pay)|balance of|account of|\bfor [A-Z]", question)) or "عليها" in q \
        or bool(re.search(r"(?:على|رصيد|حساب)\s+(?:ال)?(?:صيدلية|عيادة|مركز|مستشفى|مجمع)(?!ات)", q))
    return facts


def _n(facts, default):
    nums = [n for n in facts.get("numbers", []) if n not in (2026, 2027)]
    return nums[0] if nums else default


@mock_task("nl_to_sql", SqlOut)
def _mock_nl_to_sql(inputs: dict, tier: str) -> dict:
    """Intent templates over the pack's views. Honest baseline: it only knows the phrasings below."""
    q = inputs["question"]
    ql = normalise_digits(q).lower()
    f = inputs["facts"]
    has = lambda *words: any(w in ql for w in words)
    cust_ids = [c["id"] for c in f.get("customers", [])]
    cust_where = ("customer_id IN (" + ",".join(f"'{i}'" for i in cust_ids) + ")") if cust_ids else None
    em = f.get("emirate")
    em_where = f"emirate = '{em}'" if em else None
    mo_where = f"month = '{f['month']}'" if f.get("month") else None

    def where(*parts):
        ps = [p for p in parts if p]
        return (" WHERE " + " AND ".join(ps)) if ps else ""

    overdue = has("overdue", "late", "past due", "unpaid", "owe", "outstanding", "متأخر", "المتأخر", "مستحق", "متبقي", "المستحقة", "عليها", "مدين")
    disputed = has("disput", "نزاع", "متنازع", "خلاف")
    expiry = has("expir", "short dated", "انتهاء", "تنتهي", "ينتهي", "ستنتهي", "منتهي", "منتهية", "صلاحية", "انتهت")
    returns_ = has("return", "مرتجع", "المرتجعات")
    sales = has("sales", "sold", "revenue", "مبيعات", "المبيعات", "بيع")
    bucket = has("aging", "bucket", "ageing", "أعمار", "فئات")
    by_emirate = has("by emirate", "per emirate", "each emirate", "حسب الإمارة", "لكل إمارة")
    top = re.search(r"\btop\s*(\d+)?|أعلى\s*(\d+)?|أكبر\s*(\d+)?", ql)
    how_much = has("how much", "total", "كم", "إجمالي", "مجموع")
    count_q = has("how many", "number of", "كم عدد", "عدد")

    if expiry:
        if has("expired", "منتهية الصلاحية", "منتهي الصلاحية", "already expired", "انتهت", "past their expiry", "past expiry"):
            return {"intent": "expired_stock", "chart": "none", "sql":
                    "SELECT product_name_en, product_name_ar, batch, expiry, qty_on_hand, value_aed FROM v_near_expiry_stock "
                    "WHERE months_to_expiry < 0 ORDER BY value_aed DESC"}
        m = _n(f, inputs["settings"].get("near_expiry_months", 6))
        if how_much:
            return {"intent": "near_expiry_value", "chart": "none",
                    "sql": f"SELECT ROUND(SUM(value_aed), 2) AS near_expiry_value_aed FROM v_near_expiry_stock WHERE months_to_expiry >= 0 AND months_to_expiry < {m}"}
        return {"intent": "near_expiry_list", "chart": "bar", "sql":
                f"SELECT product_name_en, product_name_ar, batch, expiry, qty_on_hand, value_aed FROM v_near_expiry_stock "
                f"WHERE months_to_expiry >= 0 AND months_to_expiry < {m} ORDER BY months_to_expiry, value_aed DESC"}
    if returns_:
        return {"intent": "returns_by_customer", "chart": "bar", "sql":
                "SELECT customer_name_en, customer_name_ar, returns_count, returned_value_aed FROM v_returns_by_customer "
                f"{where('returns_count > 0', cust_where)} ORDER BY returned_value_aed DESC"}
    if sales:
        if by_emirate:
            return {"intent": "sales_by_emirate", "chart": "bar", "sql":
                    f"SELECT emirate, ROUND(SUM(sales_aed), 2) AS sales_aed FROM v_sales_by_customer{where(mo_where)} "
                    "GROUP BY emirate ORDER BY sales_aed DESC"}
        if top or not cust_where:
            n = (int(next((g for g in top.groups() if g), 10)) if top else 10)
            if not top and how_much:
                return {"intent": "sales_total", "chart": "none", "sql":
                        f"SELECT ROUND(SUM(sales_aed), 2) AS sales_aed FROM v_sales_by_customer{where(mo_where, em_where)}"}
            if not top:
                return {"intent": "sales_by_month", "chart": "line", "sql":
                        f"SELECT month, ROUND(SUM(sales_aed), 2) AS sales_aed FROM v_sales_by_customer{where(em_where)} GROUP BY month ORDER BY month"}
            return {"intent": "top_customers_sales", "chart": "bar", "sql":
                    f"SELECT customer_name_en, customer_name_ar, ROUND(SUM(sales_aed), 2) AS sales_aed FROM v_sales_by_customer"
                    f"{where(mo_where, em_where)} GROUP BY customer_id ORDER BY sales_aed DESC LIMIT {n}"}
        return {"intent": "customer_sales", "chart": "line", "sql":
                f"SELECT month, ROUND(SUM(sales_aed), 2) AS sales_aed FROM v_sales_by_customer{where(cust_where)} GROUP BY month ORDER BY month"}
    if disputed and not overdue:
        if how_much and not has("which", "who", "list", "من هي", "ما هي", "أي"):
            return {"intent": "disputed_total", "chart": "none",
                    "sql": f"SELECT ROUND(SUM(disputed_aed), 2) AS disputed_aed, COUNT(*) AS disputes FROM v_open_disputes{where(cust_where)}"}
        return {"intent": "disputes_by_customer", "chart": "bar", "sql":
                f"SELECT customer_name_en, customer_name_ar, COUNT(*) AS disputes, ROUND(SUM(disputed_aed), 2) AS disputed_aed FROM v_open_disputes"
                f"{where(cust_where)} GROUP BY customer_id ORDER BY disputed_aed DESC"}
    if bucket:
        return {"intent": "aging_buckets", "chart": "bar", "sql":
                "SELECT aging_bucket, COUNT(*) AS invoices, ROUND(SUM(outstanding_aed), 2) AS outstanding_aed FROM v_ar_aging "
                f"{where('outstanding_aed > 0', em_where)} GROUP BY aging_bucket ORDER BY MIN(days_overdue)"}
    if f.get("names_customer") and not cust_where:
        return {"refuse": True, "refusal_reason": "customer_not_found", "intent": "customer_balance"}
    if overdue or cust_where:
        days = _n(f, 0)
        if by_emirate:
            return {"intent": "overdue_by_emirate", "chart": "bar", "sql":
                    f"SELECT emirate, ROUND(SUM(outstanding_aed), 2) AS overdue_aed FROM v_ar_aging WHERE days_overdue > {days} "
                    "GROUP BY emirate ORDER BY overdue_aed DESC"}
        if cust_where:
            return {"intent": "customer_balance", "chart": "none", "sql":
                    f"SELECT customer_name_en, customer_name_ar, ROUND(SUM(outstanding_aed), 2) AS outstanding_aed, "
                    f"ROUND(SUM(CASE WHEN days_overdue > {days} THEN outstanding_aed ELSE 0 END), 2) AS overdue_aed, MAX(days_overdue) AS max_days_overdue "
                    f"FROM v_ar_aging WHERE {cust_where} GROUP BY customer_id"}
        if count_q and not has("which", "list", "من هي", "ما هي"):
            return {"intent": "overdue_count", "chart": "none", "sql":
                    f"SELECT COUNT(DISTINCT customer_id) AS customers, COUNT(*) AS invoices FROM v_ar_aging WHERE days_overdue > {days}{' AND ' + em_where if em_where else ''}"}
        if how_much and not has("which", "who", "list", "من هي", "ما هي", "أي ", "اي "):
            return {"intent": "overdue_total", "chart": "none", "sql":
                    f"SELECT ROUND(SUM(outstanding_aed), 2) AS overdue_aed FROM v_ar_aging WHERE days_overdue > {days}{' AND ' + em_where if em_where else ''}"}
        n = int(next((g for g in top.groups() if g), 10)) if top else 50
        return {"intent": "overdue_customers", "chart": "bar", "sql":
                "SELECT customer_name_en, customer_name_ar, COUNT(*) AS invoices, ROUND(SUM(outstanding_aed), 2) AS overdue_aed, "
                "ROUND(SUM(CASE WHEN is_disputed = 1 THEN outstanding_aed ELSE 0 END), 2) AS disputed_aed "
                f"FROM v_ar_aging WHERE days_overdue > {days}{' AND ' + em_where if em_where else ''} GROUP BY customer_id ORDER BY overdue_aed DESC LIMIT {n}"}
    return {"refuse": True, "refusal_reason": "not_understood", "intent": None}


def ask(conn, ws: dict, pack: Pack, question: str, gateway: ModelGateway, customers: list[dict]) -> dict:
    """Answer one question. Returns {answer, sql, columns, rows, refused, ...}."""
    lang = language_of(question)
    if len(question) > 500:
        return _refusal(lang, "too_long")
    if WRITE_WORDS.search(question):
        return _refusal(lang, "write_request")
    if OUT_OF_SCOPE.search(question):
        return _refusal(lang, "out_of_scope")
    facts = resolve_facts(question, customers, ws["as_of"])
    if facts.get("names_customer") and not facts.get("customers"):
        # decided in code, before any model: a question about one customer we cannot find never gets everybody's total
        return _refusal(lang, "customer_not_found")
    views = [{"name": v.name, "description": v.description.get("en"), "columns": v.columns} for v in pack.analytics.views]
    res = gateway.call("nl_to_sql", {"question": question, "language": lang, "facts": facts, "views": views,
                                     "glossary": pack.analytics.glossary, "settings": ws["settings"]}, workspace_id=ws["id"])
    out = res.output
    if out.get("refuse") or not out.get("sql"):
        return _refusal(lang, out.get("refusal_reason") or "not_understood")
    allowed = {v.name for v in pack.analytics.views}
    try:
        safe_sql = check_and_rewrite(out["sql"], allowed, ws["id"])
        cols, rows = run_readonly(conn.connection.driver_connection, safe_sql, allowed)
    except SqlRejected as e:
        return {**_refusal(lang, "unsafe_sql"), "detail": str(e), "sql": out.get("sql")}
    return {"refused": False, "language": lang, "intent": out.get("intent"), "sql": out["sql"], "columns": cols,
            "rows": [list(r) for r in rows], "chart": out.get("chart"), "answer": summarise(lang, cols, rows, out.get("intent")),
            "facts": facts}


REFUSALS = {
    "write_request": ("I can only read your data. Changes go through the approval queue, not through questions.",
                      "أستطيع قراءة البيانات فقط. التغييرات تتم عبر قائمة الموافقات وليس عبر الأسئلة."),
    "out_of_scope": ("That is outside what Daftar's analyst can see: it covers invoices, payments, disputes, stock and returns.",
                     "هذا خارج نطاق المحلل: يغطي الفواتير والمدفوعات والنزاعات والمخزون والمرتجعات."),
    "not_understood": ("I could not turn that into a question about your invoices, disputes, stock, returns or sales. Try rephrasing.",
                       "لم أفهم السؤال. جرّب صياغته عن الفواتير أو النزاعات أو المخزون أو المرتجعات أو المبيعات."),
    "unsafe_sql": ("I stopped that query because it did not pass the safety check.", "أوقفت الاستعلام لأنه لم يجتز فحص الأمان."),
    "too_long": ("Please ask a shorter question.", "يرجى طرح سؤال أقصر."),
    "customer_not_found": ("I could not find that customer in your list. Check the spelling or use the name on their invoices.",
                           "لم أجد هذا العميل في القائمة. تحقق من الاسم كما يظهر في الفواتير."),
}


def _refusal(lang: str, reason: str) -> dict:
    en, ar = REFUSALS[reason]
    return {"refused": True, "reason": reason, "language": lang, "answer": ar if lang == "ar" else en, "sql": None, "columns": [], "rows": []}


def summarise(lang: str, cols: list[str], rows: list[tuple], intent: str | None) -> str:
    if not rows:
        return "لا توجد نتائج." if lang == "ar" else "No rows match."
    if len(rows) == 1 and len(cols) <= 3:
        parts = [f"{c.replace('_', ' ')}: {_fmt(v)}" for c, v in zip(cols, rows[0])]
        return "، ".join(parts) if lang == "ar" else "; ".join(parts)
    money_col = next((i for i, c in enumerate(cols) if c.endswith("_aed")), None)
    if money_col is not None:
        total = sum((r[money_col] or 0) for r in rows)
        first = rows[0][0]
        if lang == "ar":
            name = rows[0][1] if len(cols) > 1 and cols[1].endswith("_ar") and rows[0][1] else first
            return f"{len(rows)} نتيجة، المجموع {_fmt(total)} درهم. الأعلى: {name} ({_fmt(rows[0][money_col])} درهم)."
        return f"{len(rows)} rows, total AED {_fmt(total)}. Largest: {first} (AED {_fmt(rows[0][money_col])})."
    return f"{len(rows)} نتيجة." if lang == "ar" else f"{len(rows)} rows."


def _fmt(v) -> str:
    if isinstance(v, float):
        return f"{v:,.2f}"
    return str(v)
