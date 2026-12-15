"""SQLite database layer.

SQLite keeps the MVP to one file and zero extra services, which is the
right trade-off for a small Rohtak pilot. All access goes through this
module and plain SQL, so moving to a hosted SQL database (for example
Postgres) later means changing the connection and a few placeholders,
not rewriting the app.

What is stored, and what deliberately is not:

- The master medicine library (names, salts, schedule, prescription
  classification, prices) IS stored, so checkout can price every order and
  enforce the prescription gate on the server. Prescription scan results and
  an audit trail are stored; the images live outside static/ with random
  names and no public URL.
- Orders ARE stored -- tracking, riders and history need them.
- Shop inventory is NOT stored anywhere: no quantities, no per-shop
  availability, no availability checking. Pharmacy owners will not
  share that data, so instead every new order is proposed to all
  linked pharmacies and the first owner who accepts (meaning "the
  medicine is available here, at the catalog price") gets the order.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from flask import current_app, g

from .catalog import seed_catalog

BASE_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('pharmacy', 'rider', 'customer')),
    display_name  TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    mobile        TEXT  -- customers only, normalised +91XXXXXXXXXX
);

-- Failed login attempts, for DB-backed rate limiting (see app/auth.py).
-- Only failures inside the lockout window are kept; old rows are pruned.
CREATE TABLE IF NOT EXISTS login_attempts (
    id           INTEGER PRIMARY KEY,
    username     TEXT NOT NULL,
    ip           TEXT NOT NULL DEFAULT '',
    attempted_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_login_attempts
    ON login_attempts(username, ip, attempted_at);

-- Server-side sessions. Only a hash of the cookie token is stored, so a
-- leaked database does not hand out usable sessions.
CREATE TABLE IF NOT EXISTS sessions (
    id         INTEGER PRIMARY KEY,
    token_hash TEXT NOT NULL UNIQUE,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    kind       TEXT NOT NULL DEFAULT 'cookie'  -- 'cookie' (web) | 'bearer' (app)
);

-- One row per linked pharmacy shop, owned by one pharmacy login.
-- Added with setup_users.py; add as many shops as join the pilot.
CREATE TABLE IF NOT EXISTS pharmacies (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    shop_name  TEXT NOT NULL,
    address    TEXT NOT NULL,
    lat        REAL NOT NULL,
    lng        REAL NOT NULL,
    created_at TEXT NOT NULL,
    alerts_enabled INTEGER NOT NULL DEFAULT 1  -- owner On/Off; orders still arrive
);

-- Master catalog: medicine names and prices only. There is no quantity
-- or availability column here, on purpose (see the module docstring).
CREATE TABLE IF NOT EXISTS products (
    id          INTEGER PRIMARY KEY,
    sku         TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    price_paise INTEGER NOT NULL CHECK (price_paise >= 0),
    active      INTEGER NOT NULL DEFAULT 1,
    brand TEXT NOT NULL DEFAULT '', manufacturer TEXT NOT NULL DEFAULT '',
    composition_json TEXT NOT NULL DEFAULT '[]',
    dosage_form TEXT NOT NULL DEFAULT '', pack_size TEXT NOT NULL DEFAULT '',
    price_type TEXT NOT NULL DEFAULT 'test', category TEXT NOT NULL DEFAULT '',
    schedule TEXT NOT NULL DEFAULT '',
    prescription_required INTEGER NOT NULL DEFAULT 1,
    blocked INTEGER NOT NULL DEFAULT 0, blocked_reason TEXT NOT NULL DEFAULT '',
    source_note TEXT NOT NULL DEFAULT ''
);
"""

