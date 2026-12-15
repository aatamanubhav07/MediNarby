# Push notifications (Firebase Cloud Messaging)

Polling rings the pharmacy page only while it is open. FCM is the other
half: a data-only, high-priority message that can wake a locked Android
phone so the partner app can ring for a new order and the customer app can
show an order update. In-app polling and ringing are unchanged and remain
the fallback. Backend code: `app/push.py`, hooks in `app/routes.py`,
tests in `tests/test_push.py` (mocked transport; no test touches the
network).

## It is off until the owner turns it on

Push needs one file the owner uploads himself, on the server only:

- `~/medinearby-mvp/firebase-service-account.json` — the Firebase
  service-account key (Firebase console → Project settings → Service
  accounts → Generate new private key), renamed to exactly that.
  `FIREBASE_SERVICE_ACCOUNT_FILE` can point elsewhere. The Firebase
  project id is read from the file itself; there is no second setting.
- It is in `.gitignore`, and must never be in code, a ZIP, git, a chat or
  a test. Anyone holding it can send pushes as MediNearby.

With no file, an invalid/incomplete file, or `cryptography` not installed
yet, push is silently disabled and the site behaves exactly as before —
nothing crashes. On PythonAnywhere the one new dependency is installed
with the rest:

```
workon medinearby-venv && pip install -r ~/medinearby-mvp/requirements.txt
```

`cryptography` (one well-known package with binary wheels) signs the
RS256 service-account JWT; that was chosen over the google-auth stack
because the JWT flow is small and standard, and one dependency is easier
to install and audit on a free host. It is imported lazily, so forgetting
the pip step costs push only, never the site. `requests` is used as-is, so
the PythonAnywhere proxy environment is honoured (`.googleapis.com` is on
the free-tier allowlist). The OAuth access token is cached until shortly
before it expires.

## Contract with the Android apps

Register after login and whenever FCM rotates the token (cookie auth also
needs `X-Requested-With: MediNearby`; bearer does not):

```
POST /api/push/register    {"token": "<FCM token>", "platform": "android",
                            "app": "customer" | "partner"}
  -> 200 {"status": "registered"}
POST /api/push/unregister  {"token": "<FCM token>"}
  -> 200 {"status": "unregistered"}
```

Any logged-in role, but the app must match it: customer → `customer`,
pharmacy/rider → `partner`, otherwise 403. Tokens are validated loosely
(non-empty, no whitespace, sane length) because FCM token shapes change.
A token belongs to exactly one user: re-registering it reassigns it, so a
phone that changed hands or switched from the pharmacy login to the rider
login rings only its current owner. Unregister deletes only your own
token. Logout deliberately leaves tokens in place (native unregister on
logout is unreliable); the next login's re-register reassigns them. The
limit of that choice: a logged-out phone can still be rung for its last
account until someone logs in on it again or the token goes stale
(90 days without a refresh) or FCM reports it dead.

## Payloads carry almost nothing, on purpose

Data-only (no `notification` block — the app builds its own alarm),
`android.priority: "HIGH"`, collapse key `<type>-<order_code>` so a newer
status replaces an undelivered older one:

| type | to | data | TTL |
| --- | --- | --- | --- |
| `new_order` | linked pharmacies that have not declined | `type`, `order_code` | 600s |
| `rider_order` | all riders | `type`, `order_code` | 600s |
| `order_update` | the owning customer | `type`, `order_code`, `status` | 3600s |
| `verification` | the owning customer | `type`, `order_code` | 3600s |

Never a medicine name, prescription detail, customer name/mobile/address
or an amount. FCM is only a wake-up bell; the app fetches the real order
from this server with its own login, so every existing wall still applies.

## Triggers (all after the database commit)

- `new_order`: pay-on-delivery order created; demo-payment success or
  pay-on-delivery chosen from a demo attempt (only when that call actually
  created the order, so an idempotent repeat rings nobody); last-moment
  pharmacy cancellation rebroadcast, to the remaining shops only.
- `rider_order`: a pharmacy accepts a no-prescription order; a pharmacist
  verifies a prescription (never before); a rider gives an order back, to
  every rider except that one.
- `order_update`: pharmacy found (`ACCEPTED` / `VERIFYING_PRESCRIPTION`),
  `PRESCRIPTION_REJECTED`, `RIDER_ASSIGNED`, `PICKED_UP`, `DELIVERED`,
  `DELIVERY_FAILED`, `CANCELLED` (customer or pharmacy), `UNAVAILABLE`
  (last shop declined), back to `SEARCHING` after a shop change, back to
  `ACCEPTED` after a rider drop, and `TIMED_OUT` — the lazy timeout pushes
  once, on the call that actually ends the order, never on every read.
- `verification`: the barcode card starts waiting for the customer's
  accept, whether the rider's matched scan went straight there or the
  pharmacy first confirmed an unknown barcode.

Not pushed, deliberately: a verification waiting for the *pharmacy* (no
contract type for it; the open console already shows it), GPS movement,
delay/countdown changes (computed on read, not transitions), and a
decline while other shops are still searching.

## Failure behaviour and limits

- A push failure can never fail or roll back an order: every trigger
  catches everything and logs the type and error class/HTTP status only —
  never a token or secret.
- Sending is inline and synchronous with a 5-second timeout per device.
  Simple, deterministic and right for a handful of pilot shops/riders;
  the cost is that an order request can wait a few extra seconds while
  FCM is slow (at most one timeout per registered device, plus one OAuth
  call when the cached token has expired). If the pilot grows, move
  `_send` behind a queue/thread then — not before it is needed.
- Tokens FCM blames itself are pruned: `UNREGISTERED`,
  `SENDER_ID_MISMATCH`, a 404 `NOT_FOUND`, or `INVALID_ARGUMENT` about the
  registration token. A bare 400 about the message prunes nothing, so a
  payload bug cannot wipe every device. Tokens unrefreshed for 90 days are
  neither sent to nor kept.
- Delivery is not guaranteed by FCM: a phone that is off, force-stopped,
  in aggressive battery saving, or without Google Play services may get
  the alarm late or not at all (and a `new_order` older than its 10-minute
  TTL is dropped by FCM on purpose). The app must still poll on open, and
  the shop should keep the partner app exempt from battery optimisation.
  High-priority data messages that never show a notification can also be
  deprioritised by FCM over time — the Android side must always surface
  one.
- One server, one Firebase project: both Android apps must be registered
  in the project the service-account file belongs to.
