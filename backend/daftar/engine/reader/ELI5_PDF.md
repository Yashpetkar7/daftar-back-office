# Reading PDFs (ELI5)

A PDF does not store sentences. It stores letters and where each one sits on the page, like a sticker book.
`pdf_text.py` peels the stickers off and puts them back in reading order:

1. Letters at the same height make a line.
2. English lines are read from left to right; Arabic lines from right to left. Inside an Arabic line, numbers and
   codes such as `INV-26000901X` still read left to right, so they are turned back the right way.
3. A wide gap between letters means a new table column, so a table on the page becomes a `| table |` the reader knows.
4. A cell whose text wrapped onto two lines is put back together.
5. A page with no letters at all is a scan or a photo: Daftar says so and waits for the hosted vision model.

It never makes up a letter. A letter the PDF cannot name is left out, not guessed.
Test fixtures in `backend/tests/fixtures/pdf/` were printed by LibreOffice with `daftar/gen/pdf.py`.
