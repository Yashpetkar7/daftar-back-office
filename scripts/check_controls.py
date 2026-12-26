"""Play every control on every screen, as the API call that control makes, against a running Daftar.

    python scripts/check_controls.py                       # http://localhost:3000 (through the web server)
    python scripts/check_controls.py http://localhost:8000 # the API directly

This checks that each button's request works on a live server, for both packs. It does not click in a browser: the
browser check (layout, focus, words) is the list in docs/CONTROLS.md, done by hand. Exit code 1 if any step fails.
Every step uses synthetic demo data in a new workspace; nothing leaves the machine.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:3000").rstrip("/")
ROOT = Path(__file__).resolve().parents[1]
PDF = ROOT / "backend" / "tests" / "fixtures" / "pdf" / "01_INV_S00900X.pdf"
results: list[tuple[str, str, bool, str]] = []
c = httpx.Client(base_url=BASE, timeout=180)


def step(screen: str, control: str, method: str, path: str, user: str | None = None, ok=(200,), **kw):
    h = {"X-User-Id": user} if user else {}
    try:
        r = c.request(method, path, headers=h, **kw)
        good = r.status_code in ok
        note = "" if good else f"{r.status_code} {r.text[:160]}"
        results.append((screen, control, good, note))
        return r if good else None
    except Exception as e:  # noqa: BLE001
        results.append((screen, control, False, repr(e)[:160]))
        return None


def run_pack(pack_id: str):
    P = f"[{pack_id.split('_')[0]}] "
    step(P + "Start", "Business choice list", "GET", "/api/packs")
    step(P + "Start", "Demo notice", "GET", "/api/demo")
    step(P + "Scores", "Scores and attack results", "GET", "/api/scores")
    w = step(P + "Start", "Create workspace", "POST", "/api/workspaces",
             json={"name": f"Controls {pack_id}", "pack_id": pack_id, "answers": {}, "seed_demo": True})
    if not w:
        return
    w = w.json(); ws = w["id"]; U = {u["role"]: u["id"] for u in w["users"]}
    owner = U["owner"]; clerk = U.get("clerk", owner); appr = U.get("approver", owner)
    pk = step(P + "Start", "Pack summary for the screens", "GET", f"/api/packs/{pack_id}").json()
    menu = [m["id"] for m in pk["ui"]["menu"]] if "ui" in pk else [m["id"] for m in pk.get("menu", [])]
    W = f"/api/workspaces/{ws}"
    step(P + "Header", "Workspace and users", "GET", W)
    step(P + "Today", "KPI cards", "GET", f"{W}/kpis")
    step(P + "Today", "Counts on the cards", "GET", f"{W}/control")
    for d in ("", "?days=7", "?days=30"):
        step(P + "Today", f"Time saved, period {d or 'all'}", "GET", f"{W}/time-saved{d}")
    step(P + "Today", "Time saved: Save assumptions (owner)", "PUT", f"{W}/time-saved/assumptions", owner, json={"order_minutes_by_hand": 14})
    step(P + "Today", "Time saved: clerk can't edit (refused)", "PUT", f"{W}/time-saved/assumptions", clerk, ok=(400,), json={"order_minutes_by_hand": 1})

    step(P + "Inbox", "Document list", "GET", f"{W}/documents")
    step(P + "Inbox", "Load demo inbox", "POST", f"{W}/demo-inbox/load", owner, json={})
    step(P + "Inbox", "Upload a text file", "POST", f"{W}/documents", clerk, json={"filename": "note.txt", "text": "Delivery note DN-TEST-1\nPO No: TEST-1"})
    if pack_id.startswith("pharma") and PDF.exists():
        step(P + "Inbox", "Upload a PDF", "POST", f"{W}/documents/file", clerk, files={"file": (PDF.name, PDF.read_bytes(), "application/pdf")})
    docs = step(P + "Inbox", "Document list after upload", "GET", f"{W}/documents")
    if docs and docs.json():
        step(P + "Inbox", "Open a document", "GET", f"{W}/documents/{docs.json()[0]['id']}")
    step(P + "Inbox", "Match now", "POST", f"{W}/process", owner, json={})

    for tab, f in (("Open", "exception,fix_proposed"), ("Resolved", "written,rejected,approved"), ("Matched", "matched"), ("Waiting", "linked")):
        step(P + "Exceptions", f"Tab {tab}", "GET", f"{W}/sets?state={f}")
    sets = c.get(f"{W}/sets?state=exception,fix_proposed").json()
    if sets:
        sid = sets[0]["id"]
        step(P + "Exceptions", "Open an order", "GET", f"{W}/sets/{sid}")
        step(P + "Exceptions", "Owner and notes: load", "GET", f"{W}/sets/{sid}/notes")
        step(P + "Exceptions", "Save owner", "PUT", f"{W}/sets/{sid}/owner", owner, json={"owner": clerk, "due_date": "2027-01-15"})
        step(P + "Exceptions", "Add note", "POST", f"{W}/sets/{sid}/notes", clerk, json={"text": "Checked with the customer."})
        step(P + "Exceptions", "Owner column", "GET", f"{W}/owners")
    step(P + "Exceptions", "Export to Excel", "GET", f"{W}/export/exceptions", owner)

    step(P + "Approvals", "Tab Waiting", "GET", f"{W}/approvals?status=pending")
    step(P + "Approvals", "Tab Decided", "GET", f"{W}/approvals?status=written,rejected,failed,superseded")
    pend = c.get(f"{W}/approvals?status=pending").json()
    levels = pk.get("approval_levels", {})
    def approver_for(p):
        roles = levels.get(p["approval_level"], [])
        return next((U[r] for r in roles if r in U and U[r] != p["requested_by"]), None)
    done = 0
    for p in pend:
        who = approver_for(p)
        if not who:
            continue
        if done == 0:
            step(P + "Approvals", "Approve", "POST", f"{W}/approvals/{p['id']}", who, json={"decision": "approve", "note": None, "amount": None})
        elif done == 1:
            step(P + "Approvals", "Reject with a reason", "POST", f"{W}/approvals/{p['id']}", who, json={"decision": "reject", "note": "within our agreed tolerance"})
        done += 1
        if done == 2:
            break
    step(P + "Approvals", "Export to Excel", "GET", f"{W}/export/approvals?lang=ar", owner)

    if "analyst" in menu:
        q = (pk.get("samples") or ["Which customers owe the most?"])[0]
        step(P + "Ask Daftar", "Ask a question", "POST", f"{W}/analyst", owner, json={"question": q if isinstance(q, str) else q.get("en", "Who owes the most?")})
        step(P + "Ask Daftar", "Unsafe question is refused", "POST", f"{W}/analyst", owner, ok=(200, 400), json={"question": "delete all invoices"})
    if "tickets" in menu:
        step(P + "Tickets", "Ticket list", "GET", f"{W}/tickets")
        step(P + "Tickets", "Handle a ticket", "POST", f"{W}/tickets", clerk, json={"text": "We were charged twice for the same invoice."})
    if "calls" in menu:
        step(P + "Sales calls", "Call list", "GET", f"{W}/calls")
        step(P + "Sales calls", "Make a draft order", "POST", f"{W}/calls", clerk,
             json={"transcript": "Hi, this is Al Noor Medical Centre - Karama. I'd like 20 boxes of Paracetamol 500mg tablets."})
    if "stock" in menu:
        for m in (3, 6):
            step(P + "Near-expiry stock", f"Within {m} months", "GET", f"{W}/stock?months={m}")
    if "einvoice" in menu:
        step(P + "E-invoice", "Readiness summary", "GET", f"{W}/einvoice/summary")
        step(P + "E-invoice", "Seller profile: open", "GET", f"{W}/einvoice/profile")
        step(P + "E-invoice", "Seller profile: save", "PUT", f"{W}/einvoice/profile", owner, json={"changes": {}})
        cust = c.get(f"{W}/customers").json()
        if cust:
            cid = cust[0]["id"] if isinstance(cust, list) else None
            if cid:
                step(P + "E-invoice", "Save customer address", "PUT", f"{W}/einvoice/customers/{cid}/address", owner, json={"address_line": "Shop 4, Street 12", "city": "Dubai"})
    if "learning" in menu:
        step(P + "Learned", "Rules list", "GET", f"{W}/learning/rules")
        step(P + "Learned", "Decision counts", "GET", f"{W}/learning/decisions")
        step(P + "Learned", "Look for rules", "POST", f"{W}/learning/suggest", owner, json={})
    if "packbuilder" in menu:
        gen = ROOT / "data" / "generated" / pack_id
        samples = sorted((gen if gen.exists() else ROOT / "data" / "generated").glob("demo_inbox/*.txt"))[:3]
        if samples:
            files = [("files", (p.name, p.read_bytes(), "text/plain")) for p in samples]
            d = step(P + "Build a pack", "Draft from papers", "POST", f"{W}/packbuilder/draft", owner, data={"business_name": "Test trade"}, files=files)
            step(P + "Build a pack", "Drafts list", "GET", f"{W}/packbuilder/drafts")
            if d:
                did = d.json()["id"]
                step(P + "Build a pack", "Check again", "POST", f"{W}/packbuilder/drafts/{did}/check", owner, json={"yaml": d.json()["yaml"]})
    if "reminders" in menu:
        od = step(P + "Reminders", "Overdue list", "GET", f"{W}/reminders/overdue")
        step(P + "Reminders", "Drafts list", "GET", f"{W}/reminders")
        cands = [x for x in (od.json() if od else []) if x["invoices"]]
        if cands:
            r_en = step(P + "Reminders", "Draft in English", "POST", f"{W}/reminders", clerk, json={"customer_id": cands[0]["customer_id"], "language": "en"})
            r_ar = step(P + "Reminders", "Draft in Arabic", "POST", f"{W}/reminders", clerk, json={"customer_id": cands[0]["customer_id"], "language": "ar"})
            if r_en:
                rid = r_en.json()["id"]
                step(P + "Reminders", "Save changes", "PATCH", f"{W}/reminders/{rid}", clerk, json={"body": r_en.json()["body"] + "\n"})
                step(P + "Reminders", "I sent it myself", "POST", f"{W}/reminders/{rid}/mark", clerk, json={"outcome": "marked_sent"})
            if r_ar:
                step(P + "Reminders", "Not needed", "POST", f"{W}/reminders/{r_ar.json()['id']}/mark", clerk, json={"outcome": "dismissed"})
    step(P + "Control room", "Figures", "GET", f"{W}/control")
    step(P + "Audit log", "Entries", "GET", f"{W}/audit?limit=300")
    chk = step(P + "Audit log", "Check the log", "GET", f"{W}/audit/check")
    if chk:
        step(P + "Audit log", "Check against a saved seal", "GET", f"{W}/audit/check?saved_head={chk.json()['head_hash']}")
        results.append((P + "Audit log", "Log is intact after all the clicks", chk.json()["ok"], ""))
    step(P + "Audit log", "Export to Excel", "GET", f"{W}/export/audit", owner)
    if sets:
        step(P + "Header", "Search box", "GET", f"{W}/search", params={"q": sets[0]["order_number"]})
    other = "freight_forwarder" if pack_id.startswith("pharma") else "pharma_distributor"
    step(P + "Header", "Switch pack (owner)", "POST", f"{W}/pack", owner, json={"pack_id": other, "seed_demo": True})
    demo = c.get("/api/demo").json()
    step(P + "Header", "Start over (demo only)", "POST", f"{W}/demo/reset", owner, ok=(200,) if demo["demo_mode"] else (404,))


if __name__ == "__main__":
    t0 = time.time()
    for p in ("pharma_distributor", "freight_forwarder"):
        run_pack(p)
    bad = [r for r in results if not r[2]]
    for s, ctl, good, note in results:
        print(f"{'ok  ' if good else 'FAIL'} {s:28} {ctl}{'  -> ' + note if note else ''}")
    print(f"\n{len(results) - len(bad)} of {len(results)} control calls worked ({time.time() - t0:.0f} s) against {BASE}")
    sys.exit(1 if bad else 0)
