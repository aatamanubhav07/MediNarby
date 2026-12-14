# MediNearby API

API-first JSON: the website uses exactly these endpoints, and a Flutter / React
Native app can use the same backend with no changes. Base URL is your site,
e.g. `https://USERNAME.pythonanywhere.com`.

Errors are always `{"error": "human message", "code": "stable_id"}` — show
`error`, branch on `code` (`validation_error`, `prescription_required`,
`prescription_rejected`, `consent_required`, `scanner_unavailable`,
`no_pharmacies`, `unauthorized`, `forbidden`, `not_found`, `conflict`,
`account_exists`, `rate_limited`,
`too_large`, `barcode_mismatch`, `expired_medicine`,
`verification_required`). Money is integer paise. Prices, delivery fee and totals are
always decided by the server; clients send product ids and quantities only.
There is no stock/inventory/availability data anywhere in this API.

## Auth — login first, then the app

**Nothing but `/api/health` is public.** The catalog, config, alternatives,
pricing, orders and tracking all need a *customer* login; pharmacy and rider
endpoints need exactly that role. The website enforces the same wall on the
server: a visitor is sent only the customer login/signup screen, the
unlisted `/pharmacy` and `/rider` portals are never linked or hinted at
anywhere a customer can reach, a logged-in customer who opens one is sent
back to their own app (they never even see its login screen), and staff are
likewise kept in their own console. Portals carry `noindex` and are
disallowed in `robots.txt`; someone given or guessing a direct portal URL
while logged out sees a bare login box and no data.

Customers sign up with **name + mobile + password**. There is deliberately
**no OTP yet: real SMS OTP needs a paid SMS provider** (and DLT registration
in India), and a fake one would only pretend to verify a number. So the
mobile is unverified — which is why orders placed before accounts existed
are never handed to an account on the strength of the number alone (their
private tracking link plus a login on the same mobile still works), and why
a forgotten password is reset by the owner:
`python setup_users.py reset-customer 98XXXXXXXX`. Pharmacy/rider accounts
are created only by the owner (`setup_users.py`); there is no staff signup.

Passwords are scrypt-hashed. Web: server-side session in an HttpOnly cookie.
App: bearer token (hashed at rest, `API_TOKEN_DAYS` expiry, revoked by
logout) — send `Authorization: Bearer <token>`. Cookie state-changing
requests also need the `X-Requested-With: MediNearby` header; bearer requests
do not. Failed logins are rate-limited in the database (5 failures for one
account+IP, or 30 from one IP, inside 15 minutes → `429 rate_limited` until
the window passes) and every failure is generic, so a login screen never
reveals that an account exists or which kind it is.

Identity comes from the session, never the body: an order's mobile is the
account's mobile whatever checkout sends, first-order free delivery follows
the account, and tracking needs the owning customer.