# Order statuses:
#   SEARCHING       proposed to every linked pharmacy, nobody accepted yet
#   VERIFYING_PRESCRIPTION  a pharmacy accepted a prescription order and
#                   must verify the prescription before riders see it
#   ACCEPTED        pharmacy accepted (and verified, if Rx); visible to riders
#   PRESCRIPTION_REJECTED   pharmacist rejected the prescription; order ends,
#                   never rebroadcast to other shops
#   RIDER_ASSIGNED  a rider took it and is going to the shop
#   PICKED_UP       rider has the medicine, on the way to the customer
#   DELIVERED       done
#   UNAVAILABLE     every linked pharmacy said "do not accept"
#   TIMED_OUT       no pharmacy accepted within the search window
#   CANCELLED       cancelled before pickup (cancelled_by says by whom)
#   DELIVERY_FAILED rider reached the customer but could not hand the
#                   medicine over (reason stored; medicine goes back to
#                   the pharmacy; pay on delivery, so nothing charged)
# Delay is NOT a status: it is computed from real timestamps on every
# read (app/orders.py), so an order can be delayed and still alive.
ORDERS_TABLE = """
CREATE TABLE {name} (
    id                   INTEGER PRIMARY KEY,
    public_code          TEXT NOT NULL UNIQUE,
    tracking_token_hash  TEXT NOT NULL UNIQUE,
    customer_name        TEXT NOT NULL,
    customer_phone       TEXT NOT NULL,
    customer_address     TEXT NOT NULL,
    customer_notes       TEXT NOT NULL DEFAULT '',
    customer_lat         REAL,  -- optional pin; complete address is enough
    customer_lng         REAL,
    status               TEXT NOT NULL CHECK (status IN (
                             'SEARCHING','VERIFYING_PRESCRIPTION','ACCEPTED',
                             'RIDER_ASSIGNED','PICKED_UP','DELIVERED',
                             'UNAVAILABLE','PRESCRIPTION_REJECTED','TIMED_OUT','CANCELLED',
                             'DELIVERY_FAILED')),
    subtotal_paise       INTEGER NOT NULL,
    delivery_fee_paise   INTEGER NOT NULL,
    delivery_free_reason TEXT CHECK (delivery_free_reason IN
                             ('FIRST_ORDER', 'ORDER_VALUE')),
    total_paise          INTEGER NOT NULL,
    pharmacy_id          INTEGER REFERENCES pharmacies(id),
    rider_id             INTEGER REFERENCES users(id),
    rider_lat            REAL,
    rider_lng            REAL,
    rider_location_at    TEXT,
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL,
    requires_prescription INTEGER NOT NULL DEFAULT 0,
    scheduled_repeat_days INTEGER,
    scheduled_next_date  TEXT,
    prescription_reject_reason TEXT NOT NULL DEFAULT '',
    customer_id          INTEGER REFERENCES users(id),  -- NULL = order from before accounts
    cancelled_by         TEXT CHECK (cancelled_by IN ('customer', 'pharmacy')),
    cancel_reason        TEXT NOT NULL DEFAULT '',
    cancelled_at         TEXT,
    delivery_failed_reason TEXT NOT NULL DEFAULT '',
    delivery_failed_at   TEXT,
    -- Last-moment shop change: when it happened and the extra minutes
    -- the customer was told (an estimate). Kept on the order so the
    -- message stays on screen for the whole re-search; the original
    -- delivery promise is still computed from created_at, unmoved.
    rebroadcast_at       TEXT,
    rebroadcast_extra_minutes INTEGER NOT NULL DEFAULT 0,
    -- Payment: pay on delivery, or the honest demo QR (no gateway, no
    -- real money ever). demo_payment_reference is set only for a
    -- completed demo payment; there is no UPI id / card / PIN column.
    payment_method       TEXT NOT NULL DEFAULT 'pay_on_delivery'
                             CHECK (payment_method IN
                             ('pay_on_delivery', 'demo_upi_qr')),
    payment_status       TEXT NOT NULL DEFAULT 'pay_on_delivery'
                             CHECK (payment_status IN
                             ('pay_on_delivery', 'demo_paid')),
    demo_payment_reference TEXT
)
"""

