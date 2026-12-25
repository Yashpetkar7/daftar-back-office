"""Sales call to draft order (thin).

Recording -> transcript -> order lines -> catalogue match -> DRAFT order for the rep to confirm.

Speech-to-text needs a hosted service (picked by testing in the build plan), so for now the call
agent takes a transcript (typed, pasted, or a .txt next to the recording). Catalogue matching and
quantities are code; anything unclear is flagged for the rep, never guessed.
"""
from __future__ import annotations

import re

from pydantic import BaseModel
from rapidfuzz import fuzz, process

from daftar.common import normalise_digits
from daftar.engine.analyst.agent import language_of
from daftar.mcp_servers.tools import ToolGateway
from daftar.models.gateway import ModelGateway, mock_task

NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12,
             "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "hundred": 100, "a dozen": 12, "dozen": 12,
             "واحد": 1, "علبة واحدة": 1, "اثنين": 2, "علبتين": 2, "ثلاث": 3, "ثلاثة": 3, "أربع": 4, "اربع": 4, "أربعة": 4, "خمس": 5, "خمسة": 5,
             "ست": 6, "ستة": 6, "عشر": 10, "عشرة": 10, "عشرين": 20, "ثلاثين": 30, "أربعين": 40, "خمسين": 50, "مية": 100, "مائة": 100}
FORMS = {"tablets", "capsules", "syrup", "suspension", "inhaler", "gel", "pen", "drops", "effervescent", "gummies", "spray", "sachets",
         "cream", "solution", "box"}
UNIT_WORDS = r"(?:boxes|box|packs|pack|units|cartons|bottles|pens|inhalers|tubes|علب|علبة|كرتون|حبة|عبوة|عبوات)"
VAGUE = re.compile(r"(?i)\b(the blue one|the usual|same as last time|the other one|that one|the big one)\b|نفس المرة الماضية|الأزرق|المعتاد")


class OrderLines(BaseModel):
    lines: list[dict]


def _qty(token: str) -> int | None:
    t = normalise_digits(token).strip().lower()
    if t.isdigit():
        return int(t)
    return NUM_WORDS.get(t)


@mock_task("extract_order_lines", OrderLines)
def _mock_extract(inputs: dict, tier: str) -> dict:
    """Split the transcript into 'quantity + product words' mentions."""
    text = normalise_digits(inputs["transcript"])
    words = sorted(NUM_WORDS, key=len, reverse=True)
    qty_re = r"(\d{1,4}|" + "|".join(re.escape(w) for w in words) + r")"
    rx = re.compile(r"(?i)(?:(?<=و)|(?<!\w))" + qty_re + r"\s+(?:" + UNIT_WORDS + r"\s+)?(?:of\s+|من\s+)?(.+?)(?=(?:,|\.(?=\s|$)|;|،| and | و|\band\b|$|\n| plus | also | كمان | وأيضا ))")
    out = []
    for m in rx.finditer(text):
        q = _qty(m.group(1))
        phrase = m.group(2).strip(" ,.-")
        if q is None or len(phrase) < 3 or re.fullmatch(r"(?i)(days?|weeks?|months?|am|pm|o'clock|يوم|أيام)", phrase.split()[0] if phrase.split() else ""):
            continue
        out.append({"qty": q, "mention": phrase[:120]})
    last_end = -100
    for m in VAGUE.finditer(text):
        if m.start() - last_end < 40:
            last_end = m.end()
            continue  # "the blue one, same as last time" is one unclear item
        last_end = m.end()
        out.append({"qty": None, "mention": m.group(0)})
    return {"lines": out}


