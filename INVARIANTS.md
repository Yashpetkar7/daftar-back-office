# Rules that must never break

Each rule is enforced by a guard in code and checked by tests in `backend/tests/` that generate many inputs
(Hypothesis property tests) plus fixed adversarial cases. "Checked against N generated inputs" is not a proof;
it is the practical version of one. Run them with `make check`.

| # | Rule | Guard in code | Checked by |
|---|---|---|---|
| 1 | No write tool runs without an approval record whose approver is a person other than the requester. | `mcp_servers/tools.py: check_approval`, `services.decide` | `test_approvals.py`: every write tool called without / with a fake approval; agents calling write tools; self-approval; wrong role; every ERP write traced to a different approver |
| 2 | A credit note never exceeds the disputed amount computed by code (nor the invoice total). | `engine/matcher/fix.py: guard`, `tools.create_credit_note`, `services.decide` (edits may only lower) | `test_matcher.py`: 300 generated order sets with random faults; 200 cases where the "model" inflates the amount; `test_approvals.py`: approver tries to raise it |
| 3 | Invoice line totals and VAT add up to the invoice total (to 0.01 AED), or the set is flagged. | `engine/matcher/checks.py: _sum_check`, `common.money` (one rounding rule) | `test_matcher.py`: 200 generated invoices, flagged exactly when a VAT fault was planted; `test_common.py`: money rounding on 300 random amounts |
| 4 | A GTIN that fails its check digit is never marked valid. | `common.gtin_valid`, check `gtin_valid` | `test_common.py`: 500 valid codes, 500 one-digit corruptions, random strings |
| 5 | Stock expiring before the pack's cut-off is never auto-matched as clean. | checks `not_expired` / `not_near_expiry`; a check that cannot read the date fails as "unknown", never passes | `test_matcher.py`: 200 random expiry dates around the cut-off |
| 6 | The analyst never runs a statement that is not a single SELECT on an allowed view, and never sees another workspace. | `engine/analyst/guard.py`: sqlglot parse + rewrite + re-check, SQLite authorizer, 5 s limit | `test_analyst.py`: 16 known attacks, 800 random token soups, raw-table read under the authorizer, two-workspace isolation, unsafe questions refused |
| 7 | A field the reader returns as present always carries the source text it came from; absent fields are empty, never guessed. | `engine/reader/pipeline.py: _enforce_sources` | `test_reader.py`: 120 generated document sets across all 6 layouts and 3 noise levels; 60 clean sets for absent fields |
| 8 | Loading a pack either passes the schema or fails loudly; no partial pack is ever active. | `packs/loader.py`, `packs/schema.py` cross-reference validator | `test_packs.py`: 9 targeted breakages + 150 random section replacements |
| 9 | The same document uploaded twice never creates two documents or two invoices. | `services.ingest_document` (sha256), check `not_duplicate` | `test_approvals.py: test_same_file_twice_is_one_document`; duplicate-invoice faults in the matcher eval |
| 10 | Every state change writes exactly one audit entry, in the same transaction; illegal moves are refused. | `engine/audit.py: transition` | `test_approvals.py`: audit chains of a full demo run; 100 random move sequences |
| 11 | A question that names one customer is answered for that customer or refused; it never gets the total of all customers, whatever punctuation ends it. | `engine/analyst/agent.py: resolve_facts`, refusal in `ask` before any model call | `test_review_fixes.py`: 3 names × 7 endings in both languages, 5 unknown names, 4 questions about all customers |
| 12 | A fix a person rejected is not proposed again for the same order, invoice and amount; their reason stays in the audit log. | `services.evaluate_set` | `test_review_fixes.py: test_a_rejected_fix_is_not_proposed_again...` |
| 13 | What a screen is told names real things: the order number as printed, the file name; lists say their total. | `services.order_number_of_set`, `audit_labels`, `X-Total-Count` on audit and documents | `test_review_fixes.py`: every audit and approval order number appears on a paper; paging reaches every entry |
| 14 | A PDF is read only from the text printed in it: no character is invented, a scan without text is refused with a reason, and a text PDF reads the same as its text file. | `engine/reader/pdf_text.py`, upload in `api/app.py` | `test_pdf_reading.py`: English and Arabic orders (6 real PDFs), every character traced to the source, scan and broken files refused, upload-to-match equal to text |
| 15 | Every tax invoice is checked against all 41 mandatory fields of the Ministry of Finance list (V 1.1); each gap carries a fix in English and Arabic; totals are computed in code; a value Daftar only proposes is never shown as confirmed. | `engine/einvoice/readiness.py` | `test_einvoice.py`: 41 fields present, 200 generated invoices whose totals agree, wrong totals and TRNs caught, profile edits limited by role |

Also enforced (not numbered): documents are data, never instructions (prompt-injection cases are flagged and change nothing);
mail is draft-only; personal data is masked in tool-call audit entries; local model endpoints (Ollama etc.) are refused by the model gateway.

Stated but not yet checked: real PDFs and phone photos (needs the hosted vision model), Postgres row-level security
(SQLite build uses query rewriting + the authorizer instead), real authentication (demo uses a user header).