REST_SCHEMA = """
CREATE TABLE IF NOT EXISTS order_items (
    id               INTEGER PRIMARY KEY,
    order_id         INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    product_id       INTEGER NOT NULL REFERENCES products(id),
    name_snapshot    TEXT NOT NULL,
    unit_price_paise INTEGER NOT NULL,
    quantity         INTEGER NOT NULL CHECK (quantity > 0),
    prescription_required INTEGER NOT NULL DEFAULT 0,
    sku_snapshot     TEXT NOT NULL DEFAULT ''
);

-- One scanned prescription per prescription order. Only the accepting
-- pharmacy may view the image (authenticated, audit-logged below); riders
-- and other shops never get the image or a URL for it.
CREATE TABLE IF NOT EXISTS prescriptions (
    id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL UNIQUE REFERENCES orders(id) ON DELETE CASCADE,
    stored_name TEXT NOT NULL, mime_type TEXT NOT NULL,
    sha256 TEXT NOT NULL, dhash TEXT NOT NULL,
    patient_name TEXT NOT NULL DEFAULT '',
    verdict TEXT NOT NULL, risk_score INTEGER NOT NULL DEFAULT 0,
    signals_json TEXT NOT NULL DEFAULT '[]',
    ai_enabled INTEGER NOT NULL DEFAULT 0,
    extraction_json TEXT,
    verified_by INTEGER REFERENCES users(id), verified_at TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS prescription_audit (
    id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    pharmacy_id INTEGER, user_id INTEGER,
    action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS order_events (
    id         INTEGER PRIMARY KEY,
    order_id   INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    status     TEXT NOT NULL,
    created_at TEXT NOT NULL,
    detail     TEXT NOT NULL DEFAULT ''
);

-- "Do not accept" is per pharmacy: the proposal disappears for that shop
-- only and stays open for every other linked pharmacy.
CREATE TABLE IF NOT EXISTS order_declines (
    order_id    INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    pharmacy_id INTEGER NOT NULL REFERENCES pharmacies(id) ON DELETE CASCADE,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (order_id, pharmacy_id)
);

-- MediNearby Verification. A barcode mapping is CATALOG data (which
-- product a printed barcode belongs to), never stock: no quantities, no
-- per-shop availability. One product may have many barcodes (packs and
-- printings differ); one barcode belongs to exactly one product. There
-- is no free complete Indian barcode database, so mappings are built
-- honestly over time: a pharmacy confirms an unknown barcode on a real
-- order, the owner maps one in the shell (barcodes.py), or a licensed
-- catalog CSV carries them. No real barcode is ever invented here.
CREATE TABLE IF NOT EXISTS product_barcodes (
    barcode     TEXT PRIMARY KEY,  -- normalised: upper case, no spaces/hyphens
    product_id  INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    source      TEXT NOT NULL CHECK (source IN
                    ('pharmacy_confirmed', 'owner', 'catalog_csv', 'test')),
    pharmacy_id INTEGER REFERENCES pharmacies(id),
    created_at  TEXT NOT NULL
);

-- One current verification per order, plus every round's scanned items.
-- States: awaiting_pharmacy | awaiting_customer | rejected | accepted |
-- timed_out (no row = not started). Pickup is blocked while the customer
-- has their 3 minutes; timed_out means they did not respond - it is
-- NEVER recorded as an acceptance.
CREATE TABLE IF NOT EXISTS order_verifications (
    order_id         INTEGER PRIMARY KEY REFERENCES orders(id) ON DELETE CASCADE,
    state            TEXT NOT NULL CHECK (state IN
                         ('awaiting_pharmacy', 'awaiting_customer',
                          'rejected', 'accepted', 'timed_out')),
    round            INTEGER NOT NULL DEFAULT 1,
    rejection_reason TEXT NOT NULL DEFAULT '',
    submitted_at     TEXT NOT NULL,
    accepted_at      TEXT,
    ready_at         TEXT,  -- all items ready for customer; 3-min clock starts here
    timed_out_at     TEXT,
    state_since_at   TEXT NOT NULL  -- for the honest waiting/delay display
);
CREATE TABLE IF NOT EXISTS order_verification_items (
    id                 INTEGER PRIMARY KEY,
    order_id           INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    round              INTEGER NOT NULL,
    product_id         INTEGER NOT NULL REFERENCES products(id),
    barcode            TEXT NOT NULL,
    batch              TEXT NOT NULL,
    expiry             TEXT NOT NULL,  -- YYYY-MM, as printed / GS1 AI 17
    near_expiry        INTEGER NOT NULL DEFAULT 0,
    barcode_matched    INTEGER NOT NULL DEFAULT 0,
    pharmacy_confirmed INTEGER NOT NULL DEFAULT 0,
    scanned_at         TEXT NOT NULL,
    UNIQUE (order_id, round, product_id)
);

-- Pending demo-payment checkout attempts (app/demo_payment.py). DEMO
-- ONLY: no gateway, no UPI URI/id, no PIN, no card, no real money. The
-- fully validated order payload (and prescription scan metadata; the
-- private image file is already stored) waits here and is NOT an order:
-- nothing is broadcast to pharmacies until the customer taps the demo
-- success button (or chooses pay on delivery instead). Only a hash of
-- the attempt token is stored. status: pending | failed | paid |
-- pay_on_delivery (the last two have order_id set; expiry is read from
-- expires_at, so an old pending row is honestly expired).
CREATE TABLE IF NOT EXISTS demo_payment_attempts (
    id                INTEGER PRIMARY KEY,
    token_hash        TEXT NOT NULL UNIQUE,
    customer_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    reference         TEXT NOT NULL UNIQUE,
    amount_paise      INTEGER NOT NULL,
    status            TEXT NOT NULL CHECK (status IN
                          ('pending', 'failed', 'paid', 'pay_on_delivery')),
    payload_json      TEXT NOT NULL,
    prescription_json TEXT,
    order_id          INTEGER REFERENCES orders(id),
    expires_at        TEXT NOT NULL,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);

-- Firebase Cloud Messaging device tokens (app/push.py). One token
-- belongs to exactly one user: re-registering a token reassigns it, so
-- a phone that changed hands or switched login never rings for the
-- previous owner. CREATE IF NOT EXISTS is the whole migration -- an
-- existing live database simply gains this empty table.
CREATE TABLE IF NOT EXISTS push_tokens (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token      TEXT NOT NULL UNIQUE,
    app        TEXT NOT NULL CHECK (app IN ('customer', 'partner')),
    platform   TEXT NOT NULL DEFAULT 'android',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_push_tokens_user ON push_tokens(user_id);

CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status, created_at);
CREATE INDEX IF NOT EXISTS idx_demo_payments_customer
    ON demo_payment_attempts(customer_id, created_at);
CREATE INDEX IF NOT EXISTS idx_orders_phone  ON orders(customer_phone, status);
CREATE INDEX IF NOT EXISTS idx_items_order   ON order_items(order_id);
CREATE INDEX IF NOT EXISTS idx_events_order  ON order_events(order_id);
CREATE INDEX IF NOT EXISTS idx_declines_order ON order_declines(order_id);
CREATE INDEX IF NOT EXISTS idx_rx_sha ON prescriptions(sha256);
CREATE INDEX IF NOT EXISTS idx_products_cat ON products(active, category);
CREATE INDEX IF NOT EXISTS idx_barcodes_product ON product_barcodes(product_id);
CREATE INDEX IF NOT EXISTS idx_verification_items
    ON order_verification_items(order_id, round);
"""

