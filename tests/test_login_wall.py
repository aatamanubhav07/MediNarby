"""The login wall: login first, then the app - and three separate walls.

A visitor is sent only a branded customer login/signup screen; the
catalog, pricing, alternatives, orders, tracking and even the customer
JavaScript need a customer login. The pharmacy/rider portals are unlisted,
never linked or hinted at anywhere a customer can reach, render a bare
login box to a logged-out visitor, and are never shown - not even their
login screen - to a logged-in customer.
"""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from werkzeug.security import generate_password_hash

from app import create_app
from app.auth import (create_or_update_pharmacy, create_or_update_user,
                      reset_customer_password)
from app.db import connect
from app.utils import token_hash
from tests.test_flow import (CUSTOMER_PW, HEADERS, RIDER_PW, SHOP_A, SHOP_PW,
                             signup_customer)

MOBILE = "9876543210"


class LoginWallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test.db"
        self.app = create_app({"database_path": self.db_path})
        conn = connect(self.db_path)
        create_or_update_pharmacy(conn, "alpha", SHOP_PW, "Alpha Owner", **SHOP_A)
        create_or_update_user(conn, "rider", RIDER_PW, "rider", "Test Rider")
        conn.close()
        self.guest = self.app.test_client()
        self.customer = self.app.test_client()
        self.pharmacy = self.app.test_client()
        self.rider = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def login_staff(self):
        for client, name, pw, role in ((self.pharmacy, "alpha", SHOP_PW, "pharmacy"),
                                       (self.rider, "rider", RIDER_PW, "rider")):
            self.assertEqual(client.post("/api/auth/login", headers=HEADERS, json={
                "username": name, "password": pw, "role": role}).status_code, 200)

    def order(self, client=None, phone=MOBILE):
        client = client or self.customer
        product = next(p for p in client.get("/api/products?limit=500")
                       .get_json()["products"] if p["sku"] == "MED-001")
        return client.post("/api/orders", headers=HEADERS, json={
            "customer": {"name": "Test Customer", "phone": phone,
                         "address": "House 1, Model Town, Rohtak", "notes": "",
                         "lat": 28.90, "lng": 76.61},
            "items": [{"product_id": product["id"], "quantity": 1}]})

    # -- the customer wall ---------------------------------------------
    def test_guest_sees_only_the_login_screen(self):
        html = self.guest.get("/").get_data(as_text=True)
        self.assertIn("Log in", html)
        self.assertIn("Create account", html)
        for leaked in ("Medicine library", "Crocin", "checkout", "Scheduled Meds",
                       "customer.js", "My orders", "/pharmacy", "/rider"):
            self.assertNotIn(leaked, html)
        for path in ("/orders", "/orders/1", "/track/anything"):
            page = self.guest.get(path).get_data(as_text=True)
            self.assertIn("Create account", page)
            self.assertNotIn("Live tracking", page)

    def test_guest_apis_are_401_and_scripts_404(self):
        self.assertEqual(self.guest.get("/api/health").status_code, 200)
        for path in ("/api/config", "/api/products", "/api/products/1/alternatives",
                     "/api/customer/orders", "/api/customer/orders/1",
                     "/api/track/anything", "/api/pharmacy/orders",
                     "/api/rider/orders", "/api/auth/me"):
            self.assertEqual(self.guest.get(path).status_code, 401, path)
        for path, body in (("/api/delivery-pricing", {"items": []}),
                           ("/api/orders", {"items": []})):
            self.assertEqual(self.guest.post(path, headers=HEADERS,
                                             json=body).status_code, 401, path)
        for script in ("customer", "track", "my_orders", "pharmacy", "rider"):
            self.assertEqual(
                self.guest.get(f"/static/js/{script}.js").status_code, 404, script)

    def test_signup_login_logout_and_my_orders(self):
        bad = signup_customer(self.guest, mobile="12345")
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(signup_customer(self.guest, password="short").status_code, 400)
        created = signup_customer(self.customer)
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.get_json()["user"],
                         {"role": "customer", "display_name": "Test Customer",
                          "mobile": "+91" + MOBILE})
        # Same number in another format is the same account.
        self.assertEqual(signup_customer(self.app.test_client(),
                                         mobile="+91 9876543210").status_code, 409)

        html = self.customer.get("/").get_data(as_text=True)
        self.assertIn("Medicine library", html)
        self.assertIn("Hi, Test", html)
        self.assertIn("My orders", html)
        self.assertIn("Log out", html)
        self.assertIn('value="+919876543210"', html)  # checkout prefilled
        self.assertIn('value="Test Customer"', html)
        for hint in ("/pharmacy", "/rider"):
            self.assertNotIn(hint, html)
            self.assertNotIn(hint, self.customer.get("/orders").get_data(as_text=True))

        placed = self.order()
        self.assertEqual(placed.status_code, 201, placed.get_json())
        order_id = placed.get_json()["order"]["id"]
        mine = self.customer.get("/api/customer/orders").get_json()["orders"]
        self.assertEqual([o["id"] for o in mine], [order_id])

        other = self.app.test_client()
        signup_customer(other, mobile="9123456780", name="Other Person")
        self.assertEqual(other.get("/api/customer/orders").get_json()["orders"], [])
        self.assertEqual(other.get(f"/api/customer/orders/{order_id}").status_code, 404)

        self.customer.post("/api/auth/logout", headers=HEADERS)
        self.assertEqual(self.customer.get("/api/products").status_code, 401)
        self.assertNotIn("Medicine library",
                         self.customer.get("/").get_data(as_text=True))
        wrong = self.customer.post("/api/auth/customer/login", headers=HEADERS,
                                   json={"mobile": MOBILE, "password": "wrong-password"})
        unknown = self.customer.post("/api/auth/customer/login", headers=HEADERS,
                                     json={"mobile": "9000000001",
                                           "password": "wrong-password"})
        self.assertEqual((wrong.status_code, wrong.get_json()),
                         (unknown.status_code, unknown.get_json()))  # generic
        self.assertEqual(self.customer.post(
            "/api/auth/customer/login", headers=HEADERS,
            json={"mobile": "09876543210", "password": CUSTOMER_PW}).status_code, 200)

        # Owner-side reset (setup_users.py) signs the old sessions out.
        conn = connect(self.db_path)
        reset_customer_password(conn, "+91" + MOBILE, "brand-new-password")
        conn.close()
        self.assertEqual(self.customer.get("/api/products").status_code, 401)
        self.assertEqual(self.customer.post(
            "/api/auth/customer/login", headers=HEADERS,
            json={"mobile": MOBILE, "password": "brand-new-password"}).status_code, 200)

    def test_first_order_follows_the_account_not_a_typed_phone(self):
        signup_customer(self.customer)
        first = self.order(phone="9123456780")  # a stranger's number at checkout
        self.assertEqual(first.get_json()["order"]["delivery_fee_paise"], 0)
        second = self.order(phone="9000000002")  # another "new" number
        self.assertEqual(second.get_json()["order"]["delivery_fee_paise"], 2000)
        conn = connect(self.db_path)
        rows = conn.execute("SELECT customer_phone, customer_id FROM orders").fetchall()
        user_id = conn.execute(
            "SELECT id FROM users WHERE role = 'customer'").fetchone()["id"]
        conn.close()
        self.assertTrue(all(r["customer_phone"] == "+91" + MOBILE for r in rows))
        self.assertTrue(all(r["customer_id"] == user_id for r in rows))

    def test_tracking_needs_the_owning_customer(self):
        signup_customer(self.customer)
        placed = self.order().get_json()
        token = placed["tracking_url"].rsplit("/", 1)[1]
        self.assertEqual(self.customer.get(f"/api/track/{token}").status_code, 200)
        self.assertEqual(self.guest.get(f"/api/track/{token}").status_code, 401)
        other = self.app.test_client()
        signup_customer(other, mobile="9123456780", name="Other Person")
        self.assertEqual(other.get(f"/api/track/{token}").status_code, 404)
        self.login_staff()
        self.assertEqual(self.pharmacy.get(f"/api/track/{token}").status_code, 403)

        # An order from before accounts: private token + a login on the
        # same mobile, and never listed in My orders by number alone.
        conn = connect(self.db_path)
        conn.execute(
            "INSERT INTO orders (public_code, tracking_token_hash, customer_name,"
            " customer_phone, customer_address, customer_lat, customer_lng, status,"
            " subtotal_paise, delivery_fee_paise, total_paise, created_at, updated_at)"
            " VALUES ('MN-OLD99', ?, 'Old', ?, 'House 1, Rohtak', 28.9, 76.61,"
            " 'DELIVERED', 2000, 0, 2000, '2026-12-11T06:00:00+00:00',"
            " '2026-12-11T06:00:00+00:00')",
            (token_hash("old-private-token"), "+91" + MOBILE))
        conn.commit(); conn.close()
        self.assertEqual(
            self.customer.get("/api/track/old-private-token").status_code, 200)
        self.assertEqual(
            other.get("/api/track/old-private-token").status_code, 404)
        self.assertEqual(self.guest.get("/api/track/old-private-token").status_code, 401)
        codes = [o["code"] for o in
                 self.customer.get("/api/customer/orders").get_json()["orders"]]
        self.assertNotIn("MN-OLD99", codes)

    # -- the portal walls ------------------------------------------------
    def test_logged_out_portal_is_a_bare_login_box(self):
        for path, heading in (("/pharmacy", "Pharmacy login"), ("/rider", "Rider login")):
            response = self.guest.get(path)
            html = response.get_data(as_text=True)
            self.assertIn(heading, html)
            self.assertIn('name="robots" content="noindex, nofollow"', html)
            self.assertIn("noindex", response.headers.get("X-Robots-Tag", ""))
            for leaked in ("Loading orders", "order-alert", "Enable order alerts",
                           "Live location", "Alpha Chemist", "pharmacy.js",
                           "rider.js", "dashboard-view"):
                self.assertNotIn(leaked, html)
        robots = self.guest.get("/robots.txt").get_data(as_text=True)
        self.assertIn("Disallow: /pharmacy", robots)
        self.assertIn("Disallow: /rider", robots)

    def test_customer_never_sees_a_portal_or_its_login(self):
        signup_customer(self.customer)
        for path in ("/pharmacy", "/rider"):
            response = self.customer.get(path)
            self.assertEqual(response.status_code, 302, path)
            self.assertEqual(response.headers["Location"], "/")
            body = response.get_data(as_text=True)
            self.assertNotIn("login</h1>", body)
            self.assertNotIn("Username", body)
        for method, path in (("get", "/api/pharmacy/orders"),
                             ("get", "/api/rider/orders"),
                             ("get", "/api/pharmacy/orders/1/prescription-image"),
                             ("post", "/api/pharmacy/orders/1/accept"),
                             ("post", "/api/rider/orders/1/accept"),
                             ("post", "/api/rider/orders/1/location")):
            response = getattr(self.customer, method)(path, headers=HEADERS)
            self.assertEqual(response.status_code, 403, path)
        for script in ("pharmacy", "rider"):
            self.assertEqual(
                self.customer.get(f"/static/js/{script}.js").status_code, 404)
        # And a customer account cannot log in at a portal at all.
        for username in (MOBILE, "customer:+91" + MOBILE):
            self.assertEqual(self.guest.post("/api/auth/login", headers=HEADERS, json={
                "username": username, "password": CUSTOMER_PW,
                "role": "pharmacy"}).status_code, 401)

    def test_staff_stay_in_their_own_console(self):
        self.login_staff()
        for client, home, other in ((self.pharmacy, "/pharmacy", "/rider"),
                                    (self.rider, "/rider", "/pharmacy")):
            self.assertEqual(client.get(home).status_code, 200)
            for path in ("/", "/orders", other, "/track/anything"):
                response = client.get(path)
                self.assertEqual(response.status_code, 302, path)
                self.assertEqual(response.headers["Location"], home)
            for path in ("/api/products", "/api/config", "/api/customer/orders"):
                self.assertEqual(client.get(path).status_code, 403, path)
            self.assertEqual(client.get("/static/js/customer.js").status_code, 404)
        self.assertEqual(self.pharmacy.get("/api/rider/orders").status_code, 403)
        self.assertEqual(self.rider.get("/api/pharmacy/orders").status_code, 403)
        self.assertEqual(self.rider.get(
            "/api/pharmacy/orders/1/prescription-image").status_code, 403)
        self.assertEqual(self.pharmacy.get("/static/js/rider.js").status_code, 404)
        # A rider's real password does not open the pharmacy portal.
        self.assertEqual(self.guest.post("/api/auth/login", headers=HEADERS, json={
            "username": "rider", "password": RIDER_PW,
            "role": "pharmacy"}).status_code, 401)
        # No public staff signup exists.
        self.assertEqual(self.guest.post("/api/auth/pharmacy/signup",
                                         headers=HEADERS, json={}).status_code, 404)

    def test_customer_mobile_cannot_collide_with_a_staff_username(self):
        conn = connect(self.db_path)
        create_or_update_user(conn, MOBILE, RIDER_PW, "rider", "Numeric Rider")
        with self.assertRaises(ValueError):
            create_or_update_user(conn, "customer:+91" + MOBILE, RIDER_PW,
                                  "rider", "Impostor")
        conn.close()
        self.assertEqual(signup_customer(self.customer).status_code, 201)
        self.assertEqual(self.customer.get("/api/auth/me").get_json()["user"]["role"],
                         "customer")
        self.assertEqual(self.customer.get("/api/rider/orders").status_code, 403)

    def test_login_rate_limiting_is_temporary(self):
        signup_customer(self.customer)
        client = self.app.test_client()
        for _ in range(5):
            self.assertEqual(client.post("/api/auth/customer/login", headers=HEADERS,
                                         json={"mobile": MOBILE,
                                               "password": "wrong-password"}
                                         ).status_code, 401)
        locked = client.post("/api/auth/customer/login", headers=HEADERS,
                             json={"mobile": MOBILE, "password": CUSTOMER_PW})
        self.assertEqual(locked.status_code, 429)  # even the right password
        self.assertEqual(locked.get_json()["code"], "rate_limited")
        for _ in range(5):  # staff portals are limited the same way
            client.post("/api/auth/login", headers=HEADERS, json={
                "username": "alpha", "password": "wrong-password", "role": "pharmacy"})
        self.assertEqual(client.post("/api/auth/login", headers=HEADERS, json={
            "username": "alpha", "password": SHOP_PW,
            "role": "pharmacy"}).status_code, 429)
        # The window passes: nobody is locked out forever.
        conn = connect(self.db_path)
        conn.execute("UPDATE login_attempts SET attempted_at = '2026-01-01T00:00:00+00:00'")
        conn.commit(); conn.close()
        self.assertEqual(client.post("/api/auth/customer/login", headers=HEADERS,
                                     json={"mobile": MOBILE,
                                           "password": CUSTOMER_PW}).status_code, 200)

    def test_customer_bearer_token_for_the_app(self):
        client = self.app.test_client()
        created = client.post("/api/auth/customer/signup", json={
            "name": "App Customer", "mobile": MOBILE, "password": CUSTOMER_PW,
            "client": "app"})
        self.assertEqual(created.status_code, 201)
        headers = {"Authorization": f"Bearer {created.get_json()['access_token']}"}
        self.assertEqual(client.get("/api/products", headers=headers).status_code, 200)
        self.assertEqual(client.get("/api/pharmacy/orders",
                                    headers=headers).status_code, 403)
        login = self.app.test_client().post("/api/auth/token", json={
            "mobile": MOBILE, "password": CUSTOMER_PW})
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.get_json()["user"]["role"], "customer")
        client.post("/api/auth/logout", headers=headers)
        self.assertEqual(client.get("/api/products", headers=headers).status_code, 401)


