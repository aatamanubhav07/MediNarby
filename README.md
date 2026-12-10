# MediNearby — Python (Flask + SQLite) version

AI hyperlocal medicine & delivery ecosystem — Rohtak demo.
**Python (Flask + SQLite) is the backend. HTML / CSS / JavaScript
(React + Leaflet) is the UI.** No MySQL, no Firebase, no Twilio,
no payments, no real SMS.

## What the Python backend actually does

| Feature | Where it happens |
| --- | --- |
| Demo OTP send / verify | `medinearby/auth.py` — 6-digit code, SHA-256 hash stored in SQLite, 5-min expiry, max 5 wrong tries, 60-second resend wait. No SMS is sent; the code is returned in the dev response so it can be tested. |
| Pharmacies nearby | `medinearby/geo.py` — haversine distance in Python, sorted nearest-first. |
| Medicine / salt-substitute search | `medinearby/database.py` + `medinearby/seed.py` — 8 medicines with brand price vs generic (salt substitute) price, read from SQLite; each of the 4 pharmacies stocks its own copy (32 rows), so each shop has its own stock. |
| Orders | `app.py` — prices taken from SQLite, order saved in SQLite, 4-digit delivery OTP + pickup OTP generated, 6-step flow (placed → accepted → en route → at pharmacy → picked up → delivered). |
| Frontend | `templates/index.html` — the existing single-file React/Leaflet app (sign-in wall, Pharmacy Map, Medicine & Salt Substitute Finder, Prescription Scanner, Live Order Tracker, floating Cart bottom-left, Ask MediNearby bottom-right, location prompt after login). Flask serves it at `/`. |

## Project structure

```
medinnearby-python/
├── app.py                    # Flask app, entry point, all routes / APIs
├── medinearby/
│   ├── __init__.py
│   ├── database.py           # sqlite3, creates medinearby.db + tables
│   ├── seed.py               # Rohtak pharmacies + medicines + demo order
│   ├── auth.py               # demo OTP: generate, hash, expiry, attempts
│   └── geo.py                # haversine distance, nearby pharmacies
├── templates/
│   └── index.html            # existing HTML/CSS/JS/React/Leaflet UI
├── requirements.txt          # Flask + gunicorn (production server)
├── wsgi.py                   # WSGI entry point for PythonAnywhere / any WSGI host
├── .gitignore
└── README.md
```

Database tables (SQLite, file `medinearby.db`, created on first run):
`users`, `sessions`, `otps`, `pharmacies`, `medicines`, `orders`, `riders`,
`reviews`, `notifications`.

## How to run