# How statuses from the old single-pharmacy version map onto the new flow.
# The old version never recorded which shop an order belonged to, so an
# old PLACED / ACCEPTED / READY order is simply proposed to all linked
# pharmacies again instead of inventing a shop for it.
_LEGACY_STATUS = {
    "PLACED": "SEARCHING",
    "ACCEPTED": "SEARCHING",
    "READY": "SEARCHING",
    "RIDER_ASSIGNED": "RIDER_ASSIGNED",
    "PICKED_UP": "PICKED_UP",
    "DELIVERED": "DELIVERED",
    "REJECTED": "UNAVAILABLE",
}


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def _table_sql(conn: sqlite3.Connection, name: str) -> str | None:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone()
    return row["sql"] if row else None


def _migrate_users(conn: sqlite3.Connection) -> None:
    """Allow customer accounts in a database from before the login wall.

    The old users table has CHECK (role IN ('pharmacy','rider')) and no
    mobile column, and SQLite cannot change a CHECK in place, so the
    table is rebuilt with every id, username, password hash and role
    preserved -- existing pharmacy/rider logins, sessions, shops and
    orders keep working exactly as before. A fresh database never runs
    this.
    """
    sql = _table_sql(conn, "users") or ""
    columns = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
    if "'customer'" in sql and "mobile" in columns:
        return
    mobile = "mobile" if "mobile" in columns else "NULL"
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute("BEGIN")
        conn.execute("""
            CREATE TABLE users_new (
                id            INTEGER PRIMARY KEY,
                username      TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role          TEXT NOT NULL CHECK
                                  (role IN ('pharmacy', 'rider', 'customer')),
                display_name  TEXT NOT NULL,
                created_at    TEXT NOT NULL,
                mobile        TEXT
            )""")
        conn.execute(
            "INSERT INTO users_new (id, username, password_hash, role,"
            f" display_name, created_at, mobile) SELECT id, username,"
            f" password_hash, role, display_name, created_at, {mobile} FROM users")
        conn.execute("DROP TABLE users")
        conn.execute("ALTER TABLE users_new RENAME TO users")
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