| Method | Endpoint | Who | What |
|---|---|---|---|
| GET | `/api/health` | public | `{"status":"ok"}` — the only public endpoint |
| POST | `/api/auth/customer/signup` | public | `{name, mobile, password}` → 201 + cookie; `"client":"app"` → bearer token |
| POST | `/api/auth/customer/login` | public | `{mobile, password}` → cookie (or bearer with `"client":"app"`) |
| POST | `/api/auth/login` | pharmacy/rider | Cookie login `{username,password,role}` |
| POST | `/api/auth/token` | all three | `{mobile,password}` (customer) or `{username,password,role}` → `{access_token, token_type, expires_at, user}` |
| POST | `/api/auth/logout` | logged in | Revokes the presented cookie session or bearer token |
| GET | `/api/auth/me` | logged in | Current user (+ shop for pharmacies, + mobile for customers) |
| GET | `/api/config` | customer | Map centre, delivery rules, linked pharmacies, `ai_scanner_enabled`, prescription max age |
| GET | `/api/products?q=&category=&prescription=required\|not_required&limit=60&offset=0` | customer | Medicine library search (name/salt/brand/category). Blocked items included, `orderable:false` |
| GET | `/api/products/<id>/alternatives` | customer | Exact same salts+strengths+form, per-unit/pack savings |
| POST | `/api/delivery-pricing` | customer | `{items:[{product_id,quantity}]}` → exact subtotal/fee/total for this account, free reasons, `prescription_required` |
| POST | `/api/orders` | customer | Place order (below) → 201 `{order, tracking_url}`; with `"payment_method":"demo_upi_qr"` → 200 `{demo_payment}` and NO order yet |
| POST | `/api/demo-payments/<token>/success` | owning customer | Simulated demo success → order broadcast once, `payment_status:"demo_paid"` (no real money) |
| POST | `/api/demo-payments/<token>/fail` | owning customer | Simulated failure; nothing broadcast |
| POST | `/api/demo-payments/<token>/retry` | owning customer | Fresh demo QR/reference, re-quoted amount |
| POST | `/api/demo-payments/<token>/pay-on-delivery` | owning customer | Place the held order as Pay on Delivery instead |
| GET | `/api/customer/orders` | customer | This account's orders, newest first |
| GET | `/api/customer/orders/<id>` | owning customer | One own order, live status + rider GPS |
| POST | `/api/customer/orders/<id>/cancel` | owning customer | `{reason?}` before pickup → `CANCELLED` |
| POST | `/api/customer/orders/<id>/verification` | owning customer | MediNearby Verification: `{accept:true}` or `{accept:false, reason}`. No auto-accept |
| GET | `/api/track/<token>` | owning customer | Private token **plus** that customer's login. Never a prescription image |
| GET | `/api/pharmacy/orders` | pharmacy | Open proposals (verdict only, no image/phone) + own orders |
| POST | `/api/pharmacy/orders/<id>/accept` | pharmacy | First accept wins; Rx → `VERIFYING_PRESCRIPTION`, else `ACCEPTED` |
| POST | `/api/pharmacy/orders/<id>/decline` | pharmacy | Hide for this shop only |
| GET | `/api/pharmacy/orders/<id>/prescription-image` | accepting pharmacy only | Image bytes, audit-logged, no-store |
| POST | `/api/pharmacy/orders/<id>/verify-prescription` | accepting pharmacy | → `ACCEPTED` (riders) |
| POST | `/api/pharmacy/orders/<id>/reject-prescription` | accepting pharmacy | `{reason}` → `PRESCRIPTION_REJECTED`, never rebroadcast |
| POST | `/api/pharmacy/orders/<id>/cancel` | accepting pharmacy | `{reason}` before pickup: rebroadcast to other shops, or `CANCELLED` if none left |
| POST | `/api/pharmacy/orders/<id>/verification/confirm` | accepting pharmacy | `{confirm:true}` saves unknown barcode mappings, or `{confirm:false, reason}` |
| GET | `/api/rider/orders` | rider | Accepted orders + own. No prescription image/URL/verdict |
| POST | `/api/rider/orders/<id>/accept\|picked-up\|delivered` | rider | First rider wins; only the assigned rider moves it |
| POST | `/api/rider/orders/<id>/drop` | assigned rider | `{reason?}` before pickup → back to `ACCEPTED` |
| POST | `/api/rider/orders/<id>/verification` | assigned rider | `{items:[{product_id, barcode, batch, expiry}]}` — every item once; GS1 DataMatrix parsed on the server |
| POST | `/api/rider/orders/<id>/delivery-failed` | assigned rider | `{reason}` after pickup → `DELIVERY_FAILED`, medicine returned, nothing charged |
| POST | `/api/rider/orders/<id>/location` | assigned rider | `{lat,lng}` live GPS for the active order |

Order statuses: `SEARCHING → (VERIFYING_PRESCRIPTION →) ACCEPTED →
RIDER_ASSIGNED → PICKED_UP → DELIVERED`, or `UNAVAILABLE` (every shop
declined), `TIMED_OUT` (no accept in `SEARCH_TIMEOUT_MINUTES`, default
10, evaluated lazily on API reads), `CANCELLED` (customer any time before
pickup; accepting pharmacy before pickup with a reason — rebroadcast to
the other shops if any are left, never during a prescription check), or
`PRESCRIPTION_REJECTED`. An assigned rider may drop an order before
pickup; the customer sees `RIDER_CHANGED` / `PHARMACY_CHANGED` in the
event history. Cancelled/timed-out orders never burn first-order free
delivery, and neither does `DELIVERY_FAILED` (picked up, but the medicine
could not be handed over: reason required, medicine returned to the
pharmacy, nothing charged, countdown stopped).

**MediNearby Verification** (docs/VERIFICATION.md): `picked-up` answers
`409 verification_required` until the customer has accepted a verification
round. The rider scans every item (an ordinary barcode has no batch/expiry
in it, so those are read off the pack; a GS1 DataMatrix is parsed
server-side); a barcode mapped to a different medicine (`409
barcode_mismatch`) or an expired pack (`400 expired_medicine`) saves
nothing; an unknown barcode waits for the accepting pharmacy to confirm it
before any mapping is saved; the customer then accepts or rejects with a
reason, and a rejection means a new round. Every serialized order carries
`items[].product_id`, `verification` (`state` one of `not_started`,
`awaiting_pharmacy`, `awaiting_customer`, `rejected`, `accepted`; `round`,
`rejection_reason`, `submitted_at`, `accepted_at`, and items with name,
salt, dosage form, quantity, barcode, batch, `expiry` as `YYYY-MM`,
`near_expiry`, `barcode_matched`, `pharmacy_confirmed`, `scanned_at`),
`delivery_failure` (`{reason, at}` or null) and `last_moment_note`. A
last-moment shop change keeps its plain-English message in `activity` for
the whole re-search, with `REBROADCAST_EXTRA_MINUTES` (default 10) inside
the labelled estimate and `promise_at` unmoved.

