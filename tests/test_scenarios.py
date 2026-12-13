"""Order scenarios: countdown, delay, cancellation, timeout, changes."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.db import connect
from tests import test_flow as _flow
from tests.test_flow import HEADERS, signup_customer


class ScenarioTest(_flow.MediNearbyTest):
    def shift(self, order_id, minutes):
        conn = connect(self.db_path)
        for table, where in (("orders", "id"), ("order_events", "order_id")):
            cols = ("created_at", "updated_at") if table == "orders" else ("created_at",)
            for row in conn.execute(f"SELECT * FROM {table} WHERE {where} = ?",
                                    (order_id,)).fetchall():
                for col in cols:
                    when = datetime.fromisoformat(row[col]) - timedelta(minutes=minutes)
                    conn.execute(f"UPDATE {table} SET {col} = ? WHERE id = ?",
                                 (when.isoformat(), row["id"]))
        conn.commit(); conn.close()

    def accepted(self):
        self.login_all()
        order_id, token, _ = self.order_id_and_token()
        self.assertEqual(self.act(self.alpha, "pharmacy", order_id, "accept").status_code, 200)
        return order_id, token

    def test_countdown_from_server_and_delayed_past_promise(self):
        order_id, token = self.accepted()
        order = self.tracked(token)
        self.assertTrue(2300 < order["remaining_seconds"] <= 2400)
        self.assertIsNotNone(order["promise_at"])
        self.assertFalse(order["delayed"])
        self.shift(order_id, 50)
        order = self.tracked(token)
        self.assertTrue(order["delayed"])
        self.assertTrue(order["delay"]["past_promise"])
        self.assertEqual(order["delay"]["delayed_by_minutes"], 10)
        self.assertLess(order["remaining_seconds"], 0)
        self.assertEqual(order["status"], "ACCEPTED")  # still alive
        mine = self.customer.get("/api/customer/orders").get_json()["orders"][0]
        self.assertTrue(mine["delayed"])
        shop = self.orders_of(self.alpha, "pharmacy")[0]
        self.assertEqual(shop["delay"]["delayed_by_minutes"], 10)
        self.assertLess(self.orders_of(self.rider, "rider")[0]["remaining_seconds"], 0)

    def test_stage_delay_before_promise(self):
        self.login_all()
        order_id, token, _ = self.order_id_and_token()
        self.shift(order_id, 5)  # searching threshold 3, timeout 10
        order = self.tracked(token)
        self.assertTrue(order["delayed"])
        self.assertFalse(order["delay"]["past_promise"])
        self.assertIn("finding a pharmacy", order["delay"]["message"])

    def test_timeout_distinct_from_unavailable_and_no_late_accept(self):
        self.login_all()
        order_id, token, _ = self.order_id_and_token()
        self.shift(order_id, 11)
        order = self.tracked(token)
        self.assertEqual(order["status"], "TIMED_OUT")
        self.assertEqual(order["outcome"]["title"], "No pharmacy accepted in time")
        self.assertEqual(self.act(self.alpha, "pharmacy", order_id, "accept").status_code, 409)
        other_id, other_token, _ = self.order_id_and_token()
        self.act(self.alpha, "pharmacy", other_id, "decline")
        self.act(self.beta, "pharmacy", other_id, "decline")
        self.assertEqual(self.tracked(other_token)["status"], "UNAVAILABLE")

    def test_customer_cancel_reason_visibility_and_first_order(self):
        order_id, token = self.accepted()
        stranger = self.app.test_client()
        signup_customer(stranger, mobile="9812345678")
        self.assertEqual(stranger.post(f"/api/customer/orders/{order_id}/cancel",
                                       headers=HEADERS, json={}).status_code, 404)
        response = self.customer.post(f"/api/customer/orders/{order_id}/cancel",
                                      headers=HEADERS, json={"reason": "Got it nearby"})
        self.assertEqual(response.status_code, 200)
        order = response.get_json()["order"]
        self.assertEqual((order["status"], order["cancelled_by"], order["cancel_reason"]),
                         ("CANCELLED", "customer", "Got it nearby"))
        self.assertIsNotNone(order["cancelled_at"])
        self.assertEqual(self.orders_of(self.alpha, "pharmacy")[0]["status"], "CANCELLED")
        self.assertIn("FIRST_ORDER",
                      self.quote(self.small_items())["free_delivery_reasons"])

    def test_no_cancel_after_pickup_and_stale_gps_and_late_delivery(self):
        order_id, token = self.accepted()
        self.act(self.rider, "rider", order_id, "accept")
        self.verify_order(order_id)  # real flow; pickup is blocked without it
        self.act(self.rider, "rider", order_id, "picked-up")
        self.assertEqual(self.customer.post(f"/api/customer/orders/{order_id}/cancel",
                                            headers=HEADERS, json={}).status_code, 409)
        self.rider.post(f"/api/rider/orders/{order_id}/location", headers=HEADERS,
                        json={"lat": 28.9, "lng": 76.61})
        conn = connect(self.db_path)
        old = (datetime.now(timezone.utc) - timedelta(minutes=6)).isoformat()
        conn.execute("UPDATE orders SET rider_location_at = ? WHERE id = ?", (old, order_id))
        conn.commit(); conn.close()
        self.assertTrue(self.tracked(token)["gps_stale"])
        self.shift(order_id, 50)
        self.act(self.rider, "rider", order_id, "delivered")
        order = self.tracked(token)
        self.assertFalse(order["delivery"]["on_time"])
        self.assertGreaterEqual(order["delivery"]["time_taken_minutes"], 50)
        self.assertIsNone(order["remaining_seconds"])

    def test_pharmacy_cancel_rebroadcasts_excluding_itself(self):
        order_id, token = self.accepted()
        response = self.alpha.post(f"/api/pharmacy/orders/{order_id}/cancel",
                                   headers=HEADERS, json={"reason": "Strip finished"})
        self.assertEqual(response.get_json()["status"], "SEARCHING")
        self.assertEqual(self.orders_of(self.alpha, "pharmacy"), [])
        self.assertEqual([o["id"] for o in self.orders_of(self.beta, "pharmacy")], [order_id])
        events = self.tracked(token)["events"]
        self.assertIn("PHARMACY_CHANGED", [e["status"] for e in events])
        self.assertIn("Strip finished", " ".join(e["detail"] for e in events))

    def test_pharmacy_cancel_with_none_left_cancels(self):
        self.login_all()
        order_id, token, _ = self.order_id_and_token()
        self.act(self.beta, "pharmacy", order_id, "decline")
        self.act(self.alpha, "pharmacy", order_id, "accept")
        self.assertEqual(self.alpha.post(f"/api/pharmacy/orders/{order_id}/cancel",
                                         headers=HEADERS, json={}).status_code, 400)
        response = self.alpha.post(f"/api/pharmacy/orders/{order_id}/cancel",
                                   headers=HEADERS, json={"reason": "Shop closing"})
        self.assertEqual(response.get_json()["status"], "CANCELLED")
        order = self.tracked(token)
        self.assertEqual((order["cancelled_by"], order["cancel_reason"]),
                         ("pharmacy", "Shop closing"))

    def test_rider_drop_returns_to_finding_rider(self):
        order_id, token = self.accepted()
        self.act(self.rider, "rider", order_id, "accept")
        response = self.rider.post(f"/api/rider/orders/{order_id}/drop",
                                   headers=HEADERS, json={"reason": "Bike problem"})
        self.assertEqual(response.status_code, 200)
        order = self.tracked(token)
        self.assertEqual(order["status"], "ACCEPTED")
        self.assertIsNone(order["rider_name"])
        self.assertIn("RIDER_CHANGED", [e["status"] for e in order["events"]])

    def test_demo_cli_countdown_near_zero(self):
        order_id, token = self.accepted()
        code = self.tracked(token)["code"]
        root = Path(__file__).resolve().parent.parent
        env = {**os.environ, "DATABASE_PATH": str(self.db_path)}
        run = subprocess.run([sys.executable, "demo_order.py", "countdown", code, "60"],
                             cwd=root, env=env, input="yes\n", text=True,
                             capture_output=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertTrue(45 < self.tracked(token)["remaining_seconds"] <= 60)
        # No web route for it, for anyone.
        self.assertEqual(self.customer.get("/demo_order.py").status_code, 404)

    def test_delayed_estimate_ticks_down_and_extends_honestly(self):
        order_id, token = self.accepted()
        self.shift(order_id, 45)  # past promise, stage estimate not exhausted? see below
        first = self.tracked(token)
        self.assertIsNotNone(first["estimate"])
        self.assertIn("keeping your medicine ready", first["activity"]["message"])
        self.assertIsNotNone(first["activity"]["last_update_at"])
        self.shift(order_id, 1)
        second = self.tracked(token)
        # Minute by minute down, or a disclosed 5-minute extension when the
        # stage outlasts its estimate - never stuck at zero, never silent.
        if second["estimate"]["extended"] and not first["estimate"]["extended"]:
            self.assertIn("taking longer than expected", second["estimate"]["message"])
        else:
            self.assertEqual(second["estimate"]["remaining_minutes"],
                             first["estimate"]["remaining_minutes"] - 1
                             if first["estimate"]["remaining_minutes"] > 1
                             else 5)
        self.shift(order_id, 120)
        late = self.tracked(token)
        self.assertTrue(late["estimate"]["extended"])
        self.assertGreaterEqual(late["estimate"]["remaining_minutes"], 1)
        self.assertIn("estimate has been updated", late["estimate"]["message"])


# The base class's own tests already run in tests.test_flow.
for _name in list(vars(_flow.MediNearbyTest)):
    if _name.startswith("test_") and _name not in vars(ScenarioTest):
        setattr(ScenarioTest, _name, None)
