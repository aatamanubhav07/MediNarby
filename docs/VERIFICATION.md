# MediNearby Verification

Before pickup, the assigned rider scans (or types) every item's barcode at
the pharmacy, together with the batch number and expiry printed on the pack.
The customer reviews the medicine, salt, batch and expiry and accepts or
rejects it. **The customer has exactly 3 minutes from the moment all items
are ready for them (after any pharmacy barcode confirmation). Pickup is
blocked during those 3 minutes unless they confirm; an explicit rejection
stops it. If they do not respond in time the rider may leave for delivery,
recorded as `timed_out` — never as an acceptance.**

## What the check can and cannot prove

- An ordinary EAN/GTIN barcode identifies a product only. **It contains no
  batch and no expiry** — those are printed text, so the rider reads them
  off the pack and types them. Nothing in MediNearby pretends otherwise.
- Some packs carry a GS1 DataMatrix, which may encode AI 01 (GTIN), AI 17
  (expiry, YYMMDD) and AI 10 (batch). The server parses both the
  parenthesised form, for example `(01)…(17)…(10)…`, and the raw form
  (including a `]d2` prefix and GS/FNC1 separators). Scanned GS1 values win
  over anything typed beside them. A variable-length GS1 field with no
  separator after it cannot be split from what follows — a limit of the
  format — so parsing stops there instead of guessing.
- **There is no free complete Indian barcode database.** A barcode the
  catalog has never seen therefore proves nothing on its own. The accepting
  pharmacy must confirm it is this medicine; only then is the mapping saved,
  and later orders recognise it. Mappings can also come from the owner
  (`barcodes.py map`, a code read off a real pack) or from an optional
  `barcodes` column in a licensed catalog CSV. No real barcode, batch or
  expiry is ever invented in this project.
- A barcode mapping is **catalog data, never stock**: no quantities, no
  per-shop availability, no availability checking. One medicine may have
  several barcodes (packs and printings differ); one barcode belongs to
  exactly one medicine and is never silently re-pointed.

## The flow

1. **Rider scans** every order item exactly once
   (`POST /api/rider/orders/<id>/verification`). All checks run before
   anything is written:
   - a barcode mapped to a **different** medicine is blocked as the wrong
     medicine, with nothing saved;
   - an **expired** pack (its printed expiry month is past; a medicine is
     good through the end of that month) is blocked, with nothing saved;
   - an expiry whose month ends within `NEAR_EXPIRY_DAYS` (default 30) is
     flagged **near expiry** for the customer to judge;
   - any unknown barcode sends the round to the pharmacy; if every barcode
     matched, it goes straight to the customer.
2. **Pharmacy confirms or refuses**
   (`POST /api/pharmacy/orders/<id>/verification/confirm`). Confirming saves
   the unknown mappings (`pharmacy_confirmed`) and sends the round to the
   customer. Refusing needs a reason; the rider replaces or re-scans the
   medicine and submits a new round.
3. **Customer accepts or rejects**
   (`POST /api/customer/orders/<id>/verification`). Rejection needs a reason
   and starts the same replace/re-scan loop. The customer may still cancel
   the order any time before pickup. Only an acceptance unlocks pickup.

Waiting longer than `VERIFICATION_DELAY_MINUTES` (default 5) for the
pharmacy, the customer, or a re-scan is shown honestly as taking longer than
usual, with the activity line saying exactly who is being waited for. Every
step is in the order's event history. If the shop changes at the last moment
or the rider drops the order, the verification is forgotten: whoever collects
the medicine next scans what they actually collect.

The rider never sees a prescription in this flow either, and verification
changes nothing about the prescription gate: the accepting pharmacist still
checks the prescription before riders see a prescription order at all.

## Last-moment shop change and failed delivery

If the accepting shop cancels before pickup and another linked shop is left,
the customer keeps seeing, for the whole re-search:

> This shop could not give your medicine at the last moment. We are getting
> it from another nearby shop - about 10 more minutes.

The 10 is `REBROADCAST_EXTRA_MINUTES`, included in the revised estimate and
labelled as an estimate. The original delivery promise is never moved: if the
order passes it, the screen says so. If no shop is left, the order is
cancelled clearly, with the shop's reason.

If the rider has picked the medicine up but cannot hand it over (refused, no
answer, wrong address), the rider marks the delivery failed with a reason.
The order ends as `DELIVERY_FAILED`, the countdown stops, the medicine is
returned to the pharmacy, and nothing is charged — payment is only on
delivery. A failed delivery does **not** burn first-order free delivery,
because nothing was handed over or charged. The honest trade-off: a customer
who keeps refusing deliveries keeps the offer too, which is worth a manual
look if it ever happens in the pilot.

## Demonstrating it without a real pack

```bash
python barcodes.py demo-barcode MED-001
python barcodes.py demo-barcode MED-001 --svg test-med001.svg
python barcodes.py list
```

`demo-barcode` makes a clearly-TEST typed code (for example `TEST-MED001`),
maps it to that catalog medicine, and can write a printable Code 39 SVG label
marked TEST ONLY. Typing the code always works, whatever a camera can read.
To show the pharmacy-confirmation step instead, do not map the code first:
the rider types a TEST code the catalog has never seen, the pharmacy confirms
it, and the customer accepts. Batch and expiry are typed in a demo exactly as
a rider reads them off a real pack — use a clearly-TEST batch and a future
expiry month, never values presented as a real pack's.
