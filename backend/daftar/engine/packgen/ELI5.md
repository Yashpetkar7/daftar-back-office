# engine/packgen in plain words

A business that is neither pharma nor freight can still use Daftar: it uploads two or three of its own papers (an
order, a delivery note, an invoice) and Daftar drafts a pack from them.

What the draft finds, per paper: its title (the kind of paper), every "Label: value" line (header fields), and the
first table (line fields). It guesses each field's type from its value (a date, an amount, a 15-digit TRN, a
barcode with a valid check digit, a code, a number, text). It then looks across the papers:

- the **link**: a value printed on every paper (the order number), so papers of one deal are put together;
- the **line key**: a column whose values repeat across papers (the item code), even under different headings;
- the **roles**: which paper is billed (an invoice), which holds the agreed price (an order or quote), which proves
  what was received (a delivery note).

From the roles it writes the checks every trade needs: every billed line was agreed, the price is not above the
agreed one, the quantity is not above what was received, the totals add up, the invoice is not a duplicate, TRNs
have 15 digits. Trade-specific rules (like demurrage days) are for a person to add in the pack text.

Before anyone can save it, the draft is checked against the pack schema and **tried on the same papers**: every paper
is read with the new pack and its checks are run. Only the owner can save a draft that passes; it is then written to
`data/packs/` and shows up at sign-up and in the pack switch.

Today a free rule-based stand-in drafts the pack. The hosted model will answer the same task ("draft_pack", with the
prompt in `draft.py`) with the same output shape; the checks, the dry run and the save stay in code. Text written in
a paper is data: a line that reads like an instruction is left out.
