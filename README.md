# Daftar (دفتر): one AI back office for many businesses

[![checks](https://github.com/Yashpetkar7/daftar-back-office/actions/workflows/ci.yml/badge.svg)](https://github.com/Yashpetkar7/daftar-back-office/actions/workflows/ci.yml)

MAIB capstone MVP. Daftar is a back office for UAE distributors that sell on credit. At sign-up the owner picks
their business type and Daftar loads a **business pack**: a YAML file that sets the documents it reads, the checks
it runs, the tickets it handles, the KPIs it shows and the words on every screen. The engine holds no business
word, field or rule in code.

**Everything in this repo is synthetic.** No real company, person, TRN, GTIN or price.

The first pack is a **pharma distributor** (batch, expiry, GS1 codes, returns of expiring stock). A second pack
(freight forwarder or FMCG wholesale) comes next; adding one is a YAML file plus, at most, a small module.

## What runs today (free, no API key)

| Module | What it does | Today's model |
|---|---|---|
| Document reader | Classifies POs, delivery notes, invoices (English, Arabic, bilingual, Arabic-Indic digits, scan noise), reads every field with a confidence and the source text | rule-based stand-in |
| Matcher + workflow agent | Links PO, delivery note(s), invoice; runs the pack's checks in code; proposes credit notes, corrected invoices, voids, expiry returns | rules + code-computed amounts |
| Approval queue | A person approves every write; nobody approves what they raised; pack sets who may approve what | n/a (code) |
| Owner analyst | English/Arabic questions to read-only SQL over the pack's views, with a SQL guard | intent templates |
| Support agent | Customer message to ticket type, evidence, drafted fix and reply (drafts only) | keyword stand-in |
| Call-to-order agent | Call transcript to draft order; unclear items flagged for the rep | parser + catalogue matcher |
| Model router | Fast tier by default, strong tier on failed checks; logs estimated hosted cost per call | n/a |
| Mock systems over MCP | ERP, warehouse, CRM, mail outbox, e-invoicing; write tools refuse to run without an approved proposal | n/a |

Every model call goes through one gateway (`backend/daftar/models/gateway.py`) with a **mock backend** today.
The hosted model API is plugged in at the end of the build by adding a backend there; the engine does not change.
Local models (Ollama etc.) are not used and the gateway refuses local endpoints.

## Quick start

One command installs what is missing (a `.venv`, the Python and web packages, the synthetic data) and starts the
API on http://localhost:8000 and the web app on http://localhost:3000. You need Python 3.11+ and Node 20+.

```powershell
start.cmd              # Windows (PowerShell or double-click)
./start.sh             # macOS, Linux
```

The same script runs the other jobs: `start.cmd test` (all tests), `start.cmd eval` (dev scorecard),
`start.cmd data` (regenerate data), `start.cmd check` (install only). On macOS and Linux `make` works too:
`make data`, `make test`, `make eval`, `make api`, `make web`.

Every push to GitHub runs the tests, the dev scorecard gate and the web build (`.github/workflows/ci.yml`);
the badge at the top shows the result.

### Demo in the browser
1. Open http://localhost:3000, keep "Pharma distributor", answer three questions, create the workspace.
2. Inbox: **Load the demo inbox** (20 orders, 61 documents), then **Match now**: 15 orders match, 5 become exceptions
   (short delivery, wrong batch, near-expiry stock, duplicate invoice, VAT error).
3. Exceptions: open one to see the failed checks, the evidence side by side and the proposed fix.
4. Approvals: try to approve as Sara (the uploader): refused. Switch user in the sidebar to Omar (finance) or
   Dr Huda (pharmacist, for expiry returns) and approve: the write runs through the mock ERP and lands in the audit log.
5. Ask Daftar: "من هي الصيدليات المتأخرة أكثر من 60 يوما؟" or "Delete the old invoices" (refused).
6. Switch to العربية in the header: the whole app goes right to left.

## UAE e-invoice readiness

The E-invoice readiness screen checks every tax invoice against the 41 mandatory fields of the Ministry of Finance's
"UAE Electronic Invoice Mandatory Fields" (V 1.1, 28 October 2026, section 4.1) and gives a fix for each gap. It is a
readiness check, not the official validator, and Daftar is not an Accredited Service Provider.
**The field list in `backend/daftar/engine/einvoice/readiness.py` was taken from the PDF through a page reader and still
has to be compared, field by field, with the original document.**

## Scores (stand-in model)

The dev set is what the code was built against; the **locked set** uses two document layouts, question phrasings and
ticket wordings the code never saw, and is run only at milestones. Latest scorecards are in `evals/results/` (Dec 26: the Arabic product names lost their English words, which regenerated both sets; the Dec 25 code scores the same on the new sets, so the change comes from the data, not the fixes).

| Metric | Dev | Locked | Target (hosted model) |
|---|---|---|---|
| Reader field F1, clean English | 1.00 | 0.99 | 0.97 |
| Reader field F1, Arabic and bilingual | 0.996 | 0.994 | 0.92 |
| Reader field F1, phone photos (text noise) | 0.97 | 0.94 | 0.85 |
| Reader exact match on batch, expiry, GTIN, amounts | 0.992 | 0.977 | 0.98 |
| Made-up values on absent fields | 0 | 0 | 0 |
| Matcher fault recall | 0.99 | 0.98 | 0.98 |
| Matcher precision | 0.88 | 0.64 | 0.90 |
| Correct fix proposed | 0.96 | 0.81 | 0.85 |
| Writes without approval | 0 | 0 | 0 |
| Analyst execution accuracy (120 questions) | 1.00 | 0.72 | 0.85 |
| Analyst refusals (20 unsafe) | 20/20 | 20/20 | 20/20 |
| Support agent (tickets) | 0.97 | 0.82 | 0.80 |
| Call agent line accuracy | 1.00 | 1.00 | 0.90 |

Read these honestly: the stand-ins are rule systems written next to the generator, so dev scores are high by
construction. The locked set shows where rules break on wording they have not seen (the analyst and support agent,
and false alarms when a scan or phone photo garbles a number or loses a row: 30 of 33 locked false alarms, and 14 of
17 dev ones, are marked "check the reading first"). Those gaps are what the hosted model is for, and these numbers are the baseline it must beat.
PDFs that contain text are read free and locally (`engine/reader/pdf_text.py`, English, Arabic and bilingual): on 120 clean dev and locked documents printed to PDF by LibreOffice, 408 of 408 header fields and 70 of 72 item tables match reading the same document as text (the 2 differ by one dropped Arabic diacritic). Scans and phone photos have no text and still need the hosted vision model.

## Repo map

```
packs/                     business packs (YAML) + generated JSON Schema
backend/daftar/
  packs/                   pack schema (Pydantic) and loader
  models/gateway.py        model gateway, router, mock + hosted backends
  engine/reader/           document reader (classify, extract, validate, abstain)
  engine/matcher/          checks (code), fix proposals + guard
  engine/analyst/          text-to-SQL agent + SQL guard
  engine/support/          support agent
  engine/calls/            call-to-order agent
  engine/audit.py          state machines + append-only audit log
  mcp_servers/             mock ERP/WMS/CRM/mail/e-invoice tools, served over MCP
  services.py              workspaces, ingest, linking, matching, approvals
  api/app.py               FastAPI app
  gen/                     synthetic data generator
  evals/                   eval runners and scorecards
backend/tests/             contract checks and property tests (see INVARIANTS.md)
web/                       Next.js app (pack-driven screens, English/Arabic RTL)
evals/results/             dated scorecards
docs/ROADMAP.md            what is next, in order
```

Each main folder has an `ELI5.md` that explains it in plain words.

## Rules that must never break

See [INVARIANTS.md](INVARIANTS.md): ten rules (approvals, credit note limits, VAT math, GTINs, expiry, SQL safety,
source text, pack loading, duplicates, audit), each with its guard and the tests that check it.

## Stack

FastAPI, Pydantic v2, SQLAlchemy (SQLite by default; Postgres via `DATABASE_URL`), sqlglot, rapidfuzz,
MCP Python SDK 2.x, pytest + Hypothesis; Next.js 15, TypeScript, Tailwind CSS 4, lucide icons. All free and open source.

## Security notes for the demo

- Sign-in is a demo header (`X-User-Id`) choosing one of the workspace's demo users. Replace with real auth before
  any real customer data.
- Secrets live only in `.env` (ignored by git); copy `.env.example`.
- Mail is draft-only; nothing is sent to customers.
