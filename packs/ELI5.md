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


## The second pack: freight forwarder

`freight_forwarder.yaml` is the same idea for a different trade. Its papers are the carrier's booking confirmation
(the rates the forwarder booked and how many free days the container gets), the bill of lading (how many containers
really sailed) and the carrier's invoice. Its checks ask: is every charge on the invoice in the booking, is any rate
above the booked one, are per-container charges billed for more containers than sailed, and is demurrage billed for
more days than the container was kept, less the free days.

Example:

```yaml
- {id: demurrage_days, type: period_days, left: invoice.qty, where: {charge_code: [DEM]}, start: invoice.discharge_date,
   end: invoice.empty_return_date, free: quote.free_days, per: bl.container_count, op: le, severity: block}
```

means: on the demurrage line, the days billed must not be more than the days from discharge to the empty return
(both days counted), less the free days, times the number of containers. The engine only knows "count the days in
a period, less free days"; the word demurrage lives only in this file.

`matching.roles` tells the engine where the money is: which paper is billed (the carrier's invoice), which holds the
agreed price (the booking) and, in pharma, which proves what arrived (the delivery note). Each action has a `kind`,
so the engine knows that "Credit request to the carrier" gives money back without knowing what a carrier is.
