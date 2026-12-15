# MediNearby — All-Features MVP

Hyperlocal medicine delivery for the Rohtak, Haryana pilot: a customer orders
from the app's medicine catalog, the order is proposed to every linked
neighbourhood chemist at once, the first pharmacy with the medicine accepts
it, a rider picks it up from that shop and delivers it, and the customer
tracks it live on a map. Estimated delivery: about 40 minutes.

**Features:**

1. **Medicine library** — 196 seeded items (108 no-prescription, 85
   prescription-required, 3 blocked controlled), search by name/salt/brand/
   category, every medicine badged, CSV import for a full licensed library
2. **Generic salt-matching** — exact salts + strengths + form, per-unit savings,
   customer chooses, never auto-substituted
3. **Strict prescription scanner** — local AI-image/duplicate checks always,
   optional Gemini AI extraction, and the accepting pharmacist must verify
   before a rider is called. **No scanner is 100%** (docs/SCANNER.md)
4. **📋 Prescription Option ( Scheduled Meds)** — prescription upload plus an
   optional scheduled-repeat reminder/request (nothing auto-dispensed)
5. Broadcast delivery: all linked pharmacies ring full-screen, first accept
   wins, rider pickup/drop, live GPS map tracking, pay on delivery, server
   countdown with honest delay/cancellation/timeout scenarios
6. **MediNearby Verification** — the rider scans every pack's barcode, batch
   and expiry at the pharmacy; a wrong or expired medicine is blocked, an
   unknown barcode is confirmed by the pharmacy before it is mapped, and
   the customer has 3 minutes to confirm; silence is recorded as a
   timeout, never an acceptance, and only then may the rider leave
   (docs/VERIFICATION.md). Map pin optional (complete address is enough);
   pharmacy owners can turn order alerts off (orders still show quietly)
7. **App-ready** — API-first JSON, bearer tokens, installable PWA; a Flutter /
   React Native app can use the same backend (docs/API.md)

No WhatsApp ordering, no free doctor consultations, no AI agents/chatbot, no
online payment, no stock database.

> **Before any real sale:** the seed is not every medicine in India, prices are
> TEST prices, and a registered pharmacist must verify classification/packs/
> prices. Schedule H1 doorstep delivery and in-app prescription upload need
> Haryana drugs controller / lawyer confirmation (docs/MEDICINE_LIBRARY.md,
> docs/SCANNER.md). Gemini's free tier is for test prescriptions only.

## The core idea: no stock database

Pharmacy owners will not share their stock, so MediNearby never asks for it.

- The **master catalog** (medicine names + prices) lives in the app. That is
  not stock: there are no quantities, no per-shop list, no stock checking
  anywhere in the code or database.
- **Orders** are stored — tracking, riders and history need them.
- When a customer orders, the proposal goes to **all linked pharmacies**.
  Each owner answers the only question that matters: is this medicine
  available at my shop? **Do Not Accept** hides it for that shop only.
  The **first Accept wins** (one atomic SQL update — a late tap gets a clean
  "no longer open", never a double order), and accepting means the medicine
  is available at the catalog price shown. The pharmacy never enters a price.
- A no-prescription order goes **straight to the riders** on acceptance. A
  prescription order is held: only the accepting pharmacist sees the image
  (authenticated, audit-logged) and must verify it first; rejection ends the
  order and is never rebroadcast. Riders never see a prescription.
- If every linked pharmacy declines, the customer is told clearly that the
  medicine was not available nearby, instead of waiting forever. If no
  pharmacy is linked yet, orders are blocked with a clear message.

## Delivery pricing

Applied **only on the server** — the browser sends product ids and quantities,
and any client-sent price, fee or total is ignored:

- **Rs. 20** delivery normally
- **FREE** when the medicine subtotal is **Rs. 200 or more**
- **FREE on the customer's first order**

"First order" is judged by the **logged-in account** (and its account
mobile, so an order placed before accounts existed still counts) — never by
a phone number typed at checkout, which the server ignores. An earlier order
that ended unavailable does not count, so a customer never loses free
delivery because no pharmacy had the medicine. Order creation is serialised
in the database, so two simultaneous first orders cannot both claim it.

Checkout asks the server for the exact pricing whenever the cart changes, and
labels *why* delivery is free. That preview returns pricing only.

