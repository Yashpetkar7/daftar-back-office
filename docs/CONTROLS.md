# Every control on every screen

What each button, box and link does, and how it was checked. Three ways of checking:

- **Live API**: `python scripts/check_controls.py` makes the request that control makes, on a running server, for both
  packs. On Dec 26 it passed 129 of 129, both against the API directly and through the web server in demo mode.
- **Test**: a pytest test covers it (named).
- **Browser only**: the control works inside the page (no request), or only a person can judge it (layout, focus,
  words). Checked by reading the code; it still needs the hand check below.

Nothing here was clicked in a real browser yet: the Duet machine has none. The laptop does that pass (last section).

## Start page and scores

| Control | What it does | Checked |
| --- | --- | --- |
| Business type cards | Pick a pack; the name follows the pack until you type one | Browser only |
| Other: your trade + "Build a pack for my trade" | Opens a workspace and goes to Build a pack (replaces the old waitlist button, which saved nothing) | Live API (create), browser only (navigation) |
| Continue / Back / Create workspace | Onboarding questions, then `POST /api/workspaces` with demo data | Live API |
| Continue a workspace | Opens a recent workspace kept in this browser | Browser only |
| See the scores and attack results | Opens `/scores` (`GET /api/scores`) | Live API, `test_demo.py` |
| Demo notice | Shows only in demo mode (`GET /api/demo`) | Live API |

## Header (every workspace screen)

| Control | What it does | Checked |
| --- | --- | --- |
| Search box | Enter opens Search with the words (`GET /search`) | Live API, `test_extras.py` |
| Switch pack (owner only) | Loads the other pack and its demo data | Live API |
| Language (English / العربية) | Switches every screen and direction | Browser only |
| User picker in the sidebar | Acts as another demo person (owner, clerk, approver…) | Browser only |
| Start over (demo mode only) | New workspace with fresh data; the old one is deleted | Live API, `test_demo.py` |
| Menu links | One per screen in the pack's menu | Browser only |

## Screens

| Screen | Control | What it does | Checked |
| --- | --- | --- | --- |
| Today | KPI cards, three count cards | Read figures; cards link to Inbox, Approvals, Exceptions | Live API |
| Today | Time saved: period, Edit assumptions, Save, Cancel | Hours saved from the log; owner or approver edits the minutes; a clerk is refused | Live API, `test_extras.py` |
| Inbox | Upload (.txt, .md, .csv, .pdf) | Text files read as text; PDFs read from their printed text (fixed: the screen used to refuse PDFs) | Live API (both), `test_pdf_reading.py` |
| Inbox | Load demo inbox, Match now | Reads the demo papers, then runs every check | Live API |
| Inbox | A document row | Opens the reading with sources highlighted | Live API (`GET /documents/{id}`) |
| Exceptions | Tabs Open, Resolved, Matched, Waiting | Lists orders by state | Live API |
| Exceptions | Export to Excel | `.xlsx` of the open problems with owner and notes | Live API, `test_extras.py` |
| Exceptions | A row → order sheet | Failed checks, evidence side by side, proposed fix, owner and notes, documents | Live API |
| Exceptions | Approve, Edit amount, Reject with a reason (in the sheet) | The same decision as on Approvals | Live API, `test_approvals.py` |
| Exceptions | Owner, Due by, Save owner; Add note | Gives the order to a person in the workspace; plain-text notes, logged | Live API, `test_extras.py` |
| Approvals | Tabs Waiting, Decided; Approve; Reject; Export to Excel | Only the right role, never the person who asked | Live API, `test_approvals.py`, `test_extras.py` |
| Ask Daftar | Question box, sample questions, Show SQL | Read-only SQL on the views; unsafe questions refused | Live API, `test_analyst.py` |
| Tickets | Ticket box, Handle ticket | Classifies and proposes a fix for approval | Live API, support scorecard (74 tickets) |
| Sales calls (pharma) | Transcript box, samples, Make a draft order | Draft order only, never sent | Live API |
| Near-expiry stock (pharma) | Months filter | Stock expiring within the months picked | Live API |
| E-invoice readiness (pharma) | Seller profile Save, customer address Save, an invoice row | 41-field check; profile and address edits by role | Live API, `test_einvoice.py` |
| What Daftar learned | Look for rules, Approve, Decline, Take back | Rules tested first, live only on approval | Live API, `test_learning.py` |
| Build a pack | Name, files, Draft, Check again, Save (owner), Download | Draft from papers; Save is off in demo mode | Live API (draft, check), `test_packgen.py` (save) |
| Payment reminders | Tabs Overdue, Drafts; Draft in English, Draft in Arabic | Drafts for overdue invoices; disputed ones left out | Live API, `test_extras.py` |
| Payment reminders | Copy text, Save changes, I sent it myself, Not needed | Copy is in the page; Daftar never sends | Live API (save, mark), browser only (copy) |
| Control room | Figures | Model calls, costs, check counts | Live API |
| Audit log | Entries, Export to Excel | Every change, oldest seal included | Live API |
| Audit log | Check the log, saved seal box, Copy | Names any entry changed, removed or added later | Live API, `test_extras.py` |
| Search | Box and Search button; a hit | Opens the order sheet, the document, or the screen | Live API, `test_extras.py` |

## Not working yet, and what the screen says

| Where | What | What the screen says |
| --- | --- | --- |
| Inbox upload | Photos and scanned PDFs | "Photos and scans need the hosted vision model (added at the end)." The server answers the same for a scan. |
| All agents | The hosted model | Every agent runs on the free stand-in for now; `/api/health` reports `model_backend: mock`. |
| Build a pack | Saving in the public demo | "Saving a pack is off in the public demo; download the file instead." |

## Hand check in a browser (laptop, after the merge)

For each screen, in English and in Arabic, at 375 px and 1280 px wide:

1. Press every control in the tables above once. Each one does what the "What it does" column says, or shows the
   message in the last table. Nothing does nothing.
2. Tab through the screen: every control can be reached and shows a focus ring; Enter and Space press it.
3. Arabic: the layout runs right to left, numbers and codes stay readable, no English words left on the screen.
4. After every press that changes data, the counts on Today and the badge on the menu change to match.
5. Note anything that fails with the screen, the control, the language and the width.
