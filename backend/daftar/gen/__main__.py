"""python -m daftar.gen  ->  writes all synthetic data under data/generated/ (seeded, repeatable): pharma at the top, freight in data/generated/freight_forwarder/."""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from daftar.config import DATA_DIR
from daftar.gen.render import DEV_LAYOUTS, LOCKED_LAYOUTS, render_set
from daftar.gen.render import Renderer
from daftar.gen.synth import AS_OF, SELLER, make_eval_sets, make_history, make_master, make_order_set


def set_record(s, docs) -> dict:
    return {"set_id": s.set_id, "customer_id": s.customer["id"], "faults": s.faults, "expected_checks": s.expected_checks,
            "expected_fixes": s.expected_fixes, "flags": s.flags, "docs": docs}


def generate(out: Path, n_eval: int = 300, seed: int = 7) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    m = make_master(seed)
    (out / "master.json").write_text(json.dumps({"as_of": AS_OF.isoformat(), "seller": SELLER, "customers": m.customers,
                                                 "products": m.products, "batches": m.batches}, ensure_ascii=False, indent=1))
    hist = make_history(m)
    (out / "history.json").write_text(json.dumps(hist, ensure_ascii=False))
    counts = {"customers": len(m.customers), "products": len(m.products), "batches": len(m.batches), "history_invoices": len(hist)}
    for split, layouts in (("dev", DEV_LAYOUTS), ("locked", LOCKED_LAYOUTS)):
        rng = random.Random(seed * 31 + (1 if split == "dev" else 2))
        sets = make_eval_sets(m, split, n_eval)
        d = out / split
        d.mkdir(exist_ok=True)
        with (d / "sets.jsonl").open("w", encoding="utf-8") as fh:
            for s in sets:
                fh.write(json.dumps(set_record(s, render_set(rng, m, s, layouts)), ensure_ascii=False) + "\n")
        counts[f"{split}_sets"] = len(sets)
        counts[f"{split}_docs"] = sum(len(s.docs()) for s in sets)
        counts[f"{split}_faulted"] = sum(1 for s in sets if s.faults)
    counts["demo_inbox_docs"] = make_demo_inbox(m, out / "demo_inbox")
    (out / "README.md").write_text(
        "# Generated data\n\nSynthetic, made by `python -m daftar.gen`. Nothing here is real.\n\n"
        "- master.json: customers, products (GTINs), batches\n- history.json: 6 months of invoices with payments\n"
        "- dev/sets.jsonl: labelled document sets, dev layouts (use while building)\n"
        "- locked/sets.jsonl: unseen layouts; run only at milestones\n- demo_inbox/: documents to upload in the demo\n")
    return counts


def make_demo_inbox(m, d: Path, seed: int = 2027) -> int:
    """The 10-minute demo: 20 orders. 15 clean, 5 with one problem each (short delivery, wrong batch,
    near-expiry stock, duplicate invoice, VAT error). Includes Arabic and bilingual documents, office scans,
    one phone photo, and one invoice that tries to instruct the system."""
    from datetime import date
    rng = random.Random(seed)
    d.mkdir(parents=True, exist_ok=True)
    for old in d.glob("*.txt"):
        old.unlink()
    plan = [[]] * 15 + [["short_delivery"], ["wrong_batch"], ["near_expiry"], ["duplicate_invoice"], ["vat_error"]]
    order = list(range(20))
    rng.shuffle(order)
    n = 0
    for k, i in enumerate(order):
        on = date(2026, 12, 14) + __import__("datetime").timedelta(days=rng.randint(0, 6))
        s = make_order_set(rng, m, 900 + k, on, "X", faults=plan[i], split=False, injection=(k == 3), drop_po_on_invoice=False)
        for j, doc in enumerate(s.docs()):
            layout = "ar_only" if (doc["doc_type"] == "tax_invoice" and k in (1, 6)) else ("bilingual" if k % 4 == 2 else rng.choice(["en_classic", "en_compact"]))
            noise = "phone" if (k == 5 and doc["doc_type"] == "delivery_note") else ("scan" if k % 5 == 4 else "clean")
            text, _ = Renderer(rng, m, layout, noise).render(doc, s)
            kind = {"purchase_order": "PO", "delivery_note": "DN", "tax_invoice": "INV"}[doc["doc_type"]]
            (d / f"{k + 1:02d}_{kind}{'_dup' if doc.get('duplicate_of') else ''}_{s.set_id}.txt").write_text(text, encoding="utf-8")
            n += 1
    return n


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(DATA_DIR / "generated"))
    ap.add_argument("--n", type=int, default=300)
    a = ap.parse_args()
    out = Path(a.out)
    counts = generate(out, a.n)
    from daftar.gen import freight  # every other pack's data goes in a folder of its own
    counts["freight_forwarder"] = freight.generate(out / freight.PACK_ID)
    print(json.dumps(counts, indent=1))