## How it works

One Python (Flask) backend serves the pages, the JSON API and a real SQL
database (SQLite). Every role reads and writes the **same database** — there
is no demo/localStorage state anywhere.

- **Order state machine (server-side):**
  `SEARCHING → (VERIFYING_PRESCRIPTION →) ACCEPTED → RIDER_ASSIGNED →
  PICKED_UP → DELIVERED` (or `UNAVAILABLE` / `TIMED_OUT` / `CANCELLED` /
  `DELIVERY_FAILED` / `PRESCRIPTION_REJECTED`). Each step is a
  conditional SQL update, so skipped steps, double-clicks, two pharmacies
  accepting one proposal and two riders grabbing one order are all rejected.
- **Many pharmacies, many riders:** every shop has its own login, name,
  address and map pin, added with `setup_users.py`. A shop only ever sees open
  proposals and its own orders; the customer's phone number is shared with a
  shop or rider only after they are actually handling the order.
- **Pharmacy order alert:** a proposal takes over the full screen, rings
  (WebAudio) and vibrates (`navigator.vibrate` where supported). The owner
  taps **Enable order alerts** once, because browsers block sound before any
  interaction. **The page must stay open** — a website cannot ring a closed
  phone; that needs a future app / web-push step.
- **Login first, three separate walls (server-side):** a visitor is sent
  only the branded customer login/signup screen — no catalog, no app markup,
  and the catalog/config/pricing/alternatives/order/tracking APIs all answer
  401 (only `/api/health` is public). Customers sign up with name + mobile +
  password and get My orders; the unlisted pharmacy/rider portals are never
  linked or hinted at in the customer app, are `noindex`, show a logged-out
  visitor a bare login box, and send a logged-in customer straight back to
  their own app. Staff are kept in their own console the same way. Scrypt
  hashes, server-side sessions, DB-backed login rate limiting (5 failures /
  15 minutes), generic errors, **no default passwords**, no staff signup —
  you create staff accounts with `setup_users.py`.
- **Customer tracking:** My orders, or the private 256-bit tracking link
  **plus** that customer's login; another account gets a plain 404. While the
  order is searching, no shop is shown; the shop pin appears on acceptance.
- **Live updates:** dashboards and the tracking page poll every 3 seconds.
  For a small pilot this is simpler and more reliable than websockets, and it
  survives refreshes and flaky networks.
- **Map:** Leaflet + OpenStreetMap (free, no API key, attribution included).
  The customer drops a delivery pin (GPS or tap the map). While a rider has an
  active order, their phone sends real GPS (`watchPosition`, throttled to
  every 5 seconds) and the customer's pin moves. If location is denied,
  delivery still works — only the live pin is missing.

## Run it on Windows

You need Python 3.11 or newer from <https://www.python.org/downloads/>
(tick **"Add python.exe to PATH"** during install).