class LiveDatabaseMigrationTest(unittest.TestCase):
    """The live all-features database: old role CHECK, no mobile, no
    customer_id, real pharmacy/rider logins and an anonymous order."""

    def test_live_database_migrates_and_every_login_still_works(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "live.db"
            conn = sqlite3.connect(path)
            conn.executescript("""
            CREATE TABLE users (
                id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('pharmacy', 'rider')),
                display_name TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE pharmacies (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL UNIQUE REFERENCES users(id),
                shop_name TEXT NOT NULL, address TEXT NOT NULL,
                lat REAL NOT NULL, lng REAL NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE orders (
                id INTEGER PRIMARY KEY, public_code TEXT NOT NULL UNIQUE,
                tracking_token_hash TEXT NOT NULL UNIQUE,
                customer_name TEXT NOT NULL, customer_phone TEXT NOT NULL,
                customer_address TEXT NOT NULL,
                customer_notes TEXT NOT NULL DEFAULT '',
                customer_lat REAL NOT NULL, customer_lng REAL NOT NULL,
                status TEXT NOT NULL CHECK (status IN
                    ('SEARCHING','VERIFYING_PRESCRIPTION','ACCEPTED',
                     'RIDER_ASSIGNED','PICKED_UP','DELIVERED','UNAVAILABLE',
                     'PRESCRIPTION_REJECTED')),
                subtotal_paise INTEGER NOT NULL,
                delivery_fee_paise INTEGER NOT NULL,
                delivery_free_reason TEXT, total_paise INTEGER NOT NULL,
                pharmacy_id INTEGER REFERENCES pharmacies(id),
                rider_id INTEGER REFERENCES users(id),
                rider_lat REAL, rider_lng REAL, rider_location_at TEXT,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                requires_prescription INTEGER NOT NULL DEFAULT 0,
                scheduled_repeat_days INTEGER, scheduled_next_date TEXT,
                prescription_reject_reason TEXT NOT NULL DEFAULT '');
            """)
            when = "2026-12-11T06:00:00+00:00"
            conn.execute("INSERT INTO users VALUES (7, 'shop', ?, 'pharmacy',"
                         " 'Owner', ?)", (generate_password_hash(SHOP_PW), when))
            conn.execute("INSERT INTO users VALUES (9, 'rider', ?, 'rider',"
                         " 'Rider', ?)", (generate_password_hash(RIDER_PW), when))
            conn.execute("INSERT INTO pharmacies VALUES (3, 7, 'Family Chemist',"
                         " 'Rohtak', 28.8955, 76.6066, ?)", (when,))
            conn.execute(
                "INSERT INTO orders (id, public_code, tracking_token_hash,"
                " customer_name, customer_phone, customer_address, customer_lat,"
                " customer_lng, status, subtotal_paise, delivery_fee_paise,"
                " total_paise, pharmacy_id, rider_id, created_at, updated_at)"
                " VALUES (5, 'MN-LIVE1', ?, 'Old Customer', '+919876543210',"
                " 'House 1, Rohtak', 28.9, 76.61, 'DELIVERED', 2000, 0, 2000,"
                " 3, 9, ?, ?)", (token_hash("live-old-token"), when, when))
            conn.commit(); conn.close()

            app = create_app({"database_path": path})  # migration runs here
            pharmacy, rider, customer = (app.test_client() for _ in range(3))
            self.assertEqual(pharmacy.post("/api/auth/login", headers=HEADERS, json={
                "username": "shop", "password": SHOP_PW,
                "role": "pharmacy"}).status_code, 200)
            self.assertEqual(pharmacy.get("/api/auth/me").get_json()["user"]["shop"]
                             ["name"], "Family Chemist")
            self.assertEqual(rider.post("/api/auth/login", headers=HEADERS, json={
                "username": "rider", "password": RIDER_PW,
                "role": "rider"}).status_code, 200)
            self.assertEqual(signup_customer(customer).status_code, 201)
            self.assertEqual(customer.get("/api/track/live-old-token").status_code, 200)
            conn = connect(path)
            self.assertEqual({r["id"] for r in conn.execute(
                "SELECT id FROM users WHERE role != 'customer'")}, {7, 9})
            order = conn.execute("SELECT * FROM orders WHERE id = 5").fetchone()
            self.assertIsNone(order["customer_id"])
            self.assertEqual((order["pharmacy_id"], order["rider_id"]), (3, 9))
            conn.close()
            create_app({"database_path": path})  # second open is a no-op


if __name__ == "__main__":
    unittest.main()
