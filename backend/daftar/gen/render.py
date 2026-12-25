"""Render labelled documents as text in many layouts, languages and scan-noise levels.

Six layout families. The first four are used while building (dev set); the last two are held out
for the locked test set, so the reader is scored on layouts it never saw:

  dev:    en_classic, en_compact, bilingual, ar_only
  locked: en_form, ar_rtl

The generator's label vocabulary is its own (it includes some labels the pack does not list), so
the locked set also tests labels the reader was never told about.
"""
from __future__ import annotations

import random
from datetime import date
from decimal import Decimal

from daftar.common import AR_MONTH_NAMES, to_arabic_digits
from daftar.gen.synth import SELLER, Master, OrderSet

DEV_LAYOUTS = ["en_classic", "en_compact", "bilingual", "ar_only"]
LOCKED_LAYOUTS = ["en_form", "ar_rtl"]
LAYOUT_LANG = {"en_classic": "en", "en_compact": "en", "en_form": "en", "bilingual": "bilingual", "ar_only": "ar", "ar_rtl": "ar"}
NOISE_LEVELS = ["clean", "scan", "phone"]

TITLES = {
    "purchase_order": (["PURCHASE ORDER", "Purchase Order", "LOCAL PURCHASE ORDER"], ["أمر شراء", "طلب شراء"]),
    "delivery_note": (["DELIVERY NOTE", "Delivery Note", "DELIVERY ORDER"], ["إشعار تسليم", "مذكرة تسليم"]),
    "tax_invoice": (["TAX INVOICE", "Tax Invoice"], ["فاتورة ضريبية"]),
}
# field -> (english labels, arabic labels); the last english label of some fields is NOT in the pack
LABELS = {
    "po_number": (["PO No", "PO Number", "Purchase Order No", "P.O. No", "LPO Ref"], ["رقم أمر الشراء", "رقم الطلب"]),
    "customer_name": (["Customer", "Customer Name", "Buyer"], ["العميل", "اسم العميل"]),
    "customer_trn": (["Customer TRN", "Buyer TRN"], ["الرقم الضريبي للعميل"]),
    "order_date": (["Order Date", "PO Date", "Date"], ["تاريخ الطلب", "التاريخ"]),
    "dn_number": (["Delivery Note No", "DN No", "DN Number", "Delivery Ref"], ["رقم إشعار التسليم", "رقم مذكرة التسليم"]),
    "delivery_date": (["Delivery Date", "Delivered On", "Dispatch Date"], ["تاريخ التسليم"]),
    "invoice_number": (["Invoice No", "Invoice Number", "Tax Invoice No", "Inv No", "Document No"], ["رقم الفاتورة"]),
    "seller_trn": (["Seller TRN", "Supplier TRN", "Our TRN"], ["الرقم الضريبي للمورد"]),
    "buyer_trn": (["Buyer TRN", "Customer TRN", "Recipient TRN"], ["الرقم الضريبي للعميل"]),
    "invoice_date": (["Invoice Date", "Date of Issue", "Date"], ["تاريخ الفاتورة", "تاريخ الإصدار"]),
    "due_date": (["Due Date", "Payment Due"], ["تاريخ الاستحقاق"]),
    "subtotal": (["Subtotal", "Total excl. VAT", "Taxable Amount"], ["المجموع قبل الضريبة", "المبلغ الخاضع للضريبة"]),
    "vat_total": (["VAT Amount", "Total VAT", "VAT"], ["ضريبة القيمة المضافة", "مبلغ الضريبة"]),
    "total_with_vat": (["Total incl. VAT", "Grand Total", "Amount Due"], ["الإجمالي شامل الضريبة", "المبلغ المستحق"]),
}
DN_CUSTOMER = (["Deliver To", "Ship To", "Consignee"], ["التسليم إلى", "المستلم"])
INV_CUSTOMER = (["Bill To", "Customer", "Sold To"], ["فاتورة إلى", "العميل"])
COLS = {
    "no": (["#", "No", "S.No"], ["م", "رقم"]),
    "gtin": (["GTIN", "Barcode", "EAN"], ["الباركود", "الرقم العالمي"]),
    "description": (["Description", "Item", "Product"], ["الصنف", "الوصف"]),
    "batch": (["Batch", "Lot", "Batch No"], ["التشغيلة", "رقم التشغيلة"]),
    "expiry": (["Expiry", "Exp Date", "Expiry Date"], ["تاريخ الانتهاء"]),
    "qty": (["Qty", "Quantity"], ["الكمية"]),
    "qty_delivered": (["Qty Delivered", "Qty", "Delivered"], ["الكمية المسلمة", "الكمية"]),
    "unit_price": (["Unit Price", "Price", "Rate"], ["سعر الوحدة", "السعر"]),
    "vat_rate": (["VAT %", "VAT Rate"], ["نسبة الضريبة"]),
    "line_total": (["Amount", "Line Total"], ["المبلغ"]),
}
TABLE_COLS = {
    "purchase_order": ["no", "gtin", "description", "qty", "unit_price"],
    "delivery_note": ["no", "gtin", "description", "batch", "expiry", "qty_delivered"],
    "tax_invoice": ["no", "gtin", "description", "batch", "qty", "unit_price", "vat_rate", "line_total"],
}
HEADER_FIELDS = {
    "purchase_order": ["po_number", "order_date", "customer_name", "customer_trn"],
    "delivery_note": ["dn_number", "delivery_date", "po_number", "customer_name"],
    "tax_invoice": ["invoice_number", "invoice_date", "due_date", "po_number", "customer_name", "buyer_trn", "seller_trn"],
}
TOTAL_FIELDS = ["subtotal", "vat_total", "total_with_vat"]