Unzip the project, open **PowerShell** inside the `medinearby-mvp` folder
(Shift + right-click in the folder → "Open PowerShell window here"), then:

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python setup_users.py
python run.py
```

`setup_users.py` opens a small menu: **1) Add a pharmacy, 2) Add a rider,
3) List accounts, 4) Reset a customer password, 5) Done.** Add as many pharmacies and riders as you want,
one at a time. For a pharmacy it asks the shop name, address, shop
coordinates (long-press / right-click the shop in Google Maps and copy the
numbers, e.g. `28.8955, 76.6066`), owner name, login username and password.
Passwords are typed hidden and stored only as hashes. Run it again any time
to add a shop, update one (same username), or reset a password.

Then open <http://127.0.0.1:5000> in your browser.

Next time, you only need:

```powershell
.venv\Scripts\activate
python run.py
```

### Test the full flow (5 minutes)

Add **two** test pharmacies and one rider in setup, so you can see the
broadcast work. Each login needs its own browser window that does not share
cookies — a normal window, an Incognito/Private window, and a second browser
or phone. **Login comes first for everyone:** the customer creates an account
(name + mobile + password) before the app opens at all, and never sees a link
or hint to the pharmacy/rider portals — those are private direct links you
give out yourself, `noindex`, and a logged-in customer who opens one is sent
straight back to their own app. No OTP yet: real SMS OTP needs a paid SMS
provider, so a forgotten customer password is reset with
`python setup_users.py reset-customer 98XXXXXXXX`.

1. **Pharmacy A and B** — <http://127.0.0.1:5000/pharmacy> in two separate
   windows: log in and tap **Enable order alerts** on both.
2. **Customer** — <http://127.0.0.1:5000/> : create an account (name, a
   real-format 10-digit mobile number, password), then add 2 items and the address. Watch the delivery charge:
   FREE on the first order. Tap the map to place the delivery pin,
   **Place order**. You land on your live tracking page ("sent to the linked
   pharmacies"). Keep it open.
3. **Both pharmacy screens ring full-screen.** Tap **Do Not Accept** on A —
   it disappears only there. Tap **Accept** on B.
4. **Rider** — <http://127.0.0.1:5000/rider> : the order is already there,
   pickup = shop B, drop = the customer. **Accept delivery**, allow location
   access — your real position shows as the blue pin on the customer's map.
   Then **MediNearby Verification**: scan or type each pack's barcode with
   its printed batch and expiry (for a demo, `python barcodes.py
   demo-barcode MED-001` gives a clearly-TEST code; an unmapped TEST code
   shows the pharmacy-confirmation step). Pickup stays blocked until the
   customer reviews and accepts it — then **Picked up** and
   **Mark delivered**.
5. Watch the customer page through all of it: every status, the shop pin and
   the rider pin update by themselves, with no refresh. A second small order
   from the same number now shows Rs. 20 delivery; Rs. 200+ of medicines is
   FREE again.

Then test a prescription order: search **Cetzine**, add it, and the
**📋 Prescription Option ( Scheduled Meds)** section asks for a prescription
photo + consent (use a clearly fake test photo you make yourself, never a real
patient's on a free AI tier). The accepting pharmacy — and only that pharmacy —
sees the image and must **Verify prescription** before the rider gets the order.
Also try **Same salt options** on Combiflam or Telma-AM.

### Run the automated tests

```powershell
python -m unittest -v
```

The tests cover the delivery rules and broadcast flow, catalog counts/badges/
blocked items, exact salt-matching, local scanner synthetic images (AI markers,
C2PA, screenshot, corrupt, blank, camera-like), mocked AI rules (mismatch,
missing fields, medicine not on prescription, old/future dates), pharmacist-only
image access, verify-before-rider, rejection not rebroadcast, duplicate reuse,
bearer auth + revoke, CSV validation, PWA, the exact Scheduled Meds title, and
safe migration of both older databases.

## Configuration

Copy `.env.example` to `.env` to change the delivery fee, free-delivery
threshold, map centre, port, etc. **Pharmacies are not configured there** —
shops are added with `setup_users.py`. `GEMINI_API_KEY` is optional: without it
local scanner checks + pharmacist manual verification run and the site says AI
is off. The seed library (`app/data/medicine_catalog.json`) has **test prices**;
verify it with a pharmacist or load a licensed library with
`python import_catalog.py` before any real pilot (docs/MEDICINE_LIBRARY.md).

**Upgrading:** an existing database (single-pharmacy, delivery-only,
design+login, or order-scenarios) is
migrated automatically — order ids, tracking links and statuses are kept, the
12 old test items are deactivated so they never linger as orderable duplicates
(old orders keep their snapshots), and the 196-item library is seeded without
overwriting pharmacist-edited rows. An old single-pharmacy login has no shop
details, so run `python setup_users.py` once. Test data only? Deleting
`medinearby.db` and starting fresh is equally fine.

## Project structure

```
medinearby-mvp/
  run.py              start the server
  setup_users.py      add pharmacies + riders / reset passwords (menu)
  requirements.txt    Flask, Pillow, requests
  import_catalog.py   load a licensed library CSV (+ catalog_template.csv)
  barcodes.py         shell-only catalog barcode mappings + TEST demo codes
  demo_order.py       shell-only countdown/delay demo for your own test order
  add_product_photo.py  import our own shop pack photos (docs/PRODUCT_PHOTOS.md)
  tools/              make_pack_images.py = original pack illustrations
  docs/               API, verification, scanner, medicine library, product photos, app/PWA
  .env.example        configuration template (copy to .env)
  app/
    __init__.py       app factory, security headers
    config.py         environment / .env settings
    db.py             SQLite schema, legacy migration, connections
    catalog.py        medicine library + salt-matching (data/ = 196-item seed)
    scanner.py        strict prescription scanner (never approves; pharmacist does)
    catalog_import.py CSV library validation/import
    auth.py           password hashing, sessions, role guard, shops
    orders.py         validation, pricing rules, proposals, state machine
    verification.py   MediNearby Verification (barcode/batch/expiry, GS1)
    routes.py         pages + JSON API
    templates/        customer, tracking, pharmacy, rider pages
    static/css/       one stylesheet, mobile-first
    static/js/        common helpers + one file per page
  tests/              automated end-to-end + migration tests
