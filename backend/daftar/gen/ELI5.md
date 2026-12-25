# gen/ in plain words

We cannot use real pharmacy invoices, so this folder makes believable fake ones.

It invents 150 pharmacies and clinics across the seven emirates (with Arabic and English names and valid-looking
tax numbers), 400 medicines with real-format barcodes, and batches with expiry dates. Then it makes orders: a
purchase order, a delivery note and an invoice for each, and on purpose breaks about one in four (a missing box, a
wrong price, an expired batch, a duplicate invoice...). Because it broke them on purpose, it knows the right answer,
which is what lets us score the system.

The documents are printed in six layouts (English, Arabic, bilingual, Arabic digits, scan smudges). Two layouts are
kept for the locked test only, so the score shows how the system copes with paperwork it has never seen.

Same seed, same data, every time: `python -m daftar.gen`.
