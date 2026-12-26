# E-invoice readiness (ELI5)

From 2027 UAE businesses send tax invoices as e-invoices through an Accredited Service Provider. The Ministry of
Finance lists 41 fields every e-invoiced Tax Invoice must carry ("UAE Electronic Invoice Mandatory Fields",
V 1.1, 28 October 2026, section 4.1).

Daftar checks each tax invoice it has read against that list, before anything is sent anywhere:

- **OK**: the value is there and passes its rule (for example a TRN has 15 digits, totals add up).
- **Confirm**: Daftar proposes a value (tax category S or Z from the VAT rate, unit code BX for box) and a person confirms it.
- **Missing** or **Wrong**: with the fix, in English and Arabic.

Values come from the invoice itself, the seller profile (filled once on the screen), and the customer record.
Values only the provider can give (invoice type code, business process, specification identifier) stay empty until
a person enters them. This is a readiness check, not the official validator, and Daftar is not an accredited provider.