```

## Deploying later (when real pharmacies say yes)

**First live test: PythonAnywhere (free).** Follow
`DEPLOY_PYTHONANYWHERE.md` step by step; `pythonanywhere_wsgi.py` is the
ready-made WSGI file to paste into the Web tab. Nothing is deployed until
you create the account and do those steps.

For a later paid/production host you will need:

1. **A backend host account** — for example Render, Railway or Fly.io.
   Netlify/Vercel alone are not enough for this app: they host static sites,
   and MediNearby needs a running Python server plus a persistent database.
2. **Persistent storage** — either a persistent disk for the SQLite file, or
   move to hosted Postgres. All SQL lives in `app/db.py` and the route/order
   modules as plain SQL, so this is a contained change, not a rewrite.
3. **HTTPS** (the hosts above provide it) — browsers only allow GPS on HTTPS
   sites, so live rider tracking needs it. Then set `COOKIE_SECURE=true`,
   `HOST=0.0.0.0`, and the host's `PORT`.
4. A production server (`pip install gunicorn`, run `gunicorn run:app`) and
   accounts created interactively with `python setup_users.py` — passwords
   never in code, `.env` or git.
5. Optionally, a domain name.

## Honest limits of this MVP

- **The pharmacy alert needs the page open.** Sound also needs one tap on
  "Enable order alerts", and vibration depends on the browser. Ringing a
  closed phone needs a future app / web-push step — that is the single
  biggest real-world gap to close after the pilot proves the flow.
- **No real online payment.** Checkout offers Pay on Delivery, or a clearly
  labelled **Demo UPI QR** for demonstrations: "Demo payment - no real money
  will be charged". The QR is generated locally and encodes only harmless
  demo text (amount + random demo reference) - it is not a UPI payment code,
  cannot be paid, and no UPI ID, PIN or card is ever asked for. The order is
  sent to pharmacies only after a simulated demo success; a simulated
  failure broadcasts nothing. A real gateway (for example Razorpay) needs
  business KYC and is a later step.
- **Seed library, test prices, legal checks pending.** Not every medicine in
  India; a pharmacist must verify classification/packs/prices, shops must agree
  catalog prices, and H1 delivery / app upload need Haryana drugs controller
  confirmation. The scanner can be beaten by print-then-photo — the pharmacist
  check is the real gate, and Gemini free tier is test-prescriptions only.
- **Verification proves only what the data allows.** An ordinary barcode
  has no batch or expiry in it (the rider reads those off the pack), there
  is no free complete Indian barcode database, and an unknown barcode means
  nothing until the pharmacy confirms it. A rider typing values dishonestly
  is an operations problem, not one a barcode can solve — the customer
  review and the event history are the record (docs/VERIFICATION.md).
- **No shop open/closed hours yet.** A searching order closes honestly as
  timed out, but proposals still go to closed shops until hours exist.
- **Every order goes to every linked pharmacy** — no distance filtering yet.
  Right for a few Rohtak shops; add a radius when the pilot grows.
- **GPS needs permission and, once deployed, HTTPS.** On `127.0.0.1` it works
  for testing. If the rider denies location, statuses still update live.
- **First rider to accept wins**, no rider notifications/SMS yet — dashboards
  update while open.
- **No SMS OTP yet** — real OTP needs a paid SMS provider (and DLT
  registration), so a customer's mobile is unverified and a second SIM would
  look like a new customer. Forgotten passwords are reset by the owner
  (`python setup_users.py reset-customer 98XXXXXXXX`). Anyone given or
  guessing a direct portal URL while logged out sees only a login box.
- SQLite is right for a small pilot. Heavy traffic is the point to move to
  Postgres, not before.