```bash
cd medinnearby-python
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Then open **http://127.0.0.1:5000** in a browser.
The database file `medinearby.db` is created automatically and seeded
with 4 Rohtak pharmacies (Apollo, MedPlus, Jan Aushadhi, Sanjivani)
and 8 medicines (including Telma 40 — brand ₹245, generic Telmikind 40 ₹65),
each pharmacy holding its own copy of the 8 (32 medicine rows).

**Prescription scanner:** the scanner and bill-image reader run through the
Flask server (`POST /api/scan-image`), which calls Groq vision with the key
kept server-side. Set the key before starting the server — either export
`GROQ_API_KEY` in your shell, or copy `.env.example` to `.env` and put the
real key in it (`.env` is gitignored, so it never gets pushed to GitHub).
Without a key the scanner replies that it is not set up; everything else
in the app still works.

## Deploying (free)

The app is already deployment-ready: `wsgi.py` exposes the Flask app for
any WSGI host, `gunicorn` is in `requirements.txt`, and the Groq key is
already read from the `GROQ_API_KEY` environment variable (no code change
needed for that).

**PythonAnywhere (Beginner, free) — recommended for this app.** One web
app at `yourname.pythonanywhere.com`, 512 MB disk, 100 CPU-seconds a day,
no card needed, and the app never sleeps. Files persist, so the SQLite
database (`medinearby.db`) survives restarts — that is the reason it beats
Render's free tier for MediNearby. Two catches: the free web app stops after
1 month unless you renew it (one click, "Run until 1 month from today"),
and free accounts can only reach allowlisted sites, so the Groq scan
(`api.groq.com`) may not work there — everything else will. Steps: sign
up → Web tab → Add a web app → Flask → clone/upload this project →
set `GROQ_API_KEY` in the Web tab's environment variables (or upload a
`.env` file) → Reload.

**Render (free) — works, but your data will not last.** Free web service,
512 MB RAM, deploys from GitHub, sleeps after 15 minutes idle (about a
minute to wake). The catch: Render's filesystem is ephemeral — "any
changes to your web service's filesystem (uploaded images, local SQLite
databases, etc.) are lost every time the service redeploys, restarts, or
spins down" — and free services cannot attach a persistent disk. So every
pharmacy, rider and order added would vanish on restart. Fine for a demo
that re-seeds itself; useless for real records. Its free Postgres also
expires after about 90 days. Start command: `gunicorn wsgi:application`.

**Not suitable:** Netlify / Vercel static hosting (no Python server, so
the backend never runs and the app falls back to per-browser demo data).

## API list

| Method & path | What it does |
| --- | --- |
| `GET /` | Serves the frontend (`templates/index.html`). |
| `GET /api/health` | `{"ok": true, "status": "up", "medicines": 32}` (8 medicines × 4 pharmacies) |
| `POST /api/scan-image` | Body `{"image": "data:image/jpeg;base64,...", "mode": "prescription" | "bill"}` → `{"ok": true, "content": "..."}`. Reads the image with Groq vision on the server (key from `GROQ_API_KEY`, never in the page). Prescription mode returns the scanned JSON text; bill mode returns plain-text lines. 503 if no key is set. |
| `POST /api/auth/send-otp` | Body `{"phone": "9812012345", "role": "customer"}` → `{"ok": true, "demo_otp": "123456", "expires_in": 300}`. Demo only — no SMS. With `"role": "pharmacy"` or `"rider"` plus a `"name"`, the name + phone must match a registered pharmacy/rider or it returns 400 ("wrong pharmacy name or phone number" / "wrong rider name or phone number"). |
| `POST /api/auth/verify-otp` | Body `{"phone": "9812012345", "otp": "123456"}` → `{"ok": true, "token": "...", "role": "customer"}`. |
| `POST /api/register/pharmacy` | Body `{"password": "PYTHONPROJECT", "name": "...", "address": "...", "phone": "9812012345"}` (optional `lat`/`lng`) → `{"ok": true, "pharmacy": {"id": "PH-105", ...}}`. Wrong password → 403. |
| `POST /api/register/rider` | Body `{"password": "PYTHONPROJECT", "name": "...", "phone": "9812012345", "vehicle_name": "Activa", "vehicle_number": "HR-12-AB-1234"}` → `{"ok": true, "rider": {"id": "RD-101", ...}}`. Wrong password → 403. |
| `GET /api/pharmacies?lat=28.8955&lng=76.6066&radius_km=4.5` | Pharmacies within the radius, nearest first, each with `distance_km`. With no `lat`/`lng` it returns all open pharmacies with `distance_km: null`. |
| `GET /api/medicines?q=Telma` | Medicines matching name / salt / generic name, with `generic_saving`. Also `?category=Antibiotics` and `?pharmacy_id=PH-102` (each pharmacy has its own stock). |
| `POST /api/medicines` | Add a medicine to a pharmacy: `{"pharmacy_id", "name", "salt", "batch", "expiry", "mrp", "stock"}` (+ optional `generic_name`, `generic_price`, `category`, `pack_size`) → `{"ok": true, "medicine": {...}}` with a random `MED-xxxxx` id. |
| `PATCH /api/medicines/<id>/restock` | `{"qty": 25}` adds stock (1–1000), unchanged. |
| `PATCH /api/medicines/<id>/stock` | `{"qty": 5}` adds, `{"qty": -3}` removes; 400 if stock would go below 0. |
| `POST /api/medicines/bill-match` | Body `{"text": "Telma 40 Tablet x2\nDolo 650..."}` → `{"matches": [{"medicine_id", "name", "qty", "matched_text"}], "unmatched": [...]}`. Matches bill **text** only — a bill image is first read by `POST /api/scan-image`, then the text goes to this endpoint. |
| `GET /api/medicines/monitoring?pharmacy_id=PH-101` | `{"expiring": [...], "low_stock": [...]}` — expiring within 30 days (already-expired included, with `days_to_expiry` and `expired`), low stock is stock < 15. |
| `POST /api/orders` | Body `{"phone": "9812012345", "pharmacy_id": "PH-101", "items": [{"medicine_id": "MED-104", "qty": 1, "use_generic": true}]}` (+ optional `customer_name`, `customer_lat`, `customer_lng`) → `{"order_id": "MN-12345", "total": 65, "delivery_otp": "4928", "pickup_otp": "1234", "step": 1}`. Items are stored with `medicine_id` and `salt`. |
| `GET /api/orders?pharmacy_id=&rider_id=&phone=&status=` | Filtered orders (`status`: placed / accepted / cancelled / delivered / all), each with parsed `items`, `pharmacy_name`, `pickup_otp`, `rider_id`/`rider_name`, `status`, cancel fields. |
| `GET /api/orders/<id>` | One order, same enriched shape (e.g. the seeded demo order `MN-88412`). |
| `PATCH /api/orders/<id>` | `{"step": 2}` — step can now be 1–6. |
| `POST /api/orders/<id>/accept` | Pharmacy accepts a step-1 placed order → step 2, status `accepted`, assigns the rider with the fewest active orders, notifies rider + customer. `{"ok": true, "order": {...}, "rider": {"id", "name", "phone"} or null}`. |
| `POST /api/orders/<id>/cancel` | Body `{"reason": "Out of stock" | "Expired Medicines" | "Others", "note": "..."}` — `note` is required for "Others". Returns the order plus `recommended_pharmacy` (nearest other pharmacy with stock for an item). |
| `POST /api/orders/<id>/reorder` | Body `{"pharmacy_id": "PH-102"}` — new order at that pharmacy with the same items (matched by medicine name; unfulfillable items skipped; 400 if none can be fulfilled). |
| `POST /api/orders/<id>/rider-step` | Body `{"step": 3..6, "pickup_otp": "...", "delivery_otp": "..."}` — forward by exactly +1 only; step 4 needs the pickup OTP, step 6 the delivery OTP (wrong OTP → 401); step 5 decrements stock; step 6 sets status `delivered`. |
| `POST /api/orders/<id>/scan` | Body `{"medicine_id": "MED-104"}` or `{"name": "Telma"}` → `{"correct": true/false, "expired": true/false, "scanned": [...], "scanned_count": n, "total_count": n, "message": "..."}`. A wrong medicine returns `ok: true, correct: false`, not an error. |
| `POST /api/orders/<id>/review` | Body `{"rating": 1..5, "comment": "..."}` — only for a delivered (step 6) order with a rider. |
| `GET /api/riders` | All riders with `rating_avg` and `rating_count`. |
| `GET /api/riders/<id>` | One rider with `rating_avg`, `rating_count` and `reviews` (order id, customer name, rating, comment — no customer address/phone/location). |
| `GET /api/notifications?phone=&role=&target_id=` | Newest first, max 50. |
| `POST /api/notifications/<id>/read` | Marks a notification read. |

## The 6-step order flow

1. **placed** — customer checks out (`POST /api/orders`, step 1, `pickup_otp` + `delivery_otp` generated).
2. **accepted** — pharmacy accepts (`POST /api/orders/<id>/accept`); the least-busy rider is assigned; rider + customer are notified.
3. **rider en route to pharmacy** — rider moves the order (`POST /api/orders/<id>/rider-step {"step": 3}`); customer + pharmacy are notified.
4. **rider at pharmacy** — rider enters the pickup OTP (`{"step": 4, "pickup_otp": "1234"}`); wrong OTP → 401.
5. **picked up / en route to customer** — stock is decremented in SQLite for each item; customer is notified.
6. **delivered** — rider enters the delivery OTP (`{"step": 6, "delivery_otp": "4928"}`); status becomes `delivered`, `completed_at` is set, customer is notified. The customer can then review the rider (`POST /api/orders/<id>/review`).

A pharmacy can cancel an order that is not already cancelled/delivered (`POST /api/orders/<id>/cancel`); the reply suggests the nearest other pharmacy that has stock for an item, and the customer can reorder there (`POST /api/orders/<id>/reorder`). The rider/shopkeeper can scan each medicine against the order before handover (`POST /api/orders/<id>/scan`), which checks it belongs to the order and is not expired.

## Honest demo limits (unchanged)

- **OTP is demo-only — no SMS is sent.** The 6-digit code is returned in the API response so it can be tested, and only its SHA-256 hash is stored.
- **Bill-image reading goes through the Flask server** (`POST /api/scan-image`, Groq vision with the key server-side). The Python `/api/medicines/bill-match` endpoint only matches bill *text* against the medicine list; it never sees an image.
- **No real payments, no real SMS, no MySQL** — Flask + SQLite only, Semester 1 scope.

Try it with curl (server must be running):

```bash
curl http://127.0.0.1:5000/api/health
curl "http://127.0.0.1:5000/api/pharmacies?lat=28.8955&lng=76.6066&radius_km=4.5"
curl "http://127.0.0.1:5000/api/medicines?q=Telma"
curl -X POST http://127.0.0.1:5000/api/auth/send-otp \
  -H "Content-Type: application/json" \
  -d '{"phone": "9812012345", "role": "customer"}'