def _migrate_legacy_orders(conn: sqlite3.Connection) -> None:
    """Rebuild an orders table from the old single-pharmacy version.

    SQLite cannot change a CHECK constraint in place, so the table is
    rebuilt and every order copied across with its status mapped (see
    ``_LEGACY_STATUS``). Order ids are preserved, so items, events and
    tracking links keep working. A fresh database never runs this.
    """
    columns = {r["name"] for r in conn.execute("PRAGMA table_info(orders)")}
    old_sql = _table_sql(conn, "orders") or ""
    if ("PRESCRIPTION_REJECTED" in old_sql and "'CANCELLED'" in old_sql
            and "'DELIVERY_FAILED'" in old_sql):
        return  # already the current schema
    # This also rebuilds two much newer shapes whose only fault is the
    # status CHECK: the design+login database (no TIMED_OUT/CANCELLED/
    # DELIVERY_FAILED, no cancel columns) and the order-scenarios
    # database (everything except DELIVERY_FAILED and the columns
    # below). SQLite cannot widen a CHECK in place; every row, id and
    # timestamp is copied across either way.
    # Two older shapes: the original single-pharmacy table (no pharmacy_id,
    # PLACED/READY/...) and the delivery-only broadcast table (current
    # statuses, just missing the prescription statuses/columns). An
    # ACCEPTED order means different things in each, so they are told apart.
    legacy = "pharmacy_id" not in columns
    free_reason = "delivery_free_reason" if "delivery_free_reason" in columns else "NULL"
    pharmacy = "pharmacy_id" if "pharmacy_id" in columns else "NULL"
    def col(name, default):
        return name if name in columns else default
    case = " ".join(f"WHEN '{old}' THEN '{new}'" for old, new in _LEGACY_STATUS.items())
    status_expr = (f"CASE status {case} ELSE 'UNAVAILABLE' END" if legacy else "status")
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute("BEGIN")
        conn.execute(ORDERS_TABLE.format(name="orders_new"))
        conn.execute(
            f"""
            INSERT INTO orders_new (id, public_code, tracking_token_hash,
                customer_name, customer_phone, customer_address, customer_notes,
                customer_lat, customer_lng, status, subtotal_paise,
                delivery_fee_paise, delivery_free_reason, total_paise,
                pharmacy_id, rider_id, rider_lat, rider_lng, rider_location_at,
                created_at, updated_at, requires_prescription,
                scheduled_repeat_days, scheduled_next_date,
                prescription_reject_reason, customer_id, cancelled_by,
                cancel_reason, cancelled_at, delivery_failed_reason,
                delivery_failed_at, rebroadcast_at,
                rebroadcast_extra_minutes, payment_method, payment_status,
                demo_payment_reference)
            SELECT id, public_code, tracking_token_hash,
                customer_name, customer_phone, customer_address, customer_notes,
                customer_lat, customer_lng,
                {status_expr},
                subtotal_paise, delivery_fee_paise, {free_reason}, total_paise,
                {pharmacy}, rider_id, rider_lat, rider_lng, rider_location_at,
                created_at, updated_at,
                {col('requires_prescription', '0')},
                {col('scheduled_repeat_days', 'NULL')},
                {col('scheduled_next_date', 'NULL')},
                {col('prescription_reject_reason', "''")},
                {col('customer_id', 'NULL')}, {col('cancelled_by', 'NULL')},
                {col('cancel_reason', "''")}, {col('cancelled_at', 'NULL')},
                {col('delivery_failed_reason', "''")},
                {col('delivery_failed_at', 'NULL')},
                {col('rebroadcast_at', 'NULL')},
                {col('rebroadcast_extra_minutes', '0')},
                {col('payment_method', "'pay_on_delivery'")},
                {col('payment_status', "'pay_on_delivery'")},
                {col('demo_payment_reference', 'NULL')}
            FROM orders
            """
        )
        conn.execute("DROP TABLE orders")
        conn.execute("ALTER TABLE orders_new RENAME TO orders")
        if _table_sql(conn, "order_events"):
            conn.execute("UPDATE order_events SET status = 'SEARCHING' WHERE status = 'PLACED'")
            conn.execute("UPDATE order_events SET status = 'UNAVAILABLE' WHERE status = 'REJECTED'")
            conn.execute("DELETE FROM order_events WHERE status = 'READY'")
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


