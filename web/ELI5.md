# web/ in plain words

The screens. Nothing here knows it is for pharma: the menu, the labels ("Pharmacy" or "Shop"), the document names,
the checks listed and the KPI tiles all come from the active pack through the API. Switch the pack and the same
screens show a different business.

Pages: sign-up (pick a business, answer the pack's questions), Today (KPIs), Inbox (upload and read documents),
Exceptions (what differs and the proposed fix), Approvals (approve, lower the amount, or reject with a reason),
Ask Daftar (questions in English or Arabic), tickets, sales calls, near-expiry stock, control room, audit log.

The button in the header switches the whole app to Arabic, right to left.

Design rules: colours, sizes and motion come from one token list in `app/globals.css`; pages use only the parts in
`components/ui`. Run with `npm install && npm run dev` (API must be running on port 8000).