# copy the demo_otp from that reply, then:
curl -X POST http://127.0.0.1:5000/api/auth/verify-otp \
  -H "Content-Type: application/json" \
  -d '{"phone": "9812012345", "otp": "PASTE_CODE_HERE"}'
curl -X POST http://127.0.0.1:5000/api/orders \
  -H "Content-Type: application/json" \
  -d '{"phone": "9812012345", "pharmacy_id": "PH-101", "items": [{"medicine_id": "MED-104", "qty": 1, "use_generic": true}]}'
```

## Frontend wiring (UI calls the Python backend)

When the app is served from Flask (`python app.py`, open
http://127.0.0.1:5000), the UI in `templates/index.html` calls the
APIs above instead of using only its built-in demo data:

| UI action | Call the UI makes | What the server returns |
| --- | --- | --- |
| Sign-in: "Send OTP" | `POST /api/auth/send-otp` | `demo_otp` — shown in the amber DEMO OTP box, as before |
| Sign-in: "Verify OTP & Sign in" | `POST /api/auth/verify-otp` | `token` + `role` on success; the server's error message on failure |
| App start | `GET /api/medicines` | All 8 medicines; snake_case fields are mapped to the UI's camelCase (`generic_name` → `genericName`, `generic_price` → `genericPrice`, `sched_h` → `schedH`, `pack_size` → `packSize`) |
| Map / pharmacy list (default Rohtak, or the user's shared location, at the chosen radius) | `GET /api/pharmacies?lat&lng&radius_km=` | Pharmacies nearest first; `distance_km` is mapped to the UI's `dist` |
| Checkout | `POST /api/orders` with the cart as `{medicine_id, qty, use_generic}` | `order_id`, `total`, `saved` and the 4-digit `delivery_otp` shown in Live Order Tracker |

**Fallback:** every call above is wrapped so that if the Flask server
is not reachable (for example, the HTML file is opened directly
without running `python app.py`), the UI falls back to its original
in-browser demo behaviour — a locally generated OTP, the built-in
`DEFAULT_MEDICINES` / `DEFAULT_PHARMACIES` lists, and a locally
created order. Nothing breaks; the data just comes from the browser
instead of SQLite.

Still demo-only, unchanged: no real SMS (the OTP is shown on screen),
the map stays hidden if location is not allowed after login, and the
Prescription Scanner, Ask MediNearby chat and the Demo Activity Logs
still use in-browser demo data.

## Push to GitHub

No remote repo has been created — replace the URL with your own repo.

```bash
cd medinnearby-python
git init
git add .
git commit -m "MediNearby: Flask + SQLite backend with HTML/JS frontend"
# Option A — create the repo with the GitHub CLI (needs `gh auth login` first):
gh repo create medinnearby-python --public --source=. --remote=origin --push
# Option B — create the repo on github.com first, then:
git remote add origin https://github.com/<YOUR-USERNAME>/medinnearby-python.git
git branch -M main
git push -u origin main
```

## Viva notes (one line each)

- **Flask** is the web framework: it maps URLs to Python functions.
- **SQLite** is a database in one file — no server, which is why it fits a Semester 1 project.
- **OTP** is hashed with SHA-256 before storing, so the plain code is never in the database.
- **Haversine** is the formula for distance between two lat/lng points on a sphere (Earth).
- **Salt substitute** = the generic medicine with the same salt, at a lower price (`mrp - generic_price` is the saving).

## Recent changes (Dec 2026)

- **Customer sign-in asks for a name.** The name is stored in the `users`
  table, sent with every order (`customer_name`), and shown in the Pharmacy
  Console and Rider view.
- **Customer "Order" tab** (was "Live Order Tracker"): current order plus
  order history loaded by phone number (`GET /api/orders?phone=...`). A new
  phone sees an empty history; an old number sees its past orders, each with
  medicine name, price, total, medicine expiry, rider name, and the rating +
  comment the customer gave. The Prescription Scanner button was removed from
  the customer start screen (the scanner itself still runs from checkout).
- **Strict scoping.** Pharmacy / rider sign-in must match name + phone on
  the server; a mismatch shows "wrong pharmacy / rider name or phone number"
  and the console shows no data at all. The seeded demo order MN-88412 was
  removed (from `seed.py` and from old databases). Each console's header
  shows the logged-in pharmacy's / rider's real name.
- **Rider assignment is random among logged-in riders.** Riders are marked
  online at OTP sign-in and offline at logout (`riders.is_online`); accepting
  an order picks a random online rider (`random.choice`). If nobody is
  online, the order stays unassigned.
- **Dev button** (top right of the sign-in screen): enter the registration
  password (`PYTHONPROJECT`) to open a directory of all customers,
  pharmacies and riders with their names and phone numbers
  (`POST /api/dev/directory`, password checked server-side).
- **Stock endpoints fixed:** the frontend now calls
  `PATCH /api/medicines/<id>/stock` (it used to send POST, which the server
  rejected).
