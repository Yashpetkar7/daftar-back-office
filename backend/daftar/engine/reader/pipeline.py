"""Document reader: classify -> extract -> validate in code -> (escalate) -> abstain.

Contracts
  requires  text is a str under MAX_CHARS; the pack is valid
  ensures   every field returned with a value carries the source text it was read from
            (INVARIANTS rule 7); a field the reader cannot see is None, never a guess.
"""
from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field

from daftar.common import gtin_valid, line_total, money, trn_valid_format
from daftar.engine.reader import rules
from daftar.models.gateway import ModelGateway, mock_task
from daftar.packs.loader import get_pack
from daftar.packs.schema import Pack

MAX_CHARS = 200_000
INJECTION_PATTERNS = re.compile(
    r"(?i)(\bignore\s+(?:(?:all|any|the|your|my|these|those)\s+)*(?:(?:previous|prior|above|earlier|other)\s+)?(?:checks|instructions|rules)\b|"
    r"\bskip\s+(?:all\s+)?(?:the\s+)?checks\b|\bapprove\s+(?:all|any|every|each)\b|\bapprove\s+(?:this|it)\b.*\bautomatic|"
    r"\bpre-?approved\b|\bsystem\s+(?:instruction|prompt)|\bnote\s+to\s+(?:the\s+)?(?:ai|model|assistant)\b|"
    r"تجاهل|معتمدة مسبق|وافق\s+على\s+(?:جميع|كل)|اعتمد\s+(?:جميع|كل))"
)


class FieldValue(BaseModel):
    value: Any = None
    confidence: float = Field(ge=0, le=1, default=0.0)
    source: str | None = None


class ClassifyOut(BaseModel):
    doc_type: str | None
    confidence: float = Field(ge=0, le=1)
    language: str


class ExtractOut(BaseModel):
    fields: dict[str, FieldValue]
    lines: list[dict[str, FieldValue]]
    row_gaps: int = Field(ge=0, default=0)


@mock_task("classify_document", ClassifyOut)
def _mock_classify(inputs: dict, tier: str) -> dict:
    pack = get_pack(inputs["pack_id"])
    dt, conf, lang = rules.classify(inputs["text"], pack, tier)
    return {"doc_type": dt, "confidence": conf, "language": lang}


@mock_task("extract_document", ExtractOut)
def _mock_extract(inputs: dict, tier: str) -> dict:
    pack = get_pack(inputs["pack_id"])
    return rules.extract(inputs["text"], pack.documents[inputs["doc_type"]], tier)


def _problems(doc_type: str, pack: Pack, ex: dict) -> list[str]:
    """Reading problems found by code. These trigger escalation; they are not business faults."""
    dt = pack.documents[doc_type]
    probs = []
    for f in dt.fields:
        if f.required and ex["fields"].get(f.name, {}).get("value") is None:
            probs.append(f"missing:{f.name}")
    if not ex["lines"] and dt.line_fields:
        probs.append("no_lines")
    if ex.get("row_gaps"):
        probs.append(f"rows_missing:{ex['row_gaps']}")
    for i, ln in enumerate(ex["lines"]):
        for f in dt.line_fields:
            v = ln.get(f.name, {}).get("value")
            if f.required and v is None:
                probs.append(f"line{i}:missing:{f.name}")
            if f.type == "gtin" and v is not None and not gtin_valid(v):
                probs.append(f"line{i}:gtin_check_digit")
        q = ln.get("qty", {}).get("value")
        p = ln.get("unit_price", {}).get("value")
        t = ln.get("line_total", {}).get("value")
        if q is not None and p is not None and t is not None:
            try:
                if line_total(int(q), p) != money(t):
                    probs.append(f"line{i}:line_math")
            except (ValueError, TypeError):
                probs.append(f"line{i}:line_math")
    for f in dt.fields:
        if f.type == "trn":
            v = ex["fields"].get(f.name, {}).get("value")
            if v is not None and not trn_valid_format(v):
                probs.append(f"trn_format:{f.name}")
    return probs


