"""An old single-pharmacy database must open safely in the new version."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import create_app
from app.db import connect

OLD_ORDERS = """
CREATE TABLE orders (
    id INTEGER PRIMARY KEY, public_code TEXT NOT NULL UNIQUE,
    tracking_token_hash TEXT NOT NULL UNIQUE, customer_name TEXT NOT NULL,
    customer_phone TEXT NOT NULL, customer_address TEXT NOT NULL,
    customer_notes TEXT NOT NULL DEFAULT '', customer_lat REAL NOT NULL,
    customer_lng REAL NOT NULL,
    status TEXT NOT NULL CHECK (status IN
        ('PLACED','ACCEPTED','READY','RIDER_ASSIGNED','PICKED_UP',
         'DELIVERED','REJECTED')),
    subtotal_paise INTEGER NOT NULL, delivery_fee_paise INTEGER NOT NULL,
    total_paise INTEGER NOT NULL, rider_id INTEGER REFERENCES users(id),
    rider_lat REAL, rider_lng REAL, rider_location_at TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE order_events (
    id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL,
    status TEXT NOT NULL, created_at TEXT NOT NULL);
"""


class LegacyDatabaseTest(unittest.TestCase):
    def test_old_database_migrates_without_crashing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.db"
            conn = sqlite3.connect(path)
            conn.executescript(OLD_ORDERS)
            rows = [(1, "PLACED"), (2, "READY"), (3, "REJECTED"), (4, "DELIVERED")]
            for order_id, status in rows:
                conn.execute(
                    "INSERT INTO orders VALUES (?, ?, ?, 'Old Customer',"
                    " '+919876543210', 'House 1, Rohtak', '', 28.9, 76.61, ?,"
                    " 8200, 3000, 11200, NULL, NULL, NULL, NULL,"
                    " '2026-12-11T06:00:00+00:00', '2026-12-11T06:00:00+00:00')",
                    (order_id, f"MN-OLD{order_id}", f"hash{order_id}", status))
                conn.execute("INSERT INTO order_events (order_id, status, created_at)"
                             " VALUES (?, 'PLACED', '2026-12-11T06:00:00+00:00')",
                             (order_id,))
            conn.commit()
            conn.close()

            app = create_app({"database_path": path})  # migration runs here
            self.assertEqual(app.test_client().get("/api/health").status_code, 200)
            conn = connect(path)
            try:
                statuses = {r["id"]: r["status"] for r in
                            conn.execute("SELECT id, status FROM orders")}
                # Shop was never recorded, so open orders are proposed
                # again; finished orders keep their meaning.
                self.assertEqual(statuses, {1: "SEARCHING", 2: "SEARCHING",
                                            3: "UNAVAILABLE", 4: "DELIVERED"})
                columns = {r["name"] for r in conn.execute("PRAGMA table_info(orders)")}
                self.assertTrue({"pharmacy_id", "delivery_free_reason"} <= columns)
                events = {r["status"] for r in
                          conn.execute("SELECT status FROM order_events")}
                self.assertEqual(events, {"SEARCHING"})
            finally:
                conn.close()
            # Opening it a second time is a no-op, not another migration.
            create_app({"database_path": path})


if __name__ == "__main__":
    unittest.main()