class Renderer:
    def __init__(self, rng: random.Random, master: Master, layout: str, noise: str):
        self.rng, self.m, self.layout, self.noise = rng, master, layout, noise
        self.lang = LAYOUT_LANG[layout]
        self.ar_digits = self.lang == "ar" and rng.random() < 0.5
        self.date_style = rng.choice(["iso", "dmy", "d_mon_y"]) if self.lang != "ar" else rng.choice(["dmy", "ar_month", "iso"])
        self.money_style = rng.choice(["plain", "comma", "aed"])
        self.locked = layout in LOCKED_LAYOUTS

    # ---------- value formatting ----------
    def num(self, s: str) -> str:
        return to_arabic_digits(s) if self.ar_digits else s

    def fdate(self, iso: str) -> str:
        d = date.fromisoformat(iso)
        st = self.date_style
        if st == "iso":
            s = d.isoformat()
        elif st == "dmy":
            s = d.strftime("%d/%m/%Y")
        elif st == "d_mon_y":
            s = d.strftime("%d-%b-%Y")
        else:
            s = f"{d.day} {AR_MONTH_NAMES[d.month]} {d.year}"
        return self.num(s)

    def fmoney(self, v: str) -> str:
        d = Decimal(v)
        if self.money_style == "comma":
            s = f"{d:,.2f}"
        elif self.money_style == "aed":
            s = f"AED {d:,.2f}" if self.lang != "ar" else f"{d:,.2f} درهم"
        else:
            s = f"{d:.2f}"
        return self.num(s)

    def fval(self, field: str, v) -> str:
        if v is None:
            return ""
        if field in ("order_date", "delivery_date", "invoice_date", "due_date", "expiry"):
            return self.fdate(v)
        if field in ("subtotal", "vat_total", "total_with_vat", "unit_price", "line_total"):
            return self.fmoney(v)
        if field == "vat_rate":
            return self.num(f"{v}%")
        if field in ("qty", "qty_delivered", "no"):
            return self.num(str(v))
        if field in ("gtin", "buyer_trn", "seller_trn", "customer_trn"):
            return self.num(str(v))
        return str(v)

    def label(self, pair: tuple[list[str], list[str]]) -> str:
        en, ar = pair
        if not self.locked:
            en = [x for x in en if x not in ("LPO Ref", "Delivery Ref", "Document No")]
        en_l, ar_l = self.rng.choice(en), self.rng.choice(ar)
        if self.lang == "en":
            return en_l
        if self.lang == "ar":
            return ar_l
        return f"{en_l} / {ar_l}"

    # ---------- document ----------
    def render(self, doc: dict, os_: OrderSet) -> tuple[str, dict]:
        """Return (text, truth) where truth is what a perfect reader would extract from this text."""
        dt = doc["doc_type"]
        f = dict(doc["fields"])
        ar_names = self.lang == "ar"
        cust = os_.customer
        if "customer_name" in f and f["customer_name"]:
            f["customer_name"] = cust["name_ar"] if ar_names else cust["name_en"]
        lines = []
        for ln in doc["lines"]:
            l2 = dict(ln)
            if ar_names:
                l2["description"] = self.m.product(ln["gtin"])["name_ar"]
            lines.append(l2)
        truth = {"doc_type": dt, "fields": {k: f.get(k) for k in HEADER_FIELDS[dt] + (TOTAL_FIELDS if dt == "tax_invoice" else [])},
                 "lines": [{k: l.get(k) for k in TABLE_COLS[dt] if k != "no"} for l in lines]}
        out: list[str] = []
        title_en, title_ar = TITLES[dt]
        t = self.rng.choice(title_en) if self.lang == "en" else self.rng.choice(title_ar) if self.lang == "ar" else f"{self.rng.choice(title_en)} / {self.rng.choice(title_ar)}"
        if dt == "purchase_order":
            out += [cust["name_ar"] if ar_names else cust["name_en"], t, ""]
        else:
            out += [SELLER["name_ar"] if ar_names else SELLER["name_en"], SELLER["address"] if not ar_names else "مجمع دبي للاستثمار، دبي", t, ""]
        hdr = []
        for k in HEADER_FIELDS[dt]:
            v = f.get(k)
            if v is None:
                continue  # field absent on the document
            pair = LABELS[k]
            if k == "customer_name":
                pair = DN_CUSTOMER if dt == "delivery_note" else INV_CUSTOMER if dt == "tax_invoice" else LABELS[k]
            hdr.append((self.label(pair), self.fval(k, v)))
        out += self.header_block(hdr)
        out.append("")
        out += self.table(dt, lines)
        if dt == "tax_invoice":
            out.append("")
            out += self.header_block([(self.label(LABELS[k]), self.fval(k, f[k])) for k in TOTAL_FIELDS], totals=True)
            if doc.get("note"):
                out += ["", ("Notes: " if self.lang != "ar" else "ملاحظات: ") + doc["note"]]
        if dt == "delivery_note":
            out += ["", "Received by: ____________" if self.lang != "ar" else "استلمه: ____________"]
        text = "\n".join(out)
        return self.add_noise(text), truth

    def header_block(self, pairs: list[tuple[str, str]], totals: bool = False) -> list[str]:
        L = self.layout
        if L == "en_compact" and not totals:
            rows = []
            for i in range(0, len(pairs), 2):
                chunk = [f"{a}: {b}" for a, b in pairs[i:i + 2]]
                rows.append("      ".join(chunk))
            return rows
        if L == "en_form":
            rows = []
            for a, b in pairs:
                rows += [a, b]
            return rows
        if L == "ar_rtl":
            return [f"{b} :{a}" for a, b in pairs]
        return [f"{a}: {b}" for a, b in pairs]

    def table(self, dt: str, lines: list[dict]) -> list[str]:
        cols = TABLE_COLS[dt]
        heads = [self.label(COLS[c]) for c in cols]
        rows = [[self.fval(c, (i + 1) if c == "no" else l.get(c)) for c in cols] for i, l in enumerate(lines)]
        L = self.layout
        if L == "en_form":
            out = []
            for i, l in enumerate(lines):
                kv = [f"{self.label(COLS[c])}: {self.fval(c, l.get(c))}" for c in cols if c not in ("no", "description")]
                out.append(f"{i + 1}) {l.get('description')}")
                out.append("   " + "  ".join(kv))
            return out
        if L == "ar_rtl":
            heads, rows = heads[::-1], [r[::-1] for r in rows]
        if L == "en_compact":
            widths = [max(len(h), *(len(r[j]) for r in rows)) for j, h in enumerate(heads)]
            fmt = lambda r: "  ".join(x.ljust(widths[j]) for j, x in enumerate(r)).rstrip()
            return [fmt(heads), "-" * (sum(widths) + 2 * (len(widths) - 1)), *[fmt(r) for r in rows]]
        sep = "|" + "|".join("---" for _ in heads) + "|"
        return ["| " + " | ".join(heads) + " |", sep, *["| " + " | ".join(r) + " |" for r in rows]]

    # ---------- scan noise ----------
    CONF = {"0": "O", "O": "0", "1": "l", "l": "1", "5": "S", "S": "5", "8": "B", "B": "8"}

    def add_noise(self, text: str) -> str:
        if self.noise == "clean":
            return text
        p = 0.006 if self.noise == "scan" else 0.018
        drop = 0.0 if self.noise == "scan" else 0.02
        out_lines = []
        for line in text.split("\n"):
            if line.strip() and self.rng.random() < drop:
                continue  # a line lost to a fold or glare
            chars = []
            for ch in line:
                r = self.rng.random()
                if ch in self.CONF and r < p:
                    chars.append(self.CONF[ch])
                elif ch == " " and r < p:
                    chars.append("  ")
                else:
                    chars.append(ch)
            out_lines.append("".join(chars))
        return "\n".join(out_lines)


def render_set(rng: random.Random, m: Master, s: OrderSet, layouts: list[str], noise_weights=(60, 25, 15)) -> list[dict]:
    out = []
    for d in s.docs():
        layout = rng.choice(layouts)
        noise = rng.choices(NOISE_LEVELS, weights=noise_weights)[0]
        r = Renderer(rng, m, layout, noise)
        text, truth = r.render(d, s)
        out.append({"doc_id": d["doc_id"], "doc_type": d["doc_type"], "layout": layout, "lang": LAYOUT_LANG[layout],
                    "noise": noise, "text": text, "truth": truth, "duplicate_of": d.get("duplicate_of")})
    return out
