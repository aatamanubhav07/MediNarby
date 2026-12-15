"""End-to-end tests for the delivery flow. Run:  python -m unittest -v

Covers the no-inventory proposal model (broadcast to every linked
pharmacy, per-shop decline, first accept wins, all-declined), the
server-side delivery rules (Rs. 20 / FREE at Rs. 200+ / FREE first
order), the rider flow with live GPS, auth and privacy.
"""

from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path

from app import create_app
from app.auth import create_or_update_pharmacy, create_or_update_user
from app.db import connect

HEADERS = {"X-Requested-With": "MediNearby"}
SHOP_PW = "test-pharmacy-password"
RIDER_PW = "test-rider-password"
CUSTOMER_PW = "test-customer-password"


def signup_customer(client, mobile="9876543210", name="Test Customer",
                    password=CUSTOMER_PW):
    """The app is behind a login wall, so every customer test signs up."""
    return client.post("/api/auth/customer/signup", headers=HEADERS, json={
        "name": name, "mobile": mobile, "password": password})

SHOP_A = {"shop_name": "Alpha Chemist", "address": "Shop 1, Model Town, Rohtak",
          "lat": 28.8955, "lng": 76.6066}
SHOP_B = {"shop_name": "Beta Medicals", "address": "Shop 9, Civil Road, Rohtak",
          "lat": 28.9010, "lng": 76.6120}


class MediNearbyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test.db"
        self.app = create_app({"database_path": self.db_path})
        conn = connect(self.db_path)
        create_or_update_pharmacy(conn, "alpha", SHOP_PW, "Alpha Owner", **SHOP_A)
        create_or_update_pharmacy(conn, "beta", SHOP_PW, "Beta Owner", **SHOP_B)
        create_or_update_user(conn, "rider", RIDER_PW, "rider", "Test Rider")
        create_or_update_user(conn, "rider2", RIDER_PW, "rider", "Second Rider")
        conn.close()
        self.customer = self.app.test_client()
        self.alpha = self.app.test_client()
        self.beta = self.app.test_client()
        self.rider = self.app.test_client()
        self.assertEqual(signup_customer(self.customer).status_code, 201)
        self.products = {p["sku"]: p for p in
                         self.customer.get("/api/products?limit=500").get_json()["products"]}

    def tearDown(self):
        self.tmp.cleanup()

    # -- helpers ------------------------------------------------------
    def login(self, client, username, password, role):
        response = client.post("/api/auth/login", headers=HEADERS, json={
            "username": username, "password": password, "role": role})
        self.assertEqual(response.status_code, 200, response.get_json())
        return response

    def login_all(self):
        self.login(self.alpha, "alpha", SHOP_PW, "pharmacy")
        self.login(self.beta, "beta", SHOP_PW, "pharmacy")
        self.login(self.rider, "rider", RIDER_PW, "rider")

    def items(self, *sku_qty):
        return [{"product_id": self.products[sku]["id"], "quantity": qty}
                for sku, qty in sku_qty]

    def small_items(self):
        # 2 x Crocin Advance 500 (Rs. 20 test) + Electral ORS (Rs. 25 test)
        return self.items(("MED-001", 2), ("MED-014", 1))

    def place_order(self, phone="9876543210", items=None, **overrides):
        payload = {
            "customer": {"name": "Test Customer", "phone": phone,
                         "address": "House 1, Model Town, Rohtak", "notes": "",
                         "lat": 28.90, "lng": 76.61},
            "items": items if items is not None else self.small_items(),
        }
        payload.update(overrides)
        return self.customer.post("/api/orders", headers=HEADERS, json=payload)

    def order_id_and_token(self, **kwargs):
        response = self.place_order(**kwargs)
        self.assertEqual(response.status_code, 201, response.get_json())
        data = response.get_json()
        return data["order"]["id"], data["tracking_url"].rsplit("/", 1)[1], data

    def act(self, client, role, order_id, action):
        return client.post(f"/api/{role}/orders/{order_id}/{action}", headers=HEADERS)

    def orders_of(self, client, role):
        response = client.get(f"/api/{role}/orders")
        self.assertEqual(response.status_code, 200, response.get_json())
        return response.get_json()["orders"]

    def verify_order(self, order_id, pharmacy=None, rider=None):
        """The real MediNearby Verification flow, never a bypass: the
        rider types clearly-TEST barcodes, the accepting pharmacy
        confirms them the first time they are seen, and the customer
        accepts. Pickup is blocked until all of that has happened."""
        pharmacy = self.alpha if pharmacy is None else pharmacy
        rider = self.rider if rider is None else rider
        order = next(o for o in self.orders_of(rider, "rider")
                     if o["id"] == order_id)
        expiry = f"{date.today().year + 2}-12"
        response = rider.post(
            f"/api/rider/orders/{order_id}/verification", headers=HEADERS,
            json={"items": [{"product_id": i["product_id"],
                             "barcode": "TEST-" + i["sku"].replace("-", ""),
                             "batch": "TESTBATCH1", "expiry": expiry}
                            for i in order["items"]]})
        self.assertEqual(response.status_code, 200, response.get_json())
        if response.get_json()["order"]["verification"]["state"] \
                == "awaiting_pharmacy":
            response = pharmacy.post(
                f"/api/pharmacy/orders/{order_id}/verification/confirm",
                headers=HEADERS, json={"confirm": True})
            self.assertEqual(response.status_code, 200, response.get_json())
        response = self.customer.post(
            f"/api/customer/orders/{order_id}/verification",
            headers=HEADERS, json={"accept": True})
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(response.get_json()["order"]["verification"]["state"],
                         "accepted")
        return response.get_json()["order"]

    def tracked(self, token):
        return self.customer.get(f"/api/track/{token}").get_json()["order"]

    def quote(self, items, phone=""):
        response = self.customer.post("/api/delivery-pricing", headers=HEADERS,
                                      json={"items": items, "phone": phone})
        self.assertEqual(response.status_code, 200, response.get_json())
        return response.get_json()

    # -- pricing ------------------------------------------------------
    def test_catalog_pricing_and_tampered_totals_ignored(self):
        response = self.place_order(total_paise=1, delivery_fee_paise=999999,
                                    subtotal_paise=1)
        self.assertEqual(response.status_code, 201)
        order = response.get_json()["order"]
        expected = (self.products["MED-001"]["price_paise"] * 2
                    + self.products["MED-014"]["price_paise"])
        self.assertEqual(order["subtotal_paise"], expected)
        self.assertEqual(order["delivery_fee_paise"], 0)  # first order
        self.assertEqual(order["delivery_free_reason"], "FIRST_ORDER")
        self.assertEqual(order["total_paise"], expected)
        self.assertEqual(order["status"], "SEARCHING")
        self.assertIsNone(order["pharmacy"])  # no shop invented while searching

    def test_delivery_rules(self):
        # First order under Rs. 200: FREE.
        _, _, first = self.order_id_and_token()
        self.assertEqual(first["order"]["delivery_fee_paise"], 0)
        self.assertEqual(first["order"]["delivery_free_reason"], "FIRST_ORDER")

        # Second order under Rs. 200, same number in another format: Rs. 20.
        _, _, second = self.order_id_and_token(phone="+91 9876543210")
        self.assertEqual(second["order"]["delivery_fee_paise"], 2000)
        self.assertIsNone(second["order"]["delivery_free_reason"])
        self.assertEqual(second["order"]["total_paise"],
                         second["order"]["subtotal_paise"] + 2000)

        # Exactly Rs. 200 of medicines (Digene 180 + Crocin 20), repeat: FREE.
        exact = self.items(("MED-015", 1), ("MED-001", 1))
        _, _, big = self.order_id_and_token(phone="09876543210", items=exact)
        self.assertEqual(big["order"]["subtotal_paise"], 20000)
        self.assertEqual(big["order"]["delivery_fee_paise"], 0)
        self.assertEqual(big["order"]["delivery_free_reason"], "ORDER_VALUE")

        # One rupee of tampering changes nothing for a repeat customer.
        tampered = self.place_order(delivery_fee_paise=0, total_paise=1)
        self.assertEqual(tampered.get_json()["order"]["delivery_fee_paise"], 2000)

    def test_checkout_pricing_preview(self):
        # Priced for the logged-in account: a new account previews FREE
        # first-order delivery, with the reason to label.
        p = self.quote(self.small_items())
        self.assertEqual(p["delivery_fee_paise"], 0)
        self.assertEqual(p["free_delivery_reasons"], ["FIRST_ORDER"])
        # Rs. 200 exactly is free by order value too.
        p = self.quote(self.items(("MED-015", 1), ("MED-001", 1)))
        self.assertIn("ORDER_VALUE", p["free_delivery_reasons"])
        # Pricing only -- nothing about the account's history leaks out.
        self.assertEqual(set(p), {"subtotal_paise", "delivery_fee_paise",
                                  "total_paise", "free_delivery_reasons",
                                  "prescription_required"})
        # After a real order the same account previews Rs. 20, whatever
        # phone number the request claims.
        self.order_id_and_token()
        self.assertEqual(self.quote(self.small_items())["delivery_fee_paise"], 2000)
        self.assertEqual(self.quote(self.small_items(), "9123456780")
                         ["delivery_fee_paise"], 2000)
        self.assertEqual(self.quote(self.small_items(), "123")
                         ["delivery_fee_paise"], 2000)

    def test_unavailable_first_attempt_does_not_burn_free_delivery(self):
        self.login_all()
        order_id, token, _ = self.order_id_and_token()
        self.act(self.alpha, "pharmacy", order_id, "decline")
        self.act(self.beta, "pharmacy", order_id, "decline")
        self.assertEqual(self.tracked(token)["status"], "UNAVAILABLE")
        # The customer never got a delivery, so free delivery still applies.
        _, _, retry = self.order_id_and_token()
        self.assertEqual(retry["order"]["delivery_fee_paise"], 0)
        self.assertEqual(retry["order"]["delivery_free_reason"], "FIRST_ORDER")

    # -- proposal broadcast -------------------------------------------
    def test_broadcast_to_all_pharmacies_and_per_shop_decline(self):
        self.login_all()
        order_id, token, _ = self.order_id_and_token()
        for shop in (self.alpha, self.beta):
            seen = self.orders_of(shop, "pharmacy")
            self.assertEqual([o["id"] for o in seen], [order_id])
            self.assertEqual(seen[0]["status"], "SEARCHING")
            # Proposal shows medicines, total and address, never the phone.
            self.assertNotIn("phone", seen[0]["customer"])
            self.assertEqual(seen[0]["total_paise"], seen[0]["subtotal_paise"])
        self.assertEqual(self.orders_of(self.rider, "rider"), [])  # not yet

        # Alpha declines: gone for Alpha, still open for Beta and customer.
        response = self.act(self.alpha, "pharmacy", order_id, "decline")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["status"], "SEARCHING")
        self.assertEqual(self.orders_of(self.alpha, "pharmacy"), [])
        self.assertEqual([o["id"] for o in self.orders_of(self.beta, "pharmacy")],
                         [order_id])
        self.assertEqual(self.tracked(token)["status"], "SEARCHING")
        # A shop that declined cannot take the order back.
        self.assertEqual(self.act(self.alpha, "pharmacy", order_id, "accept").status_code, 409)

    def test_first_accept_wins_and_order_goes_straight_to_riders(self):
        self.login_all()
        order_id, token, _ = self.order_id_and_token()
        self.assertEqual(self.act(self.beta, "pharmacy", order_id, "accept").status_code, 200)
        # Late accept: clean conflict, never a double assignment.
        late = self.act(self.alpha, "pharmacy", order_id, "accept")
        self.assertEqual(late.status_code, 409)
        self.assertEqual(self.orders_of(self.alpha, "pharmacy"), [])  # proposal gone

        # No "ready" step: the rider sees it immediately, with Beta's shop
        # as pickup and the customer as drop, phone only after accepting.
        seen = self.orders_of(self.rider, "rider")
        self.assertEqual([o["id"] for o in seen], [order_id])
        self.assertEqual(seen[0]["pharmacy"]["name"], "Beta Medicals")
        self.assertEqual(seen[0]["pharmacy"]["address"], SHOP_B["address"])
        self.assertAlmostEqual(seen[0]["pharmacy"]["lat"], SHOP_B["lat"])
        self.assertNotIn("phone", seen[0]["customer"])
        self.assertEqual(self.tracked(token)["pharmacy"]["name"], "Beta Medicals")
        # The old ready/reject actions no longer exist.
        self.assertEqual(self.act(self.beta, "pharmacy", order_id, "ready").status_code, 404)
        self.assertEqual(self.act(self.beta, "pharmacy", order_id, "reject").status_code, 404)

    def test_all_decline_ends_order_cleanly(self):
        self.login_all()
        order_id, token, _ = self.order_id_and_token()
        self.act(self.alpha, "pharmacy", order_id, "decline")
        last = self.act(self.beta, "pharmacy", order_id, "decline")
        self.assertEqual(last.get_json()["status"], "UNAVAILABLE")
        self.assertEqual(self.tracked(token)["status"], "UNAVAILABLE")
        self.assertEqual(self.orders_of(self.rider, "rider"), [])
        self.assertEqual(self.act(self.alpha, "pharmacy", order_id, "accept").status_code, 409)

    def test_no_linked_pharmacy_blocks_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app({"database_path": Path(tmp) / "empty.db"})
            client = app.test_client()
            self.assertEqual(signup_customer(client).status_code, 201)
            product = next(p for p in client.get("/api/products?limit=500")
                           .get_json()["products"]
                           if not p["prescription_required"] and not p["blocked"])
            self.assertEqual(client.get("/api/config").get_json()["linked_pharmacies"], 0)
            response = client.post("/api/orders", headers=HEADERS, json={
                "customer": {"name": "Test Customer", "phone": "9876543210",
                             "address": "House 1, Rohtak", "lat": 28.9, "lng": 76.61},
                "items": [{"product_id": product["id"], "quantity": 1}]})
            self.assertEqual(response.status_code, 503)

    # -- full flow ----------------------------------------------------
    def test_full_flow_with_live_location(self):
        self.login_all()
        order_id, token, _ = self.order_id_and_token()
        self.act(self.alpha, "pharmacy", order_id, "decline")
        self.assertEqual(self.act(self.beta, "pharmacy", order_id, "accept").status_code, 200)
        self.assertEqual(self.act(self.rider, "rider", order_id, "accept").status_code, 200)

        location = self.rider.post(f"/api/rider/orders/{order_id}/location",
                                   headers=HEADERS, json={"lat": 28.897, "lng": 76.608})
        self.assertEqual(location.status_code, 200)
        tracked = self.tracked(token)
        self.assertEqual(tracked["status"], "RIDER_ASSIGNED")
        self.assertAlmostEqual(tracked["rider_location"]["lat"], 28.897)
        self.assertEqual(tracked["rider_name"], "Test Rider")

        # Pickup is blocked until MediNearby Verification is accepted.
        self.assertEqual(self.act(self.rider, "rider", order_id, "picked-up").status_code, 409)
        self.verify_order(order_id, pharmacy=self.beta)
        self.assertEqual(self.act(self.rider, "rider", order_id, "picked-up").status_code, 200)
        self.assertEqual(self.act(self.rider, "rider", order_id, "delivered").status_code, 200)
        final = self.tracked(token)
        self.assertEqual(final["status"], "DELIVERED")
        self.assertEqual([e["status"] for e in final["events"]],
                         ["SEARCHING", "ACCEPTED", "RIDER_ASSIGNED",
                          "VERIFICATION_AWAITING_PHARMACY",
                          "VERIFICATION_AWAITING_CUSTOMER",
                          "VERIFICATION_ACCEPTED",
                          "PICKED_UP", "DELIVERED"])

    def test_invalid_transitions_and_rider_race(self):
        self.login_all()
        order_id, _, _ = self.order_id_and_token()
        # Riders get nothing before a pharmacy accepts.
        self.assertEqual(self.act(self.rider, "rider", order_id, "accept").status_code, 409)
        self.assertEqual(self.act(self.rider, "rider", order_id, "delivered").status_code, 409)
        self.act(self.alpha, "pharmacy", order_id, "accept")
        self.assertEqual(self.act(self.alpha, "pharmacy", order_id, "accept").status_code, 409)
        self.assertEqual(self.act(self.alpha, "pharmacy", order_id, "decline").status_code, 409)
        self.act(self.rider, "rider", order_id, "accept")
        self.assertEqual(self.act(self.rider, "rider", order_id, "delivered").status_code, 409)
        # A second rider cannot take, move or track someone else's order.
        other = self.app.test_client()
        self.login(other, "rider2", RIDER_PW, "rider")
        self.assertEqual(self.act(other, "rider", order_id, "accept").status_code, 409)
        self.assertEqual(self.act(other, "rider", order_id, "picked-up").status_code, 409)
        self.assertEqual(other.post(f"/api/rider/orders/{order_id}/location", headers=HEADERS,
                                    json={"lat": 28.9, "lng": 76.6}).status_code, 409)
        self.assertEqual(self.orders_of(other, "rider"), [])

    # -- validation, auth, privacy ------------------------------------
    def test_order_validation(self):
        # A phone typed at checkout is ignored (the account decides), so
        # validation is about the address and the pin.
        bad_address = self.place_order(customer={
            "name": "Test Customer", "phone": "12345", "address": "x",
            "lat": 28.9, "lng": 76.61})
        self.assertEqual(bad_address.status_code, 400)
        self.assertEqual(self.place_order(items=[]).status_code, 400)
        self.assertEqual(self.place_order(
            items=[{"product_id": 99999, "quantity": 1}]).status_code, 400)
        no_pin = self.place_order(customer={
            "name": "Test Customer", "phone": "9876543210",
            "address": "House 1, Rohtak", "lat": None, "lng": None})
        self.assertEqual(no_pin.status_code, 201)  # pin optional now
        self.assertIsNone(no_pin.get_json()["order"]["customer_location"])

    def test_auth_required_roles_and_shop_privacy(self):
        self.login_all()
        order_id, _, _ = self.order_id_and_token()
        anon = self.app.test_client()
        self.assertEqual(anon.get("/api/pharmacy/orders").status_code, 401)
        self.assertEqual(anon.get("/api/rider/orders").status_code, 401)
        self.assertEqual(self.act(anon, "pharmacy", order_id, "accept").status_code, 401)
        self.assertEqual(anon.post("/api/auth/login", headers=HEADERS, json={
            "username": "alpha", "password": "wrong-password",
            "role": "pharmacy"}).status_code, 401)
        self.assertEqual(self.rider.get("/api/pharmacy/orders").status_code, 403)
        self.assertEqual(self.alpha.get("/api/rider/orders").status_code, 403)
        # Once Alpha accepts, Beta cannot see the order at all; Alpha now
        # gets the customer phone it needs for the delivery.
        self.act(self.alpha, "pharmacy", order_id, "accept")
        self.assertEqual(self.orders_of(self.beta, "pharmacy"), [])
        mine = self.orders_of(self.alpha, "pharmacy")
        self.assertEqual(mine[0]["customer"]["phone"], "+919876543210")

    def test_tracking_token(self):
        _, token, _ = self.order_id_and_token()
        self.assertEqual(self.customer.get(f"/api/track/{token}").status_code, 200)
        self.assertEqual(self.customer.get("/api/track/not-a-real-token").status_code, 404)
        self.assertEqual(self.customer.get("/api/track/1").status_code, 404)

    def test_no_inventory_anywhere_in_schema_or_catalog(self):
        conn = connect(self.db_path)
        try:
            tables = [r["name"] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")]
            for table in tables:
                columns = [r["name"].lower() for r in
                           conn.execute(f"PRAGMA table_info({table})")]
                for banned in ("stock", "inventory", "available_qty", "on_hand"):
                    self.assertFalse(any(banned in c for c in columns),
                                     f"{table} has an inventory column: {columns}")
        finally:
            conn.close()
        for product in self.products.values():
            self.assertFalse({"stock", "inventory", "quantity", "available_qty"}
                             & set(product))
            self.assertIn(product["prescription_label"],
                          ("No prescription needed", "Prescription required"))

    def test_pages_health_and_config(self):
        for path in ("/", "/orders", "/api/health", "/api/config", "/api/products"):
            self.assertEqual(self.customer.get(path).status_code, 200, path)
        # A customer is sent back to their own app, never shown a portal.
        for path in ("/pharmacy", "/rider"):
            self.assertEqual(self.customer.get(path).status_code, 302, path)
        config = self.customer.get("/api/config").get_json()
        self.assertEqual(config["linked_pharmacies"], 2)
        self.assertEqual(config["delivery_fee_paise"], 2000)
        self.assertEqual(config["free_delivery_threshold_paise"], 20000)
        self.assertNotIn("pharmacy", config)  # no single configured shop any more
        _, token, _ = self.order_id_and_token()
        self.assertEqual(self.customer.get(f"/track/{token}").status_code, 200)


if __name__ == "__main__":
    unittest.main()
