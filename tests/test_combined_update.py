"""3-minute verification, optional pin, alerts On/Off, duplicate signup."""
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from app import push
from app.db import connect
from tests import test_flow as F, test_verification as V
from tests.test_flow import HEADERS

class Combined(unittest.TestCase):
    setUp = F.MediNearbyTest.setUp; tearDown = F.MediNearbyTest.tearDown
    login = F.MediNearbyTest.login; login_all = F.MediNearbyTest.login_all
    items = F.MediNearbyTest.items; small_items = F.MediNearbyTest.small_items
    place_order = F.MediNearbyTest.place_order
    order_id_and_token = F.MediNearbyTest.order_id_and_token
    act = F.MediNearbyTest.act; orders_of = F.MediNearbyTest.orders_of
    verify_order = F.MediNearbyTest.verify_order; tracked = F.MediNearbyTest.tracked
    assigned = V.VerificationTest.assigned; scan = V.VerificationTest.scan
    confirm = V.VerificationTest.confirm; decide = V.VerificationTest.decide

    def sql(self, q, *a):
        c = connect(self.db_path); r = c.execute(q, a).fetchall()
        c.commit(); c.close(); return r

    def test_duplicate_signup_variants(self):
        for m in ("+91 98765 43210", "09876543210", "9876543210"):
            c = self.app.test_client()
            r = c.post("/api/auth/customer/signup", headers=HEADERS, json={
                "name": "Again", "mobile": m, "password": "another-password"})
            self.assertEqual(r.status_code, 409, m)
            self.assertEqual(r.get_json()["code"], "account_exists")
            self.assertEqual(r.get_json()["error"],
                             "You already have an account. Please log in.")

    def test_address_only_and_pin_and_half_pin(self):
        self.login_all()
        oid, tok, d = self.order_id_and_token(customer={
            "name": "Test", "address": "House 1, Model Town, Rohtak 124001"})
        self.assertIsNone(d["order"]["customer_location"])
        self.assertIsNone(self.sql("SELECT customer_lat FROM orders WHERE id=?", oid)[0][0])
        self.assertEqual(self.act(self.alpha, "pharmacy", oid, "accept").status_code, 200)
        o = self.tracked(tok)
        self.assertIsNone(o["customer_location"])
        old = (datetime.now(timezone.utc) - timedelta(minutes=55)).isoformat()
        self.sql("UPDATE orders SET created_at=? WHERE id=?", old, oid)
        self.assertIn("no map pin", self.tracked(tok)["estimate"]["basis"])
        self.assertEqual(self.orders_of(self.alpha, "pharmacy")[0]["customer"]["address"],
                         "House 1, Model Town, Rohtak 124001")
        self.assertEqual(self.place_order(customer={"name": "T",
            "address": "House 1, Rohtak", "lat": 28.9}).status_code, 400)
        _, _, d = self.order_id_and_token()
        self.assertEqual(d["order"]["customer_location"], {"lat": 28.90, "lng": 76.61})

    def test_alerts_off_suppresses_push_but_order_visible(self):
        self.login_all()
        for client, tok in ((self.alpha, "tok-alpha-1234567890"),
                            (self.beta, "tok-beta-1234567890")):
            client.post("/api/push/register", headers=HEADERS, json={
                "token": tok, "platform": "android", "app": "partner"})
        self.assertEqual(self.customer.post("/api/pharmacy/alerts", headers=HEADERS,
                         json={"enabled": False}).status_code, 403)
        self.assertEqual(self.rider.post("/api/pharmacy/alerts", headers=HEADERS,
                         json={"enabled": False}).status_code, 403)
        r = self.alpha.post("/api/pharmacy/alerts", headers=HEADERS, json={"enabled": False})
        self.assertEqual(r.get_json(), {"alerts_enabled": False})
        sent = []
        class Resp: status_code = 200
        with patch.object(push, "_credentials", lambda c: ("t", "x")), \
             patch.object(push, "_http_post",
                          lambda u, t, p: (sent.append(p), Resp())[1]):
            oid, _, _ = self.order_id_and_token()
        tokens = {p["message"]["token"] for p in sent
                  if p["message"]["data"]["type"] == "new_order"}
        self.assertNotIn("tok-alpha-1234567890", tokens)
        self.assertIn("tok-beta-1234567890", tokens)
        data = self.alpha.get("/api/pharmacy/orders").get_json()
        self.assertFalse(data["alerts_enabled"])
        self.assertIn(oid, [o["id"] for o in data["orders"]])  # quiet, not lost
        self.alpha.post("/api/pharmacy/alerts", headers=HEADERS, json={"enabled": True})
        self.assertTrue(self.alpha.get("/api/pharmacy/orders").get_json()["alerts_enabled"])

    def ready(self, oid):
        self.assertEqual(self.scan(oid).status_code, 200)
        if self.sql("SELECT state FROM order_verifications WHERE order_id=?", oid)[0][0] == "awaiting_pharmacy":
            self.assertEqual(self.confirm(oid).status_code, 200)

    def test_timer_timeout_not_acceptance_pickup_and_cancel(self):
        oid, tok = self.assigned((("MED-001", 1), ("MED-014", 1)))  # multi-item
        self.scan(oid)
        v = self.tracked(tok)["verification"]
        self.assertEqual(v["state"], "awaiting_pharmacy")
        self.assertIsNone(v["ready_at"])  # clock not started before shop confirms
        self.confirm(oid)
        v = self.tracked(tok)["verification"]
        self.assertEqual(v["response_seconds"], 180)
        self.assertTrue(170 <= v["seconds_left"] <= 180)
        self.assertEqual(len(v["items"]), 2)
        self.assertEqual(self.act(self.rider, "rider", oid, "picked-up").status_code, 409)
        # Shift stored server time past 3 minutes; NO poll before pickup.
        past = (datetime.now(timezone.utc) - timedelta(seconds=181)).isoformat()
        self.sql("UPDATE order_verifications SET ready_at=? WHERE order_id=?", past, oid)
        self.assertEqual(self.act(self.rider, "rider", oid, "picked-up").status_code, 200)
        o = self.tracked(tok)
        self.assertEqual(o["verification"]["state"], "timed_out")
        self.assertIsNone(o["verification"]["accepted_at"])
        self.assertIsNotNone(o["verification"]["timed_out_at"])
        self.assertEqual(len(o["verification"]["items"]), 2)  # details still visible
        r = self.customer.post(f"/api/customer/orders/{oid}/cancel",
                               headers=HEADERS, json={})
        self.assertIn(r.status_code, (400, 409))

    def test_reject_resets_and_cancel_before_pickup(self):
        oid, tok = self.assigned()
        self.ready(oid)
        r = self.decide(oid, {"accept": False, "reason": "Expiry too near"})
        self.assertEqual(r.get_json()["order"]["verification"]["state"], "rejected")
        self.assertEqual(self.act(self.rider, "rider", oid, "picked-up").status_code, 409)
        self.ready(oid)
        v = self.tracked(tok)["verification"]
        self.assertEqual(v["state"], "awaiting_customer")
        self.assertTrue(v["seconds_left"] > 170)  # fresh 3 minutes
        r = self.customer.post(f"/api/customer/orders/{oid}/cancel",
                               headers=HEADERS, json={"reason": "Changed mind"})
        self.assertEqual(r.status_code, 200, r.get_json())

if __name__ == "__main__":
    unittest.main()
