"""MediNearby Verification, last-moment shop change, failed delivery.

Every barcode here is a clearly-TEST code or an all-zeros synthetic
GTIN: no real pack barcode is invented anywhere in this project.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from app import create_app
from app.catalog_import import import_items, parse_catalog_csv
from app.db import connect
from app.verification import parse_gs1
from tests import test_flow as _flow
from tests.test_flow import HEADERS, RIDER_PW, signup_customer

FUTURE = f"{date.today().year + 2}-12"


class VerificationTest(_flow.MediNearbyTest):
    def assigned(self, sku_qty=(("MED-001", 1),), shop=None):
        self.login_all()
        order_id, token, _ = self.order_id_and_token(items=self.items(*sku_qty))
        self.assertEqual(self.act(shop or self.alpha, "pharmacy", order_id,
                                  "accept").status_code, 200)
        self.assertEqual(self.act(self.rider, "rider", order_id,
                                  "accept").status_code, 200)
        return order_id, token

    def scan(self, order_id, items=None, client=None, **one):
        if items is None:
            order = next(o for o in self.orders_of(self.rider, "rider")
                         if o["id"] == order_id)
            items = [{"product_id": i["product_id"],
                      "barcode": "TEST-" + i["sku"].replace("-", ""),
                      "batch": "TESTBATCH1", "expiry": FUTURE, **one}
                     for i in order["items"]]
        return (client or self.rider).post(
            f"/api/rider/orders/{order_id}/verification",
            headers=HEADERS, json={"items": items})

    def confirm(self, order_id, body=None, client=None):
        return (client or self.alpha).post(
            f"/api/pharmacy/orders/{order_id}/verification/confirm",
            headers=HEADERS, json={"confirm": True} if body is None else body)

    def decide(self, order_id, body=None, client=None):
        return (client or self.customer).post(
            f"/api/customer/orders/{order_id}/verification",
            headers=HEADERS, json={"accept": True} if body is None else body)

    def test_unknown_barcode_pharmacy_confirms_customer_accepts_pickup(self):
        order_id, token = self.assigned((("MED-001", 2), ("MED-014", 1)))
        self.assertEqual(self.tracked(token)["verification"]["state"],
                         "not_started")
        self.assertTrue(all(i["product_id"] for i in self.tracked(token)["items"]))
        self.assertIsNone(self.tracked(token)["delivery_failure"])
        response = self.scan(order_id)
        self.assertEqual(response.status_code, 200, response.get_json())
        verification = response.get_json()["order"]["verification"]
        self.assertEqual((verification["state"], verification["round"]),
                         ("awaiting_pharmacy", 1))
        item = verification["items"][0]
        self.assertEqual(set(item), {"product_id", "name", "salt", "dosage_form",
                                     "quantity", "barcode", "batch", "expiry",
                                     "near_expiry", "barcode_matched",
                                     "pharmacy_confirmed", "scanned_at"})
        self.assertIn("Paracetamol", item["salt"])
        self.assertEqual((item["quantity"], item["expiry"], item["barcode"]),
                         (2, FUTURE, "TESTMED001"))  # normalised
        self.assertFalse(item["barcode_matched"] or item["near_expiry"])
        self.assertIn("pharmacy is confirming",
                      self.tracked(token)["activity"]["message"])
        # The customer cannot jump the pharmacy, and pickup stays blocked.
        self.assertEqual(self.decide(order_id).status_code, 409)
        self.assertEqual(self.act(self.rider, "rider", order_id,
                                  "picked-up").status_code, 409)
        response = self.confirm(order_id)
        self.assertEqual(response.status_code, 200, response.get_json())
        verification = response.get_json()["order"]["verification"]
        self.assertEqual(verification["state"], "awaiting_customer")
        self.assertTrue(all(i["barcode_matched"] and i["pharmacy_confirmed"]
                            for i in verification["items"]))
        self.assertIn("ready for your review",
                      self.tracked(token)["activity"]["message"])
        self.assertEqual(self.act(self.rider, "rider", order_id,
                                  "picked-up").status_code, 409)  # no auto-accept
        response = self.decide(order_id)
        self.assertEqual(response.get_json()["order"]["verification"]["state"],
                         "accepted")
        self.assertIsNotNone(
            response.get_json()["order"]["verification"]["accepted_at"])
        self.assertEqual(self.act(self.rider, "rider", order_id,
                                  "picked-up").status_code, 200)
        # The confirmed mapping is catalog data now: the next order with
        # the same code goes straight to the customer.
        self.act(self.rider, "rider", order_id, "delivered")
        order_id, _ = self.assigned()
        verification = self.scan(order_id).get_json()["order"]["verification"]
        self.assertEqual(verification["state"], "awaiting_customer")
        self.assertTrue(verification["items"][0]["barcode_matched"])

    def test_wrong_medicine_and_bad_submissions_save_nothing(self):
        order_id, token = self.assigned()
        self.verify_order(order_id)  # TESTMED001 is mapped now
        self.act(self.rider, "rider", order_id, "picked-up")
        self.act(self.rider, "rider", order_id, "delivered")
        order_id, token = self.assigned((("MED-014", 1),))
        response = self.scan(order_id, barcode="TEST-MED001")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.get_json()["code"], "barcode_mismatch")
        self.assertIn("Wrong medicine", response.get_json()["error"])
        self.assertEqual(self.tracked(token)["verification"],
                         {"state": "not_started", "round": 0,
                          "rejection_reason": "", "submitted_at": None,
                          "accepted_at": None, "ready_at": None,
                          "deadline_at": None, "seconds_left": None,
                          "timed_out_at": None, "response_seconds": 180,
                          "items": []})
        product_id = self.products["MED-014"]["id"]
        good = {"product_id": product_id, "barcode": "TEST-MED014",
                "batch": "B1", "expiry": FUTURE}
        for items in ([], [good, good], [{**good, "product_id": 99999}],
                      [{**good, "batch": ""}], [{**good, "expiry": "soon"}],
                      [{**good, "barcode": "!!"}]):
            self.assertEqual(self.scan(order_id, items).status_code, 400, items)
        self.assertEqual(self.tracked(token)["verification"]["state"],
                         "not_started")

    def test_expired_blocked_and_near_expiry_flagged(self):
        order_id, token = self.assigned()
        today = datetime.now(timezone.utc).date()
        past = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
        response = self.scan(order_id, expiry=past)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["code"], "expired_medicine")
        self.assertIn("Expired medicine", response.get_json()["error"])
        self.assertEqual(self.tracked(token)["verification"]["state"],
                         "not_started")
        # Configurable window, counted from the end of the expiry month.
        self.app.config["MEDINEARBY"] = replace(
            self.app.config["MEDINEARBY"], near_expiry_days=45)
        verification = self.scan(
            order_id, expiry=today.strftime("%Y-%m")
        ).get_json()["order"]["verification"]
        self.assertTrue(verification["items"][0]["near_expiry"])

    def test_gs1_datamatrix_parenthesised_raw_and_over_the_api(self):
        yy = f"{(date.today().year + 2) % 100:02d}"
        self.assertEqual(
            parse_gs1(f"(01)00000000000001(17){yy}1200(10)TESTBATCH9"),
            {"barcode": "00000000000001", "expiry": FUTURE,
             "batch": "TESTBATCH9"})
        self.assertEqual(
            parse_gs1(f"]d2010000000000000117{yy}123110TESTBATCH9\x1d21TESTSERIAL"),
            {"barcode": "00000000000001", "expiry": FUTURE,
             "batch": "TESTBATCH9"})
        self.assertEqual(parse_gs1("TEST-MED001"), {})  # ordinary code
        order_id, _ = self.assigned()
        # Scanned GS1 values win over anything typed beside them.
        verification = self.scan(
            order_id, barcode=f"(01)00000000000001(17){yy}1200(10)TESTBATCH9",
            batch="TYPED", expiry="2035-01").get_json()["order"]["verification"]
        item = verification["items"][0]
        self.assertEqual((item["barcode"], item["batch"], item["expiry"]),
                         ("00000000000001", "TESTBATCH9", FUTURE))

    def test_pharmacy_refusal_customer_rejection_and_new_rounds(self):
        order_id, token = self.assigned()
        self.scan(order_id)
        self.assertEqual(self.confirm(order_id, {"confirm": False}).status_code, 400)
        response = self.confirm(order_id, {"confirm": False,
                                           "reason": "Wrong strip on the counter"})
        verification = response.get_json()["order"]["verification"]
        self.assertEqual((verification["state"], verification["rejection_reason"]),
                         ("rejected", "Wrong strip on the counter"))
        self.assertIn("replace or re-scan",
                      self.tracked(token)["activity"]["message"])
        verification = self.scan(order_id, batch="TESTBATCH2"
                                 ).get_json()["order"]["verification"]
        self.assertEqual((verification["round"], verification["state"]),
                         (2, "awaiting_pharmacy"))  # refused code was not mapped
        self.confirm(order_id)
        self.assertEqual(self.decide(order_id, {"accept": False}).status_code, 400)
        response = self.decide(order_id, {"accept": False,
                                          "reason": "Expiry is too close"})
        self.assertEqual(response.get_json()["order"]["verification"]["state"],
                         "rejected")
        self.assertEqual(self.act(self.rider, "rider", order_id,
                                  "picked-up").status_code, 409)
        verification = self.scan(order_id, batch="TESTBATCH3"
                                 ).get_json()["order"]["verification"]
        self.assertEqual((verification["round"], verification["state"],
                          verification["items"][0]["batch"]),
                         (3, "awaiting_customer", "TESTBATCH3"))
        self.decide(order_id)
        self.assertEqual(self.act(self.rider, "rider", order_id,
                                  "picked-up").status_code, 200)
        events = [e["status"] for e in self.tracked(token)["events"]]
        self.assertEqual(events.count("VERIFICATION_REJECTED"), 2)

    def test_role_walls_and_ownership(self):
        order_id, _ = self.assigned()
        anon, other, stranger = (self.app.test_client() for _ in range(3))
        self.login(other, "rider2", RIDER_PW, "rider")
        signup_customer(stranger, mobile="9812345678")
        self.assertEqual(self.scan(order_id, client=anon).status_code, 401)
        self.assertEqual(self.scan(order_id, client=self.customer).status_code, 403)
        self.assertEqual(self.scan(order_id, client=other).status_code, 409)
        self.scan(order_id)
        self.assertEqual(self.confirm(order_id, client=self.beta).status_code, 409)
        self.assertEqual(self.confirm(order_id, client=self.rider).status_code, 403)
        self.confirm(order_id)
        self.assertEqual(self.decide(order_id, client=stranger).status_code, 404)
        self.assertEqual(self.decide(order_id, client=self.rider).status_code, 403)
        self.assertEqual(self.decide(order_id, client=anon).status_code, 401)
        # A second scan while the customer is reviewing is not a new round.
        self.assertEqual(self.scan(order_id).status_code, 409)

    def test_verification_waiting_delay(self):
        order_id, token = self.assigned()
        self.scan(order_id)
        conn = connect(self.db_path)
        old = (datetime.now(timezone.utc) - timedelta(minutes=6)).isoformat()
        conn.execute("UPDATE order_verifications SET state_since_at = ?"
                     " WHERE order_id = ?", (old, order_id))
        conn.commit(); conn.close()
        order = self.tracked(token)
        self.assertTrue(order["delayed"])
        self.assertEqual(order["delay"]["verification_state"], "awaiting_pharmacy")
        self.assertIn("MediNearby Verification", order["delay"]["message"])
        self.assertIsNotNone(order["estimate"])

    def test_last_moment_shop_change_message_estimate_and_reset(self):
        order_id, token = self.assigned()
        promise = self.tracked(token)["promise_at"]
        self.scan(order_id)
        response = self.alpha.post(f"/api/pharmacy/orders/{order_id}/cancel",
                                   headers=HEADERS,
                                   json={"reason": "Strip finished"})
        self.assertEqual(response.get_json()["status"], "SEARCHING")
        order = self.tracked(token)
        message = ("This shop could not give your medicine at the last "
                   "moment. We are getting it from another nearby shop - "
                   "about 10 more minutes.")
        self.assertEqual(order["activity"]["message"], message)
        self.assertEqual(order["last_moment_note"], message)
        self.assertIn(message, " ".join(e["detail"] for e in order["events"]))
        self.assertEqual(order["promise_at"], promise)  # never silently moved
        self.assertEqual(order["estimate"]["rebroadcast_extra_minutes"], 10)
        self.assertIn("including about 10 extra minutes",
                      order["estimate"]["message"])
        self.assertIn("estimate, not a promise", order["estimate"]["message"])
        self.assertEqual(order["verification"]["state"], "not_started")
        self.assertIsNone(order["rider_name"])
        # The message stays for the whole re-search, then the new shop's
        # normal activity takes over.
        self.assertEqual(self.tracked(token)["activity"]["message"], message)
        self.assertEqual([o["id"] for o in self.orders_of(self.beta, "pharmacy")],
                         [order_id])
        self.act(self.beta, "pharmacy", order_id, "accept")
        self.assertIsNone(self.tracked(token)["last_moment_note"])

    def test_rider_drop_resets_verification(self):
        order_id, token = self.assigned()
        self.scan(order_id)
        self.rider.post(f"/api/rider/orders/{order_id}/drop", headers=HEADERS,
                        json={"reason": "Bike problem"})
        order = self.tracked(token)
        self.assertEqual((order["status"], order["verification"]["state"]),
                         ("ACCEPTED", "not_started"))

    def test_delivery_failed(self):
        order_id, token = self.assigned()
        self.verify_order(order_id)
        self.assertEqual(self.rider.post(
            f"/api/rider/orders/{order_id}/delivery-failed", headers=HEADERS,
            json={"reason": "No answer"}).status_code, 409)  # not picked up
        self.act(self.rider, "rider", order_id, "picked-up")
        self.assertEqual(self.rider.post(
            f"/api/rider/orders/{order_id}/delivery-failed", headers=HEADERS,
            json={}).status_code, 400)
        response = self.rider.post(
            f"/api/rider/orders/{order_id}/delivery-failed", headers=HEADERS,
            json={"reason": "No answer at the door"})
        self.assertEqual(response.status_code, 200, response.get_json())
        order = self.tracked(token)
        self.assertEqual(order["status"], "DELIVERY_FAILED")
        self.assertEqual(order["delivery_failure"]["reason"],
                         "No answer at the door")
        self.assertIsNotNone(order["delivery_failure"]["at"])
        self.assertIsNone(order["remaining_seconds"])  # countdown stopped
        self.assertIsNone(order["estimate"])
        self.assertEqual(order["outcome"]["title"],
                         "Delivery could not be completed")
        self.assertIn("returned to the pharmacy", order["outcome"]["message"])
        self.assertIn("Nothing is charged", order["outcome"]["message"])
        self.assertFalse(order["customer_can_cancel"])
        self.assertEqual(self.orders_of(self.rider, "rider")[0]["status"],
                         "DELIVERY_FAILED")
        self.assertEqual(self.orders_of(self.alpha, "pharmacy")[0]["status"],
                         "DELIVERY_FAILED")
        self.assertEqual(self.customer.get("/api/customer/orders")
                         .get_json()["orders"][0]["status"], "DELIVERY_FAILED")
        self.assertEqual(self.act(self.rider, "rider", order_id,
                                  "delivered").status_code, 409)
        # Nothing was handed over or charged, so the first-order free
        # delivery is not burned.
        self.assertIn("FIRST_ORDER",
                      self.quote(self.small_items())["free_delivery_reasons"])

    def test_csv_barcodes_and_shell_cli(self):
        text = (
            "sku,name,brand,manufacturer,composition,dosage_form,pack_size,"
            "price_paise,price_type,category,schedule,prescription_required,"
            "blocked,blocked_reason,source_note,barcodes\n"
            "TESTCSV-1,Test CSV Medicine,Test,Test Labs,Paracetamol:500 mg,"
            "tablet,15 tablets,2000,verified,Pain & fever,none/OTC,false,"
            "false,,Test row,TEST-CSV1; TEST-CSV2\n")
        items, errors = parse_catalog_csv(text)
        self.assertEqual(errors, [])
        conn = connect(self.db_path)
        self.assertEqual(import_items(conn, items)["barcodes_mapped"], 2)
        clash, _ = parse_catalog_csv(text.replace("TESTCSV-1", "TESTCSV-9"))
        with self.assertRaises(ValueError):
            import_items(conn, clash)
        conn.close()
        root = Path(__file__).resolve().parent.parent
        env = {**os.environ, "DATABASE_PATH": str(self.db_path)}
        label = Path(self.tmp.name) / "test.svg"
        run = subprocess.run(
            [sys.executable, "barcodes.py", "demo-barcode", "MED-001",
             "--svg", str(label)], cwd=root, env=env, text=True,
            capture_output=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("TEST-MED001", run.stdout)
        self.assertIn("TEST-MED001", label.read_text())
        self.assertIn("TEST ONLY", label.read_text())
        run = subprocess.run([sys.executable, "barcodes.py", "list"], cwd=root,
                             env=env, text=True, capture_output=True)
        self.assertIn("TESTMED001", run.stdout)
        # No web route for the shell tool, for anyone.
        self.assertEqual(self.customer.get("/barcodes.py").status_code, 404)


_USERS = """
CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('pharmacy','rider','customer')),
  display_name TEXT NOT NULL, created_at TEXT NOT NULL, mobile TEXT);