Every serialized order also carries the server-computed scenario fields:
`promise_at`, `server_now`, `remaining_seconds` (negative once late — the
countdown's source of truth, so a phone clock cannot change it),
`delayed`/`delay` (stage thresholds in `.env.example`; past the 40
minutes, "Delayed by X min"), `estimate` (delayed, or re-searching after a last-moment shop change: typical time for
the stages still left, shop/rider distance included, minus real time in
this stage; extended in disclosed 5-minute steps if a stage outlasts
it), `activity` (what is happening now + last update), `outcome`,
`delivery` (time taken, on time or late), `gps_stale`, the cancel flags,
and timestamped `events` with details. `demo_order.py` is a shell-only
test helper for showing the countdown/delay without waiting; it has no
web route.

## Placing an order

No-prescription cart: JSON.

```json
{"customer": {"name": "…", "address": "…", "notes": "",
              "lat": 28.90, "lng": 76.61},
 "items": [{"product_id": 1, "quantity": 2}],
 "scheduled": {"repeat_every_days": 30, "next_date": "2027-01-15"}}
```

No phone number is sent — the account's mobile is used, and any phone in
the body is ignored. `scheduled` is optional and is a reminder/request only. If any item needs a
prescription, send **multipart/form-data** instead: field `order` = the JSON
above plus `"patient_name"` and `"prescription_consent": true`, and field
`prescription` = the photo (JPEG/PNG/WebP, max 8 MB). The scanner gate runs
before broadcast; a rejection is `422 prescription_rejected` with `reasons`.

## Flutter example

```dart
final base = 'https://USERNAME.pythonanywhere.com';
// Login first: everything below needs the customer bearer token.
final auth = await http.post(Uri.parse('$base/api/auth/token'),
    headers: {'Content-Type': 'application/json'},
    body: jsonEncode({'mobile': mobile, 'password': password}));
final token = jsonDecode(auth.body)['access_token'];
final res = await http.get(Uri.parse('$base/api/products?q=cetirizine'),
    headers: {'Authorization': 'Bearer $token'});
final products = jsonDecode(res.body)['products'];

final req = http.MultipartRequest('POST', Uri.parse('$base/api/orders'))
  ..headers['Authorization'] = 'Bearer $token'
  ..fields['order'] = jsonEncode(orderJson)
  ..files.add(await http.MultipartFile.fromPath('prescription', photo.path));
final placed = await http.Response.fromStream(await req.send());

// Pharmacy app
final login = await http.post(Uri.parse('$base/api/auth/token'),
    headers: {'Content-Type': 'application/json'},
    body: jsonEncode({'username': u, 'password': p, 'role': 'pharmacy'}));
final shopToken = jsonDecode(login.body)['access_token'];
final orders = await http.get(Uri.parse('$base/api/pharmacy/orders'),
    headers: {'Authorization': 'Bearer $shopToken'});
```

## React Native example

```js
const base = "https://USERNAME.pythonanywhere.com";
// Login first: everything below needs the customer bearer token.
const { access_token: token } = await (await fetch(`${base}/api/auth/token`, {
  method: "POST", headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ mobile, password }) })).json();
const auth = { Authorization: `Bearer ${token}` };
const { products } = await (await fetch(`${base}/api/products?q=cetirizine`,
  { headers: auth })).json();

const body = new FormData();
body.append("order", JSON.stringify(orderJson));
body.append("prescription", { uri: photo.uri, name: "rx.jpg", type: "image/jpeg" });
const placed = await fetch(`${base}/api/orders`,
  { method: "POST", headers: auth, body });

const { access_token } = await (await fetch(`${base}/api/auth/token`, {
  method: "POST", headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ username, password, role: "rider" }) })).json();
const orders = await (await fetch(`${base}/api/rider/orders`,
  { headers: { Authorization: `Bearer ${access_token}` } })).json();
```

Store tokens in the platform secure store (Keychain/Keystore), never in plain
storage, and never put a Gemini key in the app — scanning is server-side only.

## CORS

A native app needs no CORS. For a web app on another domain set
`CORS_ALLOWED_ORIGINS=https://your-domain` (exact origins, comma-separated).
Wildcard is ignored on purpose; credentials are only sent to named origins.

## Push notifications (FCM)

`POST /api/push/register` `{"token", "platform": "android", "app":
"customer"|"partner"}` and `POST /api/push/unregister` `{"token"}` — any
logged-in account, but the app must match the role (customer → `customer`,
pharmacy/rider → `partner`, else 403). Messages are data-only and carry
only `type` (`new_order`, `rider_order`, `order_update`, `verification`),
`order_code`, and `status` for customer updates — never a medicine,
prescription, address, mobile or amount; fetch the order from this API
with your own login. Full contract, triggers and limits:
`docs/PUSH_NOTIFICATIONS.md`.
