import sqlite3
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "medinearby.db"


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _add_column(conn, table, column, definition):
    """Add a column if it is missing, so an old medinearby.db keeps working."""
    existing = [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]
    if column not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init_db():
    with get_connection() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            phone TEXT UNIQUE NOT NULL,
            name TEXT,
            role TEXT NOT NULL DEFAULT 'customer',
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            token TEXT UNIQUE NOT NULL,
            phone TEXT NOT NULL,
            role TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        -- Demo OTPs: only the SHA-256 hash is stored, never the code.
        CREATE TABLE IF NOT EXISTS otps (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            phone TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'customer',
            otp_hash TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            expires_at TEXT NOT NULL,
            used INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS pharmacies (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            lat REAL NOT NULL,
            lng REAL NOT NULL,
            eta TEXT,
            rating REAL,
            reviews INTEGER,
            license TEXT,
            address TEXT,
            pharmacist TEXT,
            phone TEXT,
            open INTEGER NOT NULL DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS medicines (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            salt TEXT NOT NULL,
            brand TEXT,
            mrp INTEGER NOT NULL,
            generic_name TEXT,
            generic_brand TEXT,
            generic_price INTEGER,
            sched_h INTEGER NOT NULL DEFAULT 0,
            stock INTEGER NOT NULL DEFAULT 0,
            batch TEXT,
            expiry TEXT,
            category TEXT,
            pack_size TEXT,
            uses TEXT,
            dosage TEXT,
            side_effects TEXT,
            pharmacy_id TEXT DEFAULT 'PH-101'
        );

        CREATE TABLE IF NOT EXISTS orders (
            id TEXT PRIMARY KEY,
            customer_phone TEXT,
            pharmacy_id TEXT,
            address TEXT,
            payment_method TEXT,
            total INTEGER NOT NULL,
            saved INTEGER NOT NULL DEFAULT 0,
            step INTEGER NOT NULL DEFAULT 1,
            delivery_otp TEXT NOT NULL,
            items_json TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            customer_name TEXT,
            pickup_otp TEXT,
            rider_id TEXT,
            rider_name TEXT,
            status TEXT DEFAULT 'placed',
            cancel_reason TEXT,
            cancel_note TEXT,
            completed_at TEXT,
            scanned_json TEXT DEFAULT '[]',
            customer_lat REAL,
            customer_lng REAL
        );

        CREATE TABLE IF NOT EXISTS riders (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            phone TEXT UNIQUE NOT NULL,
            vehicle_name TEXT,
            vehicle_number TEXT,
            is_online INTEGER NOT NULL DEFAULT 0,
            last_seen TEXT,
            created_at TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id TEXT NOT NULL,
            rider_id TEXT NOT NULL,
            customer_phone TEXT,
            rating INTEGER NOT NULL,
            comment TEXT,
            created_at TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role TEXT NOT NULL,
            target_phone TEXT,
            target_id TEXT,
            order_id TEXT,
            message TEXT NOT NULL,
            kind TEXT,
            read INTEGER NOT NULL DEFAULT 0,
            created_at TEXT DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT
        );
        """)

        # Migrations for databases created before these columns existed.
        _add_column(conn, "users", "name", "TEXT")
        _add_column(conn, "riders", "is_online", "INTEGER NOT NULL DEFAULT 0")
        _add_column(conn, "riders", "last_seen", "TEXT")
        _add_column(conn, "pharmacies", "phone", "TEXT")
        _add_column(conn, "medicines", "pharmacy_id", "TEXT DEFAULT 'PH-101'")
        for column, definition in [
            ("customer_name", "TEXT"),
            ("pickup_otp", "TEXT"),
            ("rider_id", "TEXT"),
            ("rider_name", "TEXT"),
            ("status", "TEXT DEFAULT 'placed'"),
            ("cancel_reason", "TEXT"),
            ("cancel_note", "TEXT"),
            ("completed_at", "TEXT"),
            ("scanned_json", "TEXT DEFAULT '[]'"),
            ("customer_lat", "REAL"),
            ("customer_lng", "REAL"),
        ]:
            _add_column(conn, "orders", column, definition)
        conn.commit()


def row_to_dict(row):
    return dict(row) if row is not None else None


def rows_to_dicts(rows):
    return [dict(r) for r in rows]
