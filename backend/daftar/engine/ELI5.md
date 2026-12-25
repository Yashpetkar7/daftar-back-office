# engine/ in plain words

The engine is the part that does the work, the same for every business. It has five helpers:

- **reader/**: reads a document like a person would: "this is an invoice, its number is INV-26020005D, I am 95% sure,
  and I read it from this line". If it cannot see a field it leaves it empty instead of guessing.
- **matcher/**: puts the purchase order, the delivery note and the invoice for one order side by side and runs the
  pack's checks. Example: the invoice says 20 boxes, the delivery note says 16: that is a short delivery. It then
  proposes a fix (a credit note for the 4 boxes). The money is worked out by code, never by the model.
- **analyst/**: answers the owner's questions ("which pharmacies are more than 60 days late?") by writing a database
  query that can only read, only from approved tables, and only for this workspace.
- **support/**: reads a customer's complaint, finds the invoice, checks the matcher already saw the problem, and
  drafts a reply. Nothing is sent.
- **calls/**: turns a sales call transcript into a draft order ("20 boxes of Paracetamol 500mg"), and flags anything
  unclear ("the blue one") for the sales rep.

`audit.py` is the diary: every time anything changes state, one line is written, and nothing can rub it out.