_ADDED_COLUMNS = {
    "products": {
        "brand": "TEXT NOT NULL DEFAULT ''", "manufacturer": "TEXT NOT NULL DEFAULT ''",
        "composition_json": "TEXT NOT NULL DEFAULT '[]'",
        "dosage_form": "TEXT NOT NULL DEFAULT ''", "pack_size": "TEXT NOT NULL DEFAULT ''",
        "price_type": "TEXT NOT NULL DEFAULT 'test'", "category": "TEXT NOT NULL DEFAULT ''",
        "schedule": "TEXT NOT NULL DEFAULT ''",
        "prescription_required": "INTEGER NOT NULL DEFAULT 1",
        "blocked": "INTEGER NOT NULL DEFAULT 0",
        "blocked_reason": "TEXT NOT NULL DEFAULT ''",
        "source_note": "TEXT NOT NULL DEFAULT ''",
    },
    "sessions": {"kind": "TEXT NOT NULL DEFAULT 'cookie'"},
    "pharmacies": {"alerts_enabled": "INTEGER NOT NULL DEFAULT 1"},
    "order_verifications": {"ready_at": "TEXT", "timed_out_at": "TEXT"},
    "orders": {"customer_id": "INTEGER REFERENCES users(id)",
               "cancelled_by": "TEXT", "cancel_reason": "TEXT NOT NULL DEFAULT ''",
               "cancelled_at": "TEXT",
               "delivery_failed_reason": "TEXT NOT NULL DEFAULT ''",
               "delivery_failed_at": "TEXT", "rebroadcast_at": "TEXT",
               "rebroadcast_extra_minutes": "INTEGER NOT NULL DEFAULT 0",
               # v6 -> demo payment: every existing order was pay on
               # delivery, which is exactly these defaults.
               "payment_method": "TEXT NOT NULL DEFAULT 'pay_on_delivery'",
               "payment_status": "TEXT NOT NULL DEFAULT 'pay_on_delivery'",
               "demo_payment_reference": "TEXT"},
    "order_events": {"detail": "TEXT NOT NULL DEFAULT ''"},
    "order_items": {"prescription_required": "INTEGER NOT NULL DEFAULT 0",
                    "sku_snapshot": "TEXT NOT NULL DEFAULT ''"},
}


