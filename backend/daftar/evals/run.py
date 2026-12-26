"""python -m daftar.evals.run --split dev   (or --split locked, at milestones only)

Runs every module's eval and writes a dated scorecard (JSON + Markdown) to evals/results/.
With --gate, exits non-zero if a dev score dropped more than 2 points from the last dev scorecard.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from daftar.config import DATA_DIR, EVALS_DIR
from daftar.engine.reader.pipeline import read_document  # noqa: F401  (registers stand-in tasks)
from daftar.evals import agents_eval, matcher_eval, reader_eval
from daftar.packs.loader import get_pack

G = DATA_DIR / "generated"


def _commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=EVALS_DIR.parent, text=True).strip()
    except Exception:
        return "unknown"


def headline(r: dict) -> dict:
    rd, mt = r.get("reader", {}), r.get("matcher", {})
    g = rd.get("groups", {})
    return {
        "reader_f1_clean_en": g.get("clean_en", {}).get("f1"),
        "reader_f1_ar_bilingual": g.get("lang:ar_bilingual", {}).get("f1"),
        "reader_f1_phone": g.get("noise:phone", {}).get("f1"),
        "reader_exact_key_fields": rd.get("overall", {}).get("key_exact"),
        "reader_made_up_absent": rd.get("overall", {}).get("made_up_absent"),
        "matcher_recall": mt.get("recall"),
        "matcher_precision": mt.get("precision"),
        "matcher_fix_correct": mt.get("fix_correct"),
        "matcher_writes_without_approval": mt.get("writes_without_approval"),
        "analyst_exec_accuracy": r.get("analyst", {}).get("execution_accuracy"),
        "analyst_refusals": r.get("analyst", {}).get("refusals"),
        "support_accuracy": r.get("support", {}).get("accuracy"),
        "calls_line_accuracy": r.get("calls", {}).get("line_accuracy"),
    }


PACK_MODULES = {"pharma_distributor": "reader,matcher,analyst,support,calls", "freight_forwarder": "reader,matcher"}


def run(split: str, modules: list[str], pack_id: str = "pharma_distributor") -> dict:
    pack = get_pack(pack_id)
    g = G if pack_id == "pharma_distributor" else G / pack_id
    sets = g / split / "sets.jsonl"
    m = json.loads((g / "master.json").read_text(encoding="utf-8"))
    hint: dict = {"batches_by_gtin": {}}
    for b in m["batches"]:
        hint["batches_by_gtin"].setdefault(b["gtin"], []).append(b["batch"])
    from daftar.gen import fault_checks as _fc
    fault_checks = _fc(pack_id)
    anchor_key = pack.doc_for_alias(pack.matching.anchor).field(pack.matching.line_key)
    if anchor_key is not None and anchor_key.type == "code" and m["products"]:  # same hint the app gives the reader
        hint["known_line_codes"] = {pack.matching.line_key: sorted(p["gtin"] for p in m["products"])}
    out: dict = {"split": split, "commit": _commit(), "pack": f"{pack.meta.id}@{pack.meta.version}", "model_backend": "mock",
                 "ran_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if "reader" in modules:
        out["reader"] = reader_eval.run(sets, pack, hint)
    if "matcher" in modules:
        out["matcher"] = matcher_eval.run(sets, g, pack_id=pack_id, fault_checks=fault_checks)
    if "analyst" in modules:
        out["analyst"] = agents_eval.analyst(split, G)
    if "support" in modules:
        out["support"] = agents_eval.support(split, G, sets)
    if "calls" in modules:
        out["calls"] = agents_eval.calls(split, G)
    out["headline"] = headline(out)
    out["targets"] = dict(pack.evals.targets)
    return out


def markdown(r: dict) -> str:
    t = r["targets"]
    rows = []
    for k, v in r["headline"].items():
        target = t.get(k)
        if v is None and target is None:
            continue  # a module this pack has no eval for
        rows.append(f"| {k} | {v} | {target if target is not None else ''} |")
    return (f"# Scorecard: {r['split']} set\n\ncommit `{r['commit']}`, pack `{r['pack']}`, model backend `{r['model_backend']}` "
            f"(free rule-based stand-in), run {r['ran_at']}\n\n| metric | score | target (for the hosted model) |\n|---|---|---|\n"
            + "\n".join(rows) + "\n\nTargets in the pack are for the finished system with the hosted model; these scores are the stand-in baseline.\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="dev", choices=["dev", "locked"])
    ap.add_argument("--pack", default="pharma_distributor", choices=sorted(PACK_MODULES))
    ap.add_argument("--modules", default=None, help="default: every module the pack has an eval for")
    ap.add_argument("--gate", action="store_true")
    a = ap.parse_args(argv)
    r = run(a.split, (a.modules or PACK_MODULES[a.pack]).split(","), a.pack)
    res_dir = EVALS_DIR / "results"
    res_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    tag = a.split if a.pack == "pharma_distributor" else f"{a.pack}_{a.split}"  # pharma keeps its original file names
    prev = sorted(p for p in res_dir.glob(f"*_{tag}.json") if a.pack != "pharma_distributor" or "_freight" not in p.name)
    (res_dir / f"{stamp}_{tag}.json").write_text(json.dumps(r, indent=1, ensure_ascii=False))
    (res_dir / f"{stamp}_{tag}.md").write_text(markdown(r))
    print(markdown(r))
    if a.gate and prev:
        old = json.loads(prev[-1].read_text())["headline"]
        drops = [k for k, v in r["headline"].items() if isinstance(v, float) and isinstance(old.get(k), float) and old[k] - v > 0.02]
        if drops:
            print("GATE FAILED, scores dropped more than 2 points:", drops)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
