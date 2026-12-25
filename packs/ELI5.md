# packs/ in plain words

A pack is a settings file that turns the same app into a back office for one kind of business.

Think of Daftar as a very careful clerk who knows nothing about any trade. The pack is the training manual you hand
them on day one: "these are the papers you will see (a delivery note has a batch and an expiry), these are the
mistakes to look for (we billed more boxes than we delivered), this is who may sign off a fix (the pharmacist signs
off expiry returns), and this is what we call our customers (pharmacies)."

Example from `pharma_distributor.yaml`:

```yaml
- {id: not_near_expiry, type: date_after, field: dn.expiry, ref: dn.delivery_date, min_months: "{near_expiry_months}", severity: warn}
```

means: for every delivered line, the expiry date must be later than the delivery date plus the number of months the
owner gave at sign-up. If not, flag it.

When the file is loaded it is checked against a schema. If anything is wrong (a check pointing at a field that does
not exist, an approval role nobody has) the whole pack is refused with a clear message; half a pack is never used.