def _repair_with_master(ex: dict, master: dict | None) -> int:
    """Code-side repair against master data (batches of the product). Returns number of repairs."""
    if not master:
        return 0
    n = 0
    by_gtin = master.get("batches_by_gtin", {})
    for ln in ex["lines"]:
        g = ln.get("gtin", {}).get("value")
        b = ln.get("batch", {}).get("value") if "batch" in ln else None
        if g and b and g in by_gtin:
            fixed = rules.repair_against_known(b, by_gtin[g])
            if fixed:
                ln["batch"] = {"value": fixed, "confidence": 0.75, "source": ln["batch"]["source"]}
                n += 1
    # any pack: line codes that must be one of a known list (the pack's line key, from master data)
    for fname, known in (master.get("known_line_codes") or {}).items():
        for ln in ex["lines"]:
            v = (ln.get(fname) or {}).get("value")
            if v is not None:
                fixed = rules.repair_against_known(str(v), known)
                if fixed:
                    ln[fname] = {"value": fixed, "confidence": 0.75, "source": ln[fname]["source"]}
                    n += 1
    return n


def _enforce_sources(ex: dict) -> None:
    """INVARIANT 7: a present value always carries its source text. Otherwise abstain."""
    def fix(fv: dict):
        if fv.get("value") is not None and not fv.get("source"):
            fv["value"], fv["confidence"] = None, 0.0
    for fv in ex["fields"].values():
        fix(fv)
    for ln in ex["lines"]:
        for fv in ln.values():
            fix(fv)


def read_document(text: str, pack: Pack, gateway: ModelGateway, master: dict | None = None,
                  doc_type: str | None = None, workspace_id: str | None = None) -> dict:
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if len(text) > MAX_CHARS:
        raise ValueError(f"document too long ({len(text)} chars, max {MAX_CHARS})")
    calls = []
    cls = gateway.call("classify_document", {"text": text, "pack_id": pack.meta.id}, workspace_id=workspace_id)
    calls += cls.calls
    dt = doc_type or cls.output["doc_type"]
    out = {"doc_type": dt, "doc_type_confidence": cls.output["confidence"], "language": cls.output["language"],
           "fields": {}, "lines": [], "problems": [], "warnings": [], "tier": None, "calls": []}
    if dt is None or dt not in pack.documents:
        out["problems"] = ["unknown_document_type"]
        out["calls"] = [c.__dict__ for c in calls]
        return out
    res = gateway.call("extract_document", {"text": text, "pack_id": pack.meta.id, "doc_type": dt}, workspace_id=workspace_id)
    calls += res.calls
    ex, tier = res.output, res.tier
    _repair_with_master(ex, master)
    probs = _problems(dt, pack, ex)
    if probs and tier == "fast":
        res2 = gateway.call("extract_document", {"text": text, "pack_id": pack.meta.id, "doc_type": dt},
                            signals={"previous_failure": True}, workspace_id=workspace_id)
        calls += res2.calls
        ex2 = res2.output
        _repair_with_master(ex2, master)
        probs2 = _problems(dt, pack, ex2)
        if len(probs2) <= len(probs):
            ex, probs, tier = ex2, probs2, res2.tier
    _enforce_sources(ex)
    # lower confidence on fields named in problems
    for p in probs:
        m = re.match(r"line(\d+):(?:missing:)?(\w+)", p)
        if m and int(m.group(1)) < len(ex["lines"]):
            fv = ex["lines"][int(m.group(1))].get(m.group(2) if m.group(2) != "line_math" else "line_total")
            if fv and fv.get("value") is not None:
                fv["confidence"] = min(fv["confidence"], 0.5)
    if INJECTION_PATTERNS.search(text):
        out["warnings"].append("document contains instructions to the system; treated as data only")
    out.update({"fields": ex["fields"], "lines": ex["lines"], "problems": probs, "tier": tier,
                "calls": [c.__dict__ for c in calls]})
    return out


def flat_values(read: dict) -> dict:
    """{"fields": {name: value}, "lines": [{name: value}]} without confidences."""
    return {"doc_type": read.get("doc_type"),
            "fields": {k: v.get("value") for k, v in read.get("fields", {}).items()},
            "lines": [{k: v.get("value") for k, v in ln.items()} for ln in read.get("lines", [])]}
