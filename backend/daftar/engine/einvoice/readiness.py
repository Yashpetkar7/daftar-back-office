"""UAE e-invoice readiness: is everything a Tax Invoice must carry present, and what would fix each gap?

The list of 41 mandatory fields comes from the Ministry of Finance, "UAE Electronic Invoice Mandatory Fields",
V 1.1, 28 October 2026, section 4.1 (Tax Invoice). Fields are filled from three places, in this order:
  1. the invoice as read (number, dates, TRNs, totals, lines)
  2. the workspace's e-invoice profile (seller details and values the e-invoicing provider gives)
  3. master data (the buyer's address)
A value Daftar can only propose (a tax category from the VAT rate, a unit code from the pack) is marked "suggested":
a person confirms it. A value nobody gave is "missing", with the fix in English and Arabic.

This is a readiness check before an invoice goes to an Accredited Service Provider. It is not the official
validator, and Daftar is not an Accredited Service Provider. Code decides every status; no model is involved.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from decimal import Decimal

from daftar.common import money

SOURCE = {"title": "UAE Electronic Invoice Mandatory Fields", "version": "V 1.1", "date": "2026-10-28",
          "section": "4.1 Mandatory fields in an electronic Tax Invoice", "publisher": "UAE Ministry of Finance"}
DISCLAIMER = {
    "en": "Readiness check against the Ministry of Finance list of mandatory fields (V 1.1, 28 October 2026). "
          "It is not the official validator, and Daftar is not an Accredited Service Provider.",
    "ar": "فحص جاهزية مقابل قائمة الحقول الإلزامية الصادرة عن وزارة المالية (الإصدار 1.1، 28 أكتوبر 2026). "
          "هذا ليس المدقق الرسمي، ودفتر ليس مزود خدمة معتمدًا.",
}
REG_TYPES = {"TL", "EID", "PAS", "CD"}  # section 4.1, field 14
EMIRATE_CODES = {"Abu Dhabi": "AZ", "Ajman": "AJ", "Dubai": "DU", "Fujairah": "FU", "Ras Al Khaimah": "RK",
                 "Sharjah": "SH", "Umm Al Quwain": "UQ"}  # ISO 3166-2:AE subdivision codes

# (no, key, English name as in the document, Arabic name)
FIELDS = [
    (1, "invoice_number", "Invoice number", "رقم الفاتورة"),
    (2, "invoice_date", "Invoice date", "تاريخ الفاتورة"),
    (3, "invoice_type_code", "Invoice type code", "رمز نوع الفاتورة"),
    (4, "currency_code", "Invoice currency Code", "رمز عملة الفاتورة"),
    (5, "transaction_type_code", "Invoice transaction type code", "رمز نوع المعاملة"),
    (6, "due_date", "Payment due date", "تاريخ استحقاق الدفع"),
    (7, "business_process_type", "Business process type", "نوع العملية التجارية"),
    (8, "specification_identifier", "Specification Identifier", "معرّف المواصفة"),
    (9, "payment_means_code", "Payment means type code", "رمز وسيلة الدفع"),
    (10, "seller_name", "Seller name", "اسم البائع"),
    (11, "seller_electronic_address", "Seller electronic address", "العنوان الإلكتروني للبائع"),
    (12, "seller_electronic_identifier", "Seller electronic identifier", "المعرّف الإلكتروني للبائع"),
    (13, "seller_legal_registration_id", "Seller legal registration identifier", "رقم التسجيل القانوني للبائع"),
    (14, "seller_legal_registration_type", "Seller legal registration identifier type", "نوع رقم التسجيل القانوني للبائع"),
    (15, "seller_tax_id", "Seller tax identifier", "الرقم الضريبي للبائع"),
    (16, "seller_tax_scheme", "Seller tax scheme code", "رمز النظام الضريبي للبائع"),
    (17, "seller_address_line", "Seller address line 1", "سطر عنوان البائع 1"),
    (18, "seller_city", "Seller city", "مدينة البائع"),
    (19, "seller_subdivision", "Seller country subdivision", "إمارة البائع"),
    (20, "seller_country", "Seller country code", "رمز دولة البائع"),
    (21, "buyer_name", "Buyer name", "اسم المشتري"),
    (22, "buyer_electronic_address", "Buyer electronic address", "العنوان الإلكتروني للمشتري"),
    (23, "buyer_electronic_identifier", "Buyer electronic identifier", "المعرّف الإلكتروني للمشتري"),
    (24, "buyer_tax_id", "Buyer tax identifier", "الرقم الضريبي للمشتري"),
    (25, "buyer_tax_scheme", "Buyer tax scheme code", "رمز النظام الضريبي للمشتري"),
    (26, "buyer_address_line", "Buyer address line 1", "سطر عنوان المشتري 1"),
    (27, "buyer_city", "Buyer city", "مدينة المشتري"),
    (28, "buyer_subdivision", "Buyer country subdivision", "إمارة المشتري"),
    (29, "buyer_country", "Buyer country code", "رمز دولة المشتري"),
    (30, "sum_line_net", "Sum of Invoice line net amount", "مجموع صافي مبالغ الأسطر"),
    (31, "total_without_tax", "Invoice total amount without tax", "إجمالي الفاتورة دون الضريبة"),
    (32, "total_tax", "Invoice total tax amount", "إجمالي ضريبة الفاتورة"),
    (33, "total_with_tax", "Invoice total amount with tax", "إجمالي الفاتورة شامل الضريبة"),
    (34, "amount_due", "Amount due for payment", "المبلغ المستحق للدفع"),
    (35, "tax_category_taxable", "Tax category taxable amount", "المبلغ الخاضع للضريبة لكل فئة"),
    (36, "tax_category_tax", "Tax category tax amount", "مبلغ الضريبة لكل فئة"),
    (37, "tax_category_code", "Tax category code", "رمز فئة الضريبة"),
    (38, "tax_category_rate", "Tax category rate", "نسبة فئة الضريبة"),
    (39, "line_id", "Invoice line identifier", "معرّف سطر الفاتورة"),
    (40, "invoiced_quantity", "Invoiced quantity", "الكمية المفوترة"),
    (41, "unit_code", "Unit of measure code", "رمز وحدة القياس"),
]
assert len(FIELDS) == 41 and [f[0] for f in FIELDS] == list(range(1, 42))

# What a person sets once in the e-invoice profile, with the fix wording when it is not set.
PROFILE_KEYS = {
    "seller_name": ("Enter the seller's registered legal name in the e-invoice profile.", "أدخل الاسم القانوني المسجل للبائع في ملف الفوترة الإلكترونية."),
    "seller_legal_registration_id": ("Enter the trade licence (or other registration) number in the e-invoice profile.", "أدخل رقم الرخصة التجارية (أو رقم التسجيل) في ملف الفوترة الإلكترونية."),
    "seller_legal_registration_type": ("Choose the registration type: TL, EID, PAS or CD.", "اختر نوع التسجيل: TL أو EID أو PAS أو CD."),
    "seller_address_line": ("Enter the seller's address line in the e-invoice profile.", "أدخل سطر عنوان البائع في ملف الفوترة الإلكترونية."),
    "seller_city": ("Enter the seller's city in the e-invoice profile.", "أدخل مدينة البائع في ملف الفوترة الإلكترونية."),
    "seller_subdivision": ("Choose the seller's emirate in the e-invoice profile.", "اختر إمارة البائع في ملف الفوترة الإلكترونية."),
    "business_process_type": ("Enter the business process value your e-invoicing provider gives you.", "أدخل قيمة العملية التجارية التي يعطيك إياها مزود الفوترة الإلكترونية."),
    "specification_identifier": ("Enter the specification identifier your e-invoicing provider gives you.", "أدخل معرّف المواصفة الذي يعطيك إياه مزود الفوترة الإلكترونية."),
    "payment_means_code": ("Choose how customers pay (for example 30, credit transfer) in the e-invoice profile.", "اختر طريقة دفع العملاء (مثلًا 30، تحويل بنكي) في ملف الفوترة الإلكترونية."),
    "invoice_type_code": ("Enter the invoice type code your e-invoicing provider uses for a tax invoice.", "أدخل رمز نوع الفاتورة الضريبية الذي يستخدمه مزود الفوترة الإلكترونية."),
}
# Values the document fixes, or that have one usual value a person confirms once.
DEFAULT_PROFILE = {"currency_code": "AED", "seller_electronic_identifier": "0235", "seller_tax_scheme": "VAT",
                   "buyer_tax_scheme": "VAT", "seller_country": "AE", "buyer_country": "AE", "buyer_electronic_identifier": "0235",
                   "transaction_type_code": "00000000"}
SUGGESTED_DEFAULTS = {"transaction_type_code"}  # eight flags, all "not applicable": a person confirms they fit
TRN = re.compile(r"^\d{15}$")


@dataclass
class FieldResult:
    no: int
    key: str
    name_en: str
    name_ar: str
    status: str          # ok | suggested | missing | wrong
    value: str | None
    source: str          # invoice | profile | master_data | computed | rule
    fix_en: str | None = None
    fix_ar: str | None = None


def _v(fields: dict, *names):
    for n in names:
        v = fields.get(n)
        if isinstance(v, dict):
            v = v.get("value")
        if v not in (None, ""):
            return v
    return None


def check(invoice: dict, profile: dict, buyer: dict | None, uom_codes: dict | None = None, paid: str | None = None) -> dict:
    """invoice: {"fields": {name: value}, "lines": [{name: value}]} as read; profile: the workspace's e-invoice profile;
    buyer: {"name", "trn", "address_line", "city", "emirate"} from master data or None.
    Returns {"ready", "counts", "fields": [...], "tax_categories": [...], "source", "disclaimer"}."""
    f = invoice.get("fields", {})
    lines = invoice.get("lines", [])
    prof = {**DEFAULT_PROFILE, **{k: v for k, v in (profile or {}).items() if v not in (None, "")}}
    buyer = buyer or {}
    out: list[FieldResult] = []

    def add(no, status, value, source, fix=(None, None)):
        _, key, en, ar = FIELDS[no - 1]
        out.append(FieldResult(no, key, en, ar, status, None if value is None else str(value), source, fix[0], fix[1]))

    def from_doc(no, value, fix):
        add(no, "ok" if value is not None else "missing", value, "invoice", (None, None) if value is not None else fix)

    def from_profile(no, key):
        val = prof.get(key)
        if val is None:
            add(no, "missing", None, "profile", PROFILE_KEYS.get(key, ("Set this in the e-invoice profile.", "اضبط هذا في ملف الفوترة الإلكترونية.")))
        else:
            add(no, "suggested" if key in SUGGESTED_DEFAULTS and key not in (profile or {}) else "ok", val, "profile",
                ("Confirm that none of the eight transaction flags applies (free zone, deemed supply, margin scheme, summary, "
                 "continuous supply, disclosed agent, e-commerce, export).",
                 "أكّد أن أيًا من علامات المعاملة الثماني لا ينطبق (منطقة حرة، توريد اعتباري، نظام الهامش، فاتورة ملخصة، "
                 "توريد مستمر، وكيل معلن، تجارة إلكترونية، تصدير).") if key in SUGGESTED_DEFAULTS and key not in (profile or {}) else (None, None))

    inv_no = _v(f, "invoice_number")
    from_doc(1, inv_no, ("The invoice number could not be read. Check the paper.", "تعذرت قراءة رقم الفاتورة. راجع المستند الأصلي."))
    from_doc(2, _v(f, "invoice_date"), ("The invoice date could not be read. Check the paper.", "تعذرت قراءة تاريخ الفاتورة. راجع المستند الأصلي."))
    from_profile(3, "invoice_type_code")
    cur = prof["currency_code"]
    add(4, "ok" if cur == "AED" or re.fullmatch(r"[A-Z]{3}", cur) else "wrong", cur, "profile",
        (None, None) if re.fullmatch(r"[A-Z]{3}", cur) else ("Use a three-letter currency code such as AED.", "استخدم رمز عملة من ثلاثة أحرف مثل AED."))
    tt = prof["transaction_type_code"]
    if not re.fullmatch(r"[01]{8}", tt):
        add(5, "wrong", tt, "profile", ("The transaction type is eight flags of 0 or 1.", "نوع المعاملة ثماني علامات كل منها 0 أو 1."))
    else:
        from_profile(5, "transaction_type_code")
    due = _v(f, "due_date")
    from_doc(6, due, ("Print the payment due date on the invoice.", "اطبع تاريخ استحقاق الدفع على الفاتورة."))
    from_profile(7, "business_process_type")
    from_profile(8, "specification_identifier")
    from_profile(9, "payment_means_code")
    from_profile(10, "seller_name")
    seller_trn = _v(f, "seller_trn") or prof.get("seller_tax_id")
    # field 11: the description says the seller electronic address "is the Tax Identification Number (TIN)"
    add(11, "ok" if seller_trn else "missing", seller_trn, "invoice",
        (None, None) if seller_trn else ("Print the seller TRN on the invoice; it is also the electronic address.",
                                         "اطبع الرقم الضريبي للبائع على الفاتورة؛ فهو أيضًا العنوان الإلكتروني."))
    eid = prof["seller_electronic_identifier"]
    add(12, "ok" if eid == "0235" else "wrong", eid, "rule",
        (None, None) if eid == "0235" else ("For businesses registered in the UAE this is the fixed value 0235.", "للمنشآت المسجلة في الدولة هذه القيمة ثابتة: 0235."))
    from_profile(13, "seller_legal_registration_id")
    rt = prof.get("seller_legal_registration_type")
    if rt is not None and rt not in REG_TYPES:
        add(14, "wrong", rt, "profile", PROFILE_KEYS["seller_legal_registration_type"])
    else:
        from_profile(14, "seller_legal_registration_type")
    if seller_trn is None:
        add(15, "missing", None, "invoice", ("Print the seller TRN on the invoice.", "اطبع الرقم الضريبي للبائع على الفاتورة."))
    elif not TRN.match(str(seller_trn)):
        add(15, "wrong", seller_trn, "invoice", ("A TRN has 15 digits.", "يتكون الرقم الضريبي من 15 رقمًا."))
    else:
        add(15, "ok", seller_trn, "invoice")
    from_profile(16, "seller_tax_scheme")
    from_profile(17, "seller_address_line")
    from_profile(18, "seller_city")
    sub = prof.get("seller_subdivision")
    sub = EMIRATE_CODES.get(sub, sub)
    if sub is not None and sub not in EMIRATE_CODES.values():
        add(19, "wrong", sub, "profile", ("Use the emirate's code: AZ, AJ, DU, FU, RK, SH or UQ.", "استخدم رمز الإمارة: AZ أو AJ أو DU أو FU أو RK أو SH أو UQ."))
    else:
        add(19, "ok" if sub else "missing", sub, "profile", (None, None) if sub else PROFILE_KEYS["seller_subdivision"])
    add(20, "ok" if prof["seller_country"] == "AE" else "wrong", prof["seller_country"], "rule",
        (None, None) if prof["seller_country"] == "AE" else ("For the UAE the country code is AE.", "رمز دولة الإمارات هو AE."))
    bname = _v(f, "customer_name") or buyer.get("name")
    from_doc(21, bname, ("Print the buyer's full name on the invoice.", "اطبع اسم المشتري الكامل على الفاتورة."))
    btrn = _v(f, "buyer_trn") or buyer.get("trn")
    add(22, "ok" if buyer.get("electronic_address") or btrn else "missing", buyer.get("electronic_address") or btrn, "master_data",
        (None, None) if (buyer.get("electronic_address") or btrn) else
        ("Add the buyer's TRN, which is their electronic address.", "أضف الرقم الضريبي للمشتري، فهو عنوانه الإلكتروني."))
    add(23, "ok", prof["buyer_electronic_identifier"], "rule")
    if btrn is None:
        add(24, "missing", None, "invoice", ("Print the buyer TRN on the invoice.", "اطبع الرقم الضريبي للمشتري على الفاتورة."))
    elif not TRN.match(str(btrn)):
        add(24, "wrong", btrn, "invoice", ("A TRN has 15 digits.", "يتكون الرقم الضريبي من 15 رقمًا."))
    else:
        add(24, "ok", btrn, "invoice")
    from_profile(25, "buyer_tax_scheme")
    for no, key in ((26, "address_line"), (27, "city")):
        val = buyer.get(key)
        add(no, "ok" if val else "missing", val, "master_data", (None, None) if val else
            ("Add the buyer's address line and city to the customer's record.", "أضف سطر عنوان المشتري ومدينته إلى سجل العميل."))
    bsub = EMIRATE_CODES.get(buyer.get("emirate"), buyer.get("emirate"))
    add(28, "ok" if bsub in EMIRATE_CODES.values() else "missing", bsub, "master_data", (None, None) if bsub in EMIRATE_CODES.values()
        else ("Add the buyer's emirate to the customer's record.", "أضف إمارة المشتري إلى سجل العميل."))
    add(29, "ok", prof["buyer_country"], "rule")

    # amounts: computed from the lines in code, compared with what the invoice states
    nets, cats = [], {}
    for ln in lines:
        q, p = _v(ln, "qty"), _v(ln, "unit_price")
        net = _v(ln, "line_total")
        if net is None and q is not None and p is not None:
            net = money(Decimal(str(q)) * Decimal(str(p)))
        if net is None:
            continue
        net = money(net)
        nets.append(net)
        rate = Decimal(str(_v(ln, "vat_rate") if _v(ln, "vat_rate") is not None else 0))
        c = cats.setdefault(str(rate), {"rate": rate, "taxable": Decimal("0")})
        c["taxable"] += net
    line_sum = money(sum(nets, Decimal("0"))) if nets else None
    sub_s, vat_s, tot_s = _v(f, "subtotal"), _v(f, "vat_total"), _v(f, "total_with_vat")

    def amount(no, stated, computed, fix):
        if stated is None and computed is None:
            add(no, "missing", None, "invoice", fix)
        elif stated is not None and computed is not None and money(stated) != money(computed):
            add(no, "wrong", stated, "invoice", (f"The invoice says {money(stated)}, the lines add up to {money(computed)}.",
                                                 f"الفاتورة تذكر {money(stated)}، ومجموع الأسطر {money(computed)}."))
        else:
            add(no, "ok", money(stated if stated is not None else computed), "invoice" if stated is not None else "computed")

    amount(30, None, line_sum, ("No invoice lines could be read.", "تعذرت قراءة أسطر الفاتورة."))
    amount(31, sub_s, line_sum, ("Print the total without tax.", "اطبع الإجمالي دون الضريبة."))
    vat_calc = money(sum((c["taxable"] * c["rate"] / 100 for c in cats.values()), Decimal("0"))) if cats else None
    amount(32, vat_s, vat_calc, ("Print the total tax amount.", "اطبع إجمالي مبلغ الضريبة."))
    with_tax = money(money(sub_s if sub_s is not None else line_sum or 0) + money(vat_s if vat_s is not None else vat_calc or 0)) \
        if (sub_s is not None or line_sum is not None) else None
    amount(33, tot_s, with_tax, ("Print the total with tax.", "اطبع الإجمالي شامل الضريبة."))
    due_amt = None if tot_s is None and with_tax is None else money(money(tot_s if tot_s is not None else with_tax) - money(paid or 0))
    add(34, "ok" if due_amt is not None else "missing", due_amt, "computed", (None, None) if due_amt is not None else
        ("The amount due cannot be worked out without the total.", "لا يمكن حساب المبلغ المستحق دون الإجمالي."))

    tax_categories = []
    for c in cats.values():
        code = "S" if c["rate"] > 0 else "Z"
        tax_categories.append({"code": code, "rate": str(c["rate"]), "taxable": str(money(c["taxable"])),
                               "tax": str(money(c["taxable"] * c["rate"] / 100)), "status": "suggested"})
    if tax_categories:
        tc = "; ".join(f"{t['code']} {t['rate']}%: {t['taxable']}" for t in tax_categories)
        add(35, "ok", tc, "computed")
        add(36, "ok", "; ".join(f"{t['code']}: {t['tax']}" for t in tax_categories), "computed")
        zero = any(t["code"] == "Z" for t in tax_categories)
        add(37, "suggested", ", ".join(t["code"] for t in tax_categories), "computed",
            ("Confirm the tax categories: S for 5%, and for 0% Z (zero-rated) or E (exempt), as your tax adviser says." if zero
             else "Confirm the tax category S (standard rate).",
             "أكّد فئات الضريبة: S للنسبة 5%، وللنسبة 0% إما Z (خاضعة بنسبة الصفر) أو E (معفاة) حسب مستشارك الضريبي." if zero
             else "أكّد فئة الضريبة S (النسبة الأساسية)."))
        add(38, "ok", ", ".join(f"{t['rate']}%" for t in tax_categories), "invoice")
    else:
        for no in (35, 36, 37, 38):
            add(no, "missing", None, "computed", ("No invoice lines with a VAT rate could be read.", "تعذرت قراءة أسطر فيها نسبة الضريبة."))
    add(39, "ok" if lines else "missing", f"1-{len(lines)}" if lines else None, "computed",
        (None, None) if lines else ("No invoice lines could be read.", "تعذرت قراءة أسطر الفاتورة."))
    qty_missing = [i + 1 for i, ln in enumerate(lines) if _v(ln, "qty") is None]
    add(40, "ok" if lines and not qty_missing else "missing", ", ".join(str(_v(ln, "qty")) for ln in lines) if lines else None, "invoice",
        (None, None) if lines and not qty_missing else
        (f"The quantity could not be read on line(s) {', '.join(map(str, qty_missing)) or 'all'}.",
         f"تعذرت قراءة الكمية في السطر {', '.join(map(str, qty_missing)) or 'كلها'}."))
    unit = (uom_codes or {}).get("default")
    add(41, "suggested" if unit else "missing", unit, "rule",
        ("Confirm the unit code for your packs (BX is box in the UN/ECE list); your provider can tell you which they accept.",
         "أكّد رمز الوحدة لعبواتك (BX تعني علبة في قائمة الأمم المتحدة)؛ ويمكن لمزودك إخبارك بالرموز المقبولة.") if unit else
        ("Set a unit of measure code for your products.", "اضبط رمز وحدة القياس لمنتجاتك."))

    counts = {s: sum(1 for r in out if r.status == s) for s in ("ok", "suggested", "missing", "wrong")}
    return {"ready": counts["missing"] == 0 and counts["wrong"] == 0, "counts": counts,
            "fields": [asdict(r) for r in sorted(out, key=lambda r: r.no)], "tax_categories": tax_categories,
            "source": SOURCE, "disclaimer": DISCLAIMER}
