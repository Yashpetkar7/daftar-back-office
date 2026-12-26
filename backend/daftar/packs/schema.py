"""Business pack schema.

A business pack is one YAML file that holds everything business-specific.
The engine holds no business word, field or rule in code: it reads them from here.

The Pydantic models below are the single source of truth. `python -m daftar.packs.export_schema`
writes the matching JSON Schema to packs/pack.schema.json for editors and CI.
"""
from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Lang = Literal["en", "ar"]
I18n = dict[str, str]  # {"en": "...", "ar": "..."}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Meta(Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,40}$")
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    name: I18n
    description: I18n = {}
    currency: str = "AED"
    order: int = 100  # where the pack sits in the sign-up list (lower first)


class OnboardingQuestion(Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    ask: I18n
    type: Literal["choice", "int", "bool", "text", "multi"]
    options: list[Any] | None = None
    default: Any = None
    help: I18n = {}

    @model_validator(mode="after")
    def _options(self) -> "OnboardingQuestion":
        if self.type in ("choice", "multi") and not self.options:
            raise ValueError(f"question {self.id}: choice/multi needs options")
        if self.type == "choice" and self.default is not None and self.default not in (self.options or []):
            raise ValueError(f"question {self.id}: default {self.default!r} not in options")
        return self


FieldType = Literal["string", "code", "date", "money", "number", "int", "trn", "gtin", "batch", "percent"]


class FieldSpec(Strict):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    type: FieldType = "string"
    required: bool = False
    label: I18n = {}
    synonyms: list[str] = []  # labels seen on real documents, any language (extraction hints)


class DocumentType(Strict):
    name: I18n
    keywords: list[str]  # classification hints, any language
    fields: list[FieldSpec]
    line_fields: list[FieldSpec] = []

    def field(self, name: str) -> FieldSpec | None:
        for f in self.fields + self.line_fields:
            if f.name == name:
                return f
        return None


class EntitySpec(Strict):
    key: str
    columns: list[str]
    label: I18n = {}


CheckTypeName = Literal[
    "equals",
    "within_tolerance",
    "date_after",
    "in_master_data",
    "sum_matches",
    "not_duplicate",
    "gs1_checksum",
    "trn_format",
    "line_present",
    "lines_vs_field",
    "period_days",
]


class Check(Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    type: CheckTypeName
    severity: Literal["block", "warn"]
    label: I18n = {}
    left: str | None = None
    right: str | None = None
    field: str | None = None
    op: Literal["abs", "le", "ge"] = "abs"
    tol: float | None = None
    tol_pct: float | None = None
    min_months: int | str | None = None
    ref: str | None = None  # date field the min_months is counted from
    table: str | None = None
    column: str | None = None
    keys: list[str] | None = None
    doc: str | None = None  # alias the check is about (sum_matches, not_duplicate)
    where: dict[str, list[str]] | None = None  # only lines whose field holds one of these values (lines_vs_field, period_days)
    start: str | None = None  # period_days: header date the period starts on (counted as day 1)
    end: str | None = None  # period_days: header date the period ends on (counted)
    free: str | int | None = None  # period_days: days not charged: a header field, a number, or "{onboarding_question}"
    per: str | None = None  # period_days: header number the allowed days are multiplied by (e.g. units on hire)
    fixes: list[str] = []  # action ids that can fix a failure, in order of preference


class FuzzyLink(Strict):
    date_window_days: int = 10
    min_line_overlap: float = 0.6


class BilledRole(Strict):
    """Where the billed money is: the document a person pays or gets paid on, and its line fields."""
    alias: str
    qty: str
    price: str
    vat_rate: str | None = None


class AgreedRole(Strict):
    """The document with the agreed price (an order, a quote)."""
    alias: str
    price: str


class ReceivedRole(Strict):
    """The document that proves what was received, and the optional lot and expiry fields on its lines."""
    alias: str
    qty: str
    lot: str | None = None
    expiry: str | None = None


class Roles(Strict):
    """Which aliases and fields carry money facts, so the engine can compute credits for any pack."""
    billed: BilledRole
    agreed: AgreedRole | None = None
    received: ReceivedRole | None = None


class Matching(Strict):
    aliases: dict[str, str]  # short name used in checks -> document type id
    anchor: str  # alias of the document the set hangs on
    set: list[str]  # aliases that make a complete set
    link_by: str  # header field shared by every document in a set
    line_key: str = "gtin"
    line_name: str = "description"
    fuzzy: FuzzyLink = FuzzyLink()
    roles: Roles
    checks: list[Check]


class Action(Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    tool: str = Field(pattern=r"^[a-z]+\.[a-z_]+$")
    approval: str  # approval level, a key of `approval_levels`
    max_auto_amount_aed: float = 0.0
    label: I18n = {}
    # what the action does to money: credit (gives back a computed amount), correct (a corrected document),
    # void (cancels a duplicate), return (goods go back), other. The engine picks fixes by kind, never by id.
    kind: Literal["credit", "correct", "void", "return", "other"] = "other"
    lead: I18n = {}  # how a fix card opens, e.g. "Credit AED {amount} to the customer."


class TicketType(Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    label: I18n
    keywords: list[str]
    evidence: list[str]  # aliases
    resolutions: list[str]  # action ids
    checks: list[str] = []  # matcher checks that confirm this complaint
    reply: I18n = {}


class ViewSpec(Strict):
    name: str = Field(pattern=r"^v_[a-z0-9_]+$")
    description: I18n
    columns: dict[str, str]


class Kpi(Strict):
    id: str
    label: I18n
    sql: str
    format: Literal["aed", "days", "percent", "count"] = "aed"


class Analytics(Strict):
    views: list[ViewSpec]
    kpis: list[Kpi]
    glossary: dict[str, list[str]] = {}  # word -> synonyms, any language


class MenuItem(Strict):
    id: str
    label: I18n
    icon: str = "circle"


class UI(Strict):
    labels: dict[str, I18n]
    menu: list[MenuItem]
    accent: str = "#087F94"
    banner: I18n = {}
    samples: list[str] = []  # example questions for "Ask Daftar", any language
    demo_note: I18n = {}  # what the demo data holds, shown before a workspace is created


class Evals(Strict):
    targets: dict[str, float] = {}


class EInvoice(Strict):
    """Which document is the tax invoice for the UAE e-invoice readiness check, and the pack's usual unit code."""
    document: str
    unit_code: str | None = None  # UN/ECE Recommendation 20 code, e.g. BX for box; a person confirms it


class Pack(Strict):
    meta: Meta
    onboarding: list[OnboardingQuestion]
    roles: list[str]
    approval_levels: dict[str, list[str]]  # level -> roles that may approve at that level
    documents: dict[str, DocumentType]
    entities: dict[str, EntitySpec]
    matching: Matching
    actions: list[Action]
    tickets: list[TicketType]
    analytics: Analytics
    ui: UI
    evals: Evals = Evals()
    einvoice: EInvoice | None = None

    # ---------- helpers ----------
    def action(self, action_id: str) -> Action:
        for a in self.actions:
            if a.id == action_id:
                return a
        raise KeyError(action_id)

    def ticket(self, ticket_id: str) -> TicketType:
        for t in self.tickets:
            if t.id == ticket_id:
                return t
        raise KeyError(ticket_id)

    def check(self, check_id: str) -> Check:
        for c in self.matching.checks:
            if c.id == check_id:
                return c
        raise KeyError(check_id)

    def doc_for_alias(self, alias: str) -> DocumentType:
        return self.documents[self.matching.aliases[alias]]

    def alias_for_doc(self, doc_type: str) -> str | None:
        for a, d in self.matching.aliases.items():
            if d == doc_type:
                return a
        return None

    def label(self, key: str, lang: str = "en") -> str:
        lab = self.ui.labels.get(key, {})
        return lab.get(lang) or lab.get("en") or key

    # ---------- cross-reference validation ----------
    @model_validator(mode="after")
    def _cross_refs(self) -> "Pack":
        errs: list[str] = []
        m = self.matching
        if self.einvoice and self.einvoice.document not in self.documents:
            errs.append(f"einvoice.document: unknown document type {self.einvoice.document!r}")
        for alias, doc in m.aliases.items():
            if doc not in self.documents:
                errs.append(f"matching.aliases.{alias}: unknown document type {doc!r}")
        for a in [m.anchor, *m.set]:
            if a not in m.aliases:
                errs.append(f"matching: alias {a!r} not in aliases")
        if m.anchor not in m.set:
            errs.append("matching.anchor must be part of matching.set")
        for alias in m.set:
            if alias in m.aliases and m.aliases[alias] in self.documents:
                if self.documents[m.aliases[alias]].field(m.link_by) is None:
                    errs.append(f"matching.link_by {m.link_by!r} missing on document {m.aliases[alias]!r}")
        action_ids = {a.id for a in self.actions}
        q_ids = {q.id for q in self.onboarding}
        seen = set()
        for c in m.checks:
            if c.id in seen:
                errs.append(f"duplicate check id {c.id}")
            seen.add(c.id)
            frees = [c.free] if isinstance(c.free, str) and not c.free.startswith("{") else []
            for ref in (c.left, c.right, c.field, c.ref, c.start, c.end, c.per, *frees):
                if ref is None:
                    continue
                alias, _, fname = ref.partition(".")
                fname = fname.removeprefix("lines.")
                if alias not in m.aliases:
                    errs.append(f"check {c.id}: unknown alias in {ref!r}")
                elif m.aliases[alias] in self.documents and self.documents[m.aliases[alias]].field(fname) is None:
                    errs.append(f"check {c.id}: unknown field in {ref!r}")
            if isinstance(c.min_months, str):
                mm = re.fullmatch(r"\{([a-z0-9_]+)\}", c.min_months)
                if not mm or mm.group(1) not in q_ids:
                    errs.append(f"check {c.id}: min_months {c.min_months!r} must name an onboarding question")
            if isinstance(c.free, str) and c.free.startswith("{"):
                mm = re.fullmatch(r"\{([a-z0-9_]+)\}", c.free)
                if not mm or mm.group(1) not in q_ids:
                    errs.append(f"check {c.id}: free {c.free!r} must name an onboarding question")
            if c.where:
                la = (c.left or "").partition(".")[0]
                if la in m.aliases and m.aliases[la] in self.documents:
                    for wf in c.where:
                        if self.documents[m.aliases[la]].field(wf) is None:
                            errs.append(f"check {c.id}: unknown field {wf!r} in where")
            if c.doc is not None and c.doc not in m.aliases:
                errs.append(f"check {c.id}: unknown doc alias {c.doc!r}")
            if c.type == "in_master_data" and (c.table not in self.entities):
                errs.append(f"check {c.id}: unknown table {c.table!r}")
            for f in c.fixes:
                if f not in action_ids:
                    errs.append(f"check {c.id}: unknown fix action {f!r}")
            needs = {
                "equals": ("left", "right"),
                "within_tolerance": ("left", "right"),
                "date_after": ("field",),
                "in_master_data": ("field", "table", "column"),
                "gs1_checksum": ("field",),
                "trn_format": ("field",),
                "not_duplicate": ("keys", "doc"),
                "sum_matches": ("doc",),
                "line_present": ("left", "right"),
                "lines_vs_field": ("left", "right"),
                "period_days": ("left", "start", "end", "free"),
            }[c.type]
            for n in needs:
                if getattr(c, n) is None:
                    errs.append(f"check {c.id}: type {c.type} needs {n!r}")
        rl = m.roles
        for role, spec, names in (("billed", rl.billed, ("qty", "price", "vat_rate")), ("agreed", rl.agreed, ("price",)),
                                  ("received", rl.received, ("qty", "lot", "expiry"))):
            if spec is None:
                continue
            if spec.alias not in m.aliases:
                errs.append(f"matching.roles.{role}: unknown alias {spec.alias!r}")
                continue
            dt = self.documents.get(m.aliases[spec.alias])
            for n in names:
                v = getattr(spec, n)
                if v is not None and dt is not None and dt.field(v) is None:
                    errs.append(f"matching.roles.{role}.{n}: unknown field {v!r} on {m.aliases[spec.alias]!r}")
        if sum(1 for a in self.actions if a.kind == "credit") > 1:
            errs.append("only one action may have kind credit (it carries the code-computed amount)")
        for a in self.actions:
            if a.approval not in self.approval_levels:
                errs.append(f"action {a.id}: unknown approval level {a.approval!r}")
            if a.max_auto_amount_aed != 0:
                errs.append(f"action {a.id}: max_auto_amount_aed is reserved and must be 0 (a person approves every write)")
        for lvl, roles in self.approval_levels.items():
            for r in roles:
                if r not in self.roles:
                    errs.append(f"approval level {lvl}: unknown role {r!r}")
        for t in self.tickets:
            for e in t.evidence:
                if e not in m.aliases:
                    errs.append(f"ticket {t.id}: unknown evidence alias {e!r}")
            for r in t.resolutions:
                if r not in action_ids:
                    errs.append(f"ticket {t.id}: unknown resolution {r!r}")
            for cid in t.checks:
                if cid not in seen:
                    errs.append(f"ticket {t.id}: unknown check {cid!r}")
        if errs:
            raise ValueError("pack is invalid:\n  - " + "\n  - ".join(errs))
        return self
