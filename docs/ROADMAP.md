# Roadmap (in order)

Plan dates from the capstone scope: M1 Jan 3, M2 Jan 10, M3 Jan 24, M4 Jan 31 (feature freeze), M5 Feb 12.

## Done (Dec 25)
- Pack schema + pharma pack; synthetic generator (master data, 6 months of invoices, labelled dev/locked sets, demo inbox)
- Reader, matcher + fixes, approvals, audit log, analyst + SQL guard, support agent, call agent, router, MCP mock systems
- FastAPI API; Next.js app with sign-up, pack-driven screens, English/Arabic RTL
- 65 contract checks/property tests; dev and locked scorecards

## Waiting on Yash's choice
- Second pack: freight forwarder or FMCG wholesale (pack file + generator templates + eval cases)
- Real-user plan (interviews, WHX Dubai Jan 25-28)

## Next
1. Second pack once chosen; the live pack switch in the demo.
2. PDF and photo input: render pages (pypdfium2) and send to the hosted vision model; keep text path as fallback.
3. Hosted model backend (end of build, free tier first): implement HostedBackend.run for each task
   (classify_document, extract_document, propose_fix, nl_to_sql, classify_ticket, extract_order_lines),
   prompts in backend/daftar/prompts/, JSON-schema outputs, then re-run dev and locked evals vs the stand-in baseline.
4. Speech-to-text for uploaded calls (test 3 hosted services on 10 clips each).
5. Real auth with workspace roles; Postgres with row-level security; Redis queue for long jobs.
6. Langfuse tracing (free tier) on the gateway; drift job replaying 50 dev sets nightly.
7. Business case calculator screen, demo script rehearsal, backup video.

## Known gaps (honest list)
- Documents are text renders; no images yet.
- Matcher precision drops on unseen layouts when a phone photo loses a row (most such cases are flagged "check the reading").
- Analyst and support stand-ins only know the phrasings they were written for (locked scores 0.72 and 0.84).
- DSO KPI is a simple estimate (outstanding / average daily sales over 180 days).
- VAT rates per product are an assumption (prescription medicines 0%, supplements 5%); check with a tax adviser.