def _ensure_columns(conn: sqlite3.Connection) -> None:
    """Add newer columns to tables created by an older version."""
    for table, columns in _ADDED_COLUMNS.items():
        if _table_sql(conn, table) is None:
            continue
        existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        for name, spec in columns.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {spec}")


def _rebuild(conn, table, create_sql):
    """Rebuild one table (SQLite cannot widen a CHECK / drop NOT NULL),
    copying every column the new shape shares with the old one."""
    old = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})")]
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute("BEGIN")
        conn.execute(create_sql)
        new = [r["name"] for r in
               conn.execute(f"PRAGMA table_info({table}_new)")]
        common = ", ".join(c for c in new if c in old)
        conn.execute(f"INSERT INTO {table}_new ({common})"
                     f" SELECT {common} FROM {table}")
        conn.execute(f"DROP TABLE {table}")
        conn.execute(f"ALTER TABLE {table}_new RENAME TO {table}")
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


def _migrate_optional_pin(conn):
    """The delivery pin used to be NOT NULL; a complete address alone
    must now be enough, with no fake default coordinates."""
    info = {r["name"]: r for r in conn.execute("PRAGMA table_info(orders)")}
    if info.get("customer_lat") is not None and info["customer_lat"]["notnull"]:
        _rebuild(conn, "orders", ORDERS_TABLE.format(name="orders_new"))


_VERIFICATION_TABLE = """
CREATE TABLE order_verifications_new (
    order_id INTEGER PRIMARY KEY REFERENCES orders(id) ON DELETE CASCADE,
    state TEXT NOT NULL CHECK (state IN ('awaiting_pharmacy',
        'awaiting_customer', 'rejected', 'accepted', 'timed_out')),
    round INTEGER NOT NULL DEFAULT 1,
    rejection_reason TEXT NOT NULL DEFAULT '',
    submitted_at TEXT NOT NULL, accepted_at TEXT,
    ready_at TEXT, timed_out_at TEXT, state_since_at TEXT NOT NULL
)"""


def _migrate_verification_states(conn):
    if _table_sql(conn, "order_verifications") is None:
        return
    if "'timed_out'" not in (_table_sql(conn, "order_verifications") or ""):
        _rebuild(conn, "order_verifications", _VERIFICATION_TABLE)
    # A verification already waiting for the customer when this update
    # lands keeps its real start: state_since_at was that moment.
    conn.execute("UPDATE order_verifications SET ready_at = state_since_at"
                 " WHERE state = 'awaiting_customer' AND ready_at IS NULL")


def init_db(path: Path) -> None:
    """Create tables if needed, migrate an old database, seed the catalog."""
    conn = connect(path)
    try:
        conn.executescript(BASE_SCHEMA)
        _migrate_users(conn)
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_mobile"
                     " ON users(mobile) WHERE mobile IS NOT NULL")
        if _table_sql(conn, "orders") is None:
            conn.execute(ORDERS_TABLE.format(name="orders"))
        else:
            _migrate_legacy_orders(conn)
        _ensure_columns(conn)
        conn.executescript(REST_SCHEMA)
        _ensure_columns(conn)  # order_items may have just been created old-style
        _migrate_optional_pin(conn)
        _migrate_verification_states(conn)
        conn.executescript(REST_SCHEMA)  # indexes a rebuild may have dropped
        seed_catalog(conn)
        conn.commit()
    finally:
        conn.close()


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = connect(current_app.config["MEDINEARBY"].database_path)
    return g.db


def close_db(_error=None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()
