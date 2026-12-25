"""python -m daftar.gen  ->  writes all synthetic data under data/generated/ (seeded, repeatable)."""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from daftar.config import DATA_DIR
from daftar.gen.render import DEV_LAYOUTS, LOCKED_LAYOUTS, render_set
from daftar.gen.synth import AS_OF, SELLER, make_eval_sets, make_history, make_master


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
    (out / "README.md").write_text(
        "# Generated data\n\nSynthetic, made by `python -m daftar.gen`. Nothing here is real.\n\n"
        "- master.json: customers, products (GTINs), batches\n- history.json: 6 months of invoices with payments\n"
        "- dev/sets.jsonl: labelled document sets, dev layouts (use while building)\n"
        "- locked/sets.jsonl: unseen layouts; run only at milestones\n- demo_inbox/: documents to upload in the demo\n")
    return counts


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(DATA_DIR / "generated"))
    ap.add_argument("--n", type=int, default=300)
    a = ap.parse_args()
    print(json.dumps(generate(Path(a.out), a.n), indent=1))