CREATE TABLE pharmacies (id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL UNIQUE REFERENCES users(id), shop_name TEXT NOT NULL,
  address TEXT NOT NULL, lat REAL NOT NULL, lng REAL NOT NULL,
  created_at TEXT NOT NULL);
CREATE TABLE order_events (id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL,
  status TEXT NOT NULL, created_at TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '');
"""
_WHEN = "2026-12-11T06:00:00+00:00"


def _seed_people(conn):
    conn.executescript(_USERS)
    conn.executemany("INSERT INTO users VALUES (?,?,?,?,?,?,?)", [
        (7, "shop", "hash", "pharmacy", "Owner", _WHEN, None),
        (9, "rider", "hash", "rider", "Rider", _WHEN, None),
        (11, "customer:+919876543210", "hash", "customer", "Customer",
         _WHEN, "+919876543210")])
    conn.execute("INSERT INTO pharmacies VALUES (3,7,'Family Chemist',"
                 "'Rohtak',28.8955,76.6066,?)", (_WHEN,))


class MigrationTest(unittest.TestCase):
    """Both live shapes: design+login, and design+login+scenarios."""

    def _check(self, path, expected):
        app = create_app({"database_path": path})
        self.assertEqual(app.test_client().get("/api/health").status_code, 200)
        conn = connect(path)
        try:
            orders = {r["id"]: r for r in conn.execute("SELECT * FROM orders")}
            self.assertEqual({i: r["status"] for i, r in orders.items()}, expected)
            self.assertEqual((orders[5]["pharmacy_id"], orders[5]["rider_id"],
                              orders[5]["customer_id"], orders[5]["total_paise"]),
                             (3, 9, 11, 2000))
            tables = {r["name"] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
            self.assertTrue({"product_barcodes", "order_verifications",
                             "order_verification_items"} <= tables)
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) n FROM order_events").fetchone()["n"], 1)
            # The widened CHECK really accepts the new status.
            conn.execute("UPDATE orders SET status = 'DELIVERY_FAILED',"
                         " delivery_failed_reason = 'No answer',"
                         " delivery_failed_at = ? WHERE id = 5", (_WHEN,))
            conn.commit()
        finally:
            conn.close()
        create_app({"database_path": path})  # second open is a no-op

    def test_design_login_database_migrates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "design-login.db"
            conn = sqlite3.connect(path)
            _seed_people(conn)
            conn.executescript("""
            CREATE TABLE orders (
              id INTEGER PRIMARY KEY, public_code TEXT NOT NULL UNIQUE,
              tracking_token_hash TEXT NOT NULL UNIQUE, customer_name TEXT NOT NULL,
              customer_phone TEXT NOT NULL, customer_address TEXT NOT NULL,
              customer_notes TEXT NOT NULL DEFAULT '', customer_lat REAL NOT NULL,
              customer_lng REAL NOT NULL,
              status TEXT NOT NULL CHECK (status IN ('SEARCHING',
                'VERIFYING_PRESCRIPTION','ACCEPTED','RIDER_ASSIGNED',
                'PICKED_UP','DELIVERED','UNAVAILABLE','PRESCRIPTION_REJECTED')),
              subtotal_paise INTEGER NOT NULL, delivery_fee_paise INTEGER NOT NULL,
              delivery_free_reason TEXT, total_paise INTEGER NOT NULL,
              pharmacy_id INTEGER REFERENCES pharmacies(id),
              rider_id INTEGER REFERENCES users(id), rider_lat REAL, rider_lng REAL,
              rider_location_at TEXT, created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL,
              requires_prescription INTEGER NOT NULL DEFAULT 0,
              scheduled_repeat_days INTEGER, scheduled_next_date TEXT,
              prescription_reject_reason TEXT NOT NULL DEFAULT '',
              customer_id INTEGER REFERENCES users(id));""")
            for order_id, status in ((5, "PICKED_UP"), (6, "DELIVERED")):
                conn.execute(
                    "INSERT INTO orders (id, public_code, tracking_token_hash,"
                    " customer_name, customer_phone, customer_address,"
                    " customer_lat, customer_lng, status, subtotal_paise,"
                    " delivery_fee_paise, total_paise, pharmacy_id, rider_id,"
                    " created_at, updated_at, customer_id) VALUES"
                    " (?,?,?,'Customer','+919876543210','House 1, Rohtak',"
                    " 28.9,76.61,?,2000,0,2000,3,9,?,?,11)",
                    (order_id, f"MN-LIVE{order_id}", f"hash{order_id}", status,
                     _WHEN, _WHEN))
            conn.execute("INSERT INTO order_events (order_id, status, created_at)"
                         " VALUES (5, 'PICKED_UP', ?)", (_WHEN,))
            conn.commit(); conn.close()
            self._check(path, {5: "PICKED_UP", 6: "DELIVERED"})

    def test_scenarios_database_migrates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scenarios.db"
            conn = sqlite3.connect(path)
            _seed_people(conn)
            conn.executescript("""
            CREATE TABLE orders (
              id INTEGER PRIMARY KEY, public_code TEXT NOT NULL UNIQUE,
              tracking_token_hash TEXT NOT NULL UNIQUE, customer_name TEXT NOT NULL,
              customer_phone TEXT NOT NULL, customer_address TEXT NOT NULL,
              customer_notes TEXT NOT NULL DEFAULT '', customer_lat REAL NOT NULL,
              customer_lng REAL NOT NULL,
              status TEXT NOT NULL CHECK (status IN ('SEARCHING',
                'VERIFYING_PRESCRIPTION','ACCEPTED','RIDER_ASSIGNED',
                'PICKED_UP','DELIVERED','UNAVAILABLE','PRESCRIPTION_REJECTED',
                'TIMED_OUT','CANCELLED')),
              subtotal_paise INTEGER NOT NULL, delivery_fee_paise INTEGER NOT NULL,
              delivery_free_reason TEXT, total_paise INTEGER NOT NULL,
              pharmacy_id INTEGER REFERENCES pharmacies(id),
              rider_id INTEGER REFERENCES users(id), rider_lat REAL, rider_lng REAL,
              rider_location_at TEXT, created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL,
              requires_prescription INTEGER NOT NULL DEFAULT 0,
              scheduled_repeat_days INTEGER, scheduled_next_date TEXT,
              prescription_reject_reason TEXT NOT NULL DEFAULT '',
              customer_id INTEGER REFERENCES users(id), cancelled_by TEXT,
              cancel_reason TEXT NOT NULL DEFAULT '', cancelled_at TEXT);""")
            for order_id, status, by, reason in (
                    (5, "PICKED_UP", None, ""), (6, "CANCELLED", "customer",
                                                 "Got it nearby")):
                conn.execute(
                    "INSERT INTO orders (id, public_code, tracking_token_hash,"
                    " customer_name, customer_phone, customer_address,"
                    " customer_lat, customer_lng, status, subtotal_paise,"
                    " delivery_fee_paise, total_paise, pharmacy_id, rider_id,"
                    " created_at, updated_at, customer_id, cancelled_by,"
                    " cancel_reason, cancelled_at) VALUES"
                    " (?,?,?,'Customer','+919876543210','House 1, Rohtak',"
                    " 28.9,76.61,?,2000,0,2000,3,9,?,?,11,?,?,?)",
                    (order_id, f"MN-LIVE{order_id}", f"hash{order_id}", status,
                     _WHEN, _WHEN, by, reason, _WHEN if by else None))
            conn.execute("INSERT INTO order_events (order_id, status, created_at,"
                         " detail) VALUES (5, 'PICKED_UP', ?, 'On the way')",
                         (_WHEN,))
            conn.commit(); conn.close()
            self._check(path, {5: "PICKED_UP", 6: "CANCELLED"})
            conn = connect(path)
            row = conn.execute("SELECT * FROM orders WHERE id = 6").fetchone()
            self.assertEqual((row["cancelled_by"], row["cancel_reason"]),
                             ("customer", "Got it nearby"))
            conn.close()


# The base class's own tests already run in tests.test_flow.
for _name in list(vars(_flow.MediNearbyTest)):
    if _name.startswith("test_") and _name not in vars(VerificationTest):
        setattr(VerificationTest, _name, None)


if __name__ == "__main__":
    unittest.main()