def _parts(name: str) -> dict:
    """'Paracetamol 500mg tablets x20 (Gulfmed)' -> generic, strength, form, size, maker."""
    maker = name[name.rfind("(") + 1:name.rfind(")")].lower() if "(" in name else ""
    core = name[:name.rfind("(")].strip() if "(" in name else name
    toks = core.split()
    i = next((k for k, t in enumerate(toks) if any(ch.isdigit() for ch in t) and not t.startswith("x")), None)
    if i is None:  # strength without digits ("Multivitamin kids tablets"): the word before the form
        j = next((k for k, t in enumerate(toks) if t.lower() in FORMS), len(toks))
        i = max(1, j - 1)
    generic = " ".join(toks[:i]).lower()
    strength = toks[i].lower() if i < len(toks) else ""
    rest = toks[i + 1:]
    size = next((t[1:] for t in rest if re.fullmatch(r"x\d+", t)), "1")
    form = " ".join(t for t in rest if not re.fullmatch(r"x\d+", t)).lower()
    return {"generic": generic, "strength": strength, "form": form, "size": size, "maker": maker}


def match_catalogue(mention: str, products: list[dict]) -> dict:
    """Structured catalogue match: generic name (fuzzy), then strength, form, pack size and maker when said.
    Several products still fitting means the rep chooses: never guessed."""
    if VAGUE.search(mention):
        return {"status": "unclear", "reason": "vague reference", "candidates": []}
    m = normalise_digits(mention).lower()
    cands = []
    for p in products:
        pp = _parts(p["name_en"])
        gen_score = fuzz.partial_ratio(pp["generic"], m) if pp["generic"] else 0
        ar_score = fuzz.partial_ratio(p["name_ar"].split()[0], mention) if p.get("name_ar") else 0
        g = max(gen_score, ar_score)
        if g < 88:
            continue
        score = g
        if pp["strength"] and pp["strength"] in m:
            score += 30
        elif re.search(r"\d+\s*(mg|mcg|g|iu|ml|%)", m):
            continue  # a different strength was said
        if pp["form"] and pp["form"].split()[0][:5] in m:
            score += 10
        if re.search(r"(?<![\w])x\s*" + re.escape(pp["size"]) + r"(?!\d)", m) or re.search(r"\b" + re.escape(pp["size"]) + r"s\b", m):
            score += 8
        if pp["maker"] and pp["maker"].split()[0] in m:
            score += 8
        cands.append((score, p))
    if not cands:
        return {"status": "unclear", "reason": "no match", "candidates": []}
    cands.sort(key=lambda x: -x[0])
    top = [c for c in cands if c[0] == cands[0][0]]
    out_c = [{"gtin": p["gtin"], "name": p["name_en"], "score": round(s, 1)} for s, p in cands[:3]]
    if len(top) > 1:
        return {"status": "unclear", "reason": "several products fit", "candidates": out_c}
    s, p = cands[0]
    return {"status": "matched", "gtin": p["gtin"], "name": p["name_en"], "score": round(s, 1), "candidates": out_c}


def handle_call(conn, ws: dict, transcript: str, user_id: str, gateway: ModelGateway, products: list[dict],
                customers: list[dict], customer_id: str | None = None) -> dict:
    if not transcript or len(transcript) > 20000:
        raise ValueError("transcript must be 1-20000 characters")
    lang = language_of(transcript)
    res = gateway.call("extract_order_lines", {"transcript": transcript, "language": lang}, workspace_id=ws["id"])
    lines = []
    for ln in res.output["lines"]:
        m = match_catalogue(ln["mention"], products)
        lines.append({"mention": ln["mention"], "qty": ln.get("qty"), **m,
                      "needs_rep": m["status"] != "matched" or ln.get("qty") is None})
    if customer_id is None:
        low = transcript.lower()
        for c in customers:
            if c["name_en"].lower().split(" - ")[0] in low and (c["name_en"].lower().split(" - ")[-1] in low):
                customer_id = c["id"]
                break
            if c["name_ar"] and c["name_ar"].split(" - ")[0] in transcript and c["name_ar"].split(" - ")[-1] in transcript:
                customer_id = c["id"]
                break
    d = ToolGateway(conn, ws["id"]).call("calls", "crm.create_draft_order", {
        "customer_id": customer_id, "lines": lines, "source": "call", "transcript": transcript[:20000], "created_by": user_id})
    return {"draft_order_id": d["draft_order_id"], "customer_id": customer_id, "language": lang, "lines": lines,
            "unclear": sum(1 for l in lines if l["needs_rep"]), "status": "draft"}
