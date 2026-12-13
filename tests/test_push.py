"""Firebase Cloud Messaging push: token registration, data-only payloads,
real order triggers, and every failure staying harmless.

No test touches the network: the one FCM call (app.push._http_post) and
the credentials are replaced, tokens are obviously fake, and the JWT
test generates a throwaway key in memory. No service-account file is
ever committed.
"""

from __future__ import annotations

import base64
import dataclasses
import io
import json
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from app import push
from app.db import connect
from tests import test_flow as _flow
from tests.test_all_features import prescription_image
from tests.test_flow import HEADERS, RIDER_PW

CUST = "fake-fcm-token-customer-0001"
ALPHA = "fake-fcm-token-alpha-0001"
BETA = "fake-fcm-token-beta-0001"
RIDER = "fake-fcm-token-rider-0001"
_REAL_CREDENTIALS = push._credentials


class FakeResponse:
    def __init__(self, status_code=200, body=None):
        self.status_code = status_code
        self._body = body if body is not None else {"name": "projects/x/messages/1"}

    def json(self):
        return self._body


def fcm_error(status, http, message, code):
    return FakeResponse(http, {"error": {
        "code": http, "message": message, "status": status,
        "details": [{"@type": "type.googleapis.com/google.firebase.fcm.v1.FcmError",
                     "errorCode": code}]}})


class PushTest(_flow.MediNearbyTest):
    def setUp(self):
        super().setUp()
        # Never the project root: a real service-account file a developer
        # happens to have must not make a test send anything.
        self.app.config["MEDINEARBY"] = dataclasses.replace(
            self.app.config["MEDINEARBY"],
            firebase_service_account_file=Path(self.tmp.name) / "absent.json")
        self.sent = []          # (url, payload) per FCM call
        self.responses = {}     # token -> FakeResponse / Exception
        self.creds = ("medinearby-test", "fake-access-token")

        def fake_post(url, access_token, payload):
            self.sent.append((url, payload))
            result = self.responses.get(payload["message"]["token"],
                                        FakeResponse())
            if isinstance(result, Exception):
                raise result
            return result

        for target, fake in (("_http_post", fake_post),
                             ("_credentials", lambda config: self.creds)):
            patcher = patch.object(push, target, fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.login_all()

    # -- helpers ------------------------------------------------------
    def register(self, client, token, app_name, **extra):
        return client.post("/api/push/register", headers=HEADERS, json={
            "token": token, "platform": "android", "app": app_name, **extra})

    def register_all(self):
        self.assertEqual(self.register(self.customer, CUST, "customer").status_code, 200)
        self.assertEqual(self.register(self.alpha, ALPHA, "partner").status_code, 200)
        self.assertEqual(self.register(self.beta, BETA, "partner").status_code, 200)
        self.assertEqual(self.register(self.rider, RIDER, "partner").status_code, 200)
        self.sent.clear()

    def messages(self, type_=None):
        found = [p["message"] for _url, p in self.sent]
        return [m for m in found if type_ is None or m["data"]["type"] == type_]

    def tokens_of(self, type_):
        return {m["token"] for m in self.messages(type_)}

    def sql(self, query, *args):
        conn = connect(self.db_path)
        rows = conn.execute(query, args).fetchall()
        conn.commit(); conn.close()
        return rows

    def shift(self, order_id, minutes):
        conn = connect(self.db_path)
        for table, where, cols in (("orders", "id", ("created_at", "updated_at")),
                                   ("order_events", "order_id", ("created_at",))):
            for row in conn.execute(f"SELECT * FROM {table} WHERE {where} = ?",
                                    (order_id,)).fetchall():
                for col in cols:
                    when = datetime.fromisoformat(row[col]) - timedelta(minutes=minutes)
                    conn.execute(f"UPDATE {table} SET {col} = ? WHERE id = ?",
                                 (when.isoformat(), row["id"]))
        conn.commit(); conn.close()

    # -- registration ---------------------------------------------------
    def test_register_unregister_auth_and_role_app_match(self):
        guest = self.app.test_client()
        self.assertEqual(self.register(guest, ALPHA, "partner").status_code, 401)
        # Cookie auth still needs the CSRF header.
        self.assertEqual(self.alpha.post("/api/push/register", json={
            "token": ALPHA, "platform": "android", "app": "partner"}).status_code, 400)
        # A customer phone can never be rung as a shop, or the reverse.
        self.assertEqual(self.register(self.customer, CUST, "partner").status_code, 403)
        self.assertEqual(self.register(self.alpha, ALPHA, "customer").status_code, 403)
        self.assertEqual(self.register(self.rider, RIDER, "customer").status_code, 403)
        self.assertEqual(self.register(self.alpha, ALPHA, "shop").status_code, 400)
        for bad in ("", "short", "has spaces in it........", "x" * 5000, 12345, None):
            self.assertEqual(self.alpha.post("/api/push/register", headers=HEADERS,
                             json={"token": bad, "app": "partner"}).status_code, 400, bad)
        ok = self.register(self.alpha, ALPHA, "partner")
        self.assertEqual((ok.status_code, ok.get_json()), (200, {"status": "registered"}))
        # Bearer (the Android app) needs no CSRF header.
        login = self.app.test_client().post("/api/auth/token", json={
            "username": "rider", "password": RIDER_PW, "role": "rider"})
        self.assertEqual(login.status_code, 200, login.get_json())
        bearer = {"Authorization": "Bearer " + login.get_json()["access_token"]}
        self.assertEqual(self.app.test_client().post(
            "/api/push/register", headers=bearer, json={
                "token": RIDER, "platform": "android",
                "app": "partner"}).status_code, 200)
        # Unregister deletes only your own token.
        self.assertEqual(self.beta.post("/api/push/unregister", headers=HEADERS,
                         json={"token": ALPHA}).get_json(), {"status": "unregistered"})
        self.assertEqual(len(self.sql("SELECT * FROM push_tokens WHERE token=?", ALPHA)), 1)
        self.alpha.post("/api/push/unregister", headers=HEADERS, json={"token": ALPHA})
        self.assertEqual(self.sql("SELECT * FROM push_tokens WHERE token=?", ALPHA), [])
        self.assertEqual(guest.post("/api/push/unregister", headers=HEADERS,
                         json={"token": RIDER}).status_code, 401)

    def test_token_reassignment_and_stale_pruning(self):
        self.register(self.alpha, ALPHA, "partner")
        self.register(self.rider, ALPHA, "partner")  # same phone, rider login now
        rows = self.sql("SELECT u.role, t.app FROM push_tokens t"
                        " JOIN users u ON u.id=t.user_id WHERE t.token=?", ALPHA)
        self.assertEqual([(r["role"], r["app"]) for r in rows], [("rider", "partner")])
        self.order_id_and_token()
        self.assertEqual(self.messages(), [])  # the shop no longer holds that phone
        # A token no app refreshed in 90 days is neither sent to nor kept.
        self.register(self.beta, BETA, "partner")
        old = (datetime.now().astimezone() - timedelta(days=91)).isoformat()
        self.sql("UPDATE push_tokens SET updated_at=? WHERE token=?", old, BETA)
        self.sent.clear(); self.order_id_and_token()
        self.assertNotIn(BETA, self.tokens_of("new_order"))
        self.register(self.customer, CUST, "customer")  # registration prunes
        self.assertEqual(self.sql("SELECT * FROM push_tokens WHERE token=?", BETA), [])

    # -- payload and triggers -------------------------------------------
    def test_new_order_alarms_pharmacies_only_with_private_payload(self):
        self.register_all()
        order_id, _token, data = self.order_id_and_token()
        code = data["order"]["code"]
        self.assertEqual(self.tokens_of("new_order"), {ALPHA, BETA})
        self.assertEqual(len(self.messages()), 2)  # not the rider, not the customer
        url, _payload = self.sent[0]
        self.assertEqual(url, "https://fcm.googleapis.com/v1/projects/"
                              "medinearby-test/messages:send")
        for message in self.messages():
            self.assertEqual(set(message), {"token", "data", "android"})
            self.assertEqual(message["data"], {"type": "new_order", "order_code": code})
            self.assertEqual(message["android"], {
                "priority": "HIGH", "ttl": "600s",
                "collapse_key": f"new_order-{code}"})
            blob = json.dumps(message)
            for private in ("Test Customer", "9876543210", "Model Town", "Crocin",
                            "Electral", "paise", "total", "prescription", "House 1"):
                self.assertNotIn(private, blob)

    def test_demo_payment_success_pushes_exactly_once(self):
        self.register_all()
        payload = {"customer": {"name": "Test Customer", "phone": "9876543210",
                                "address": "House 1, Model Town, Rohtak", "notes": "",
                                "lat": 28.90, "lng": 76.61},
                   "items": self.small_items(), "payment_method": "demo_upi_qr"}
        attempt = self.customer.post("/api/orders", headers=HEADERS, json=payload)
        self.assertEqual(attempt.status_code, 200, attempt.get_json())
        self.assertEqual(self.messages(), [])  # a pending QR rings nobody
        token = attempt.get_json()["demo_payment"]["token"]
        self.assertEqual(self.customer.post(
            f"/api/demo-payments/{token}/success", headers=HEADERS).status_code, 201)
        self.assertEqual(self.tokens_of("new_order"), {ALPHA, BETA})
        self.sent.clear()
        duplicate = self.customer.post(f"/api/demo-payments/{token}/success",
                                       headers=HEADERS)
        self.assertEqual(duplicate.status_code, 200)
        self.assertEqual(self.messages(), [])  # idempotent repeat: no second alarm

    def test_accept_rider_verification_and_customer_updates(self):
        self.register_all()
        order_id, _t, data = self.order_id_and_token()
        code = data["order"]["code"]; self.sent.clear()
        self.assertEqual(self.act(self.alpha, "pharmacy", order_id, "accept").status_code, 200)
        self.assertEqual(self.tokens_of("rider_order"), {RIDER})
        self.assertEqual(self.messages("rider_order")[0]["data"],
                         {"type": "rider_order", "order_code": code})
        self.assertEqual(self.messages("order_update")[0]["data"],
                         {"type": "order_update", "order_code": code, "status": "ACCEPTED"})
        self.assertEqual(self.messages("order_update")[0]["android"]["ttl"], "3600s")
        self.sent.clear()
        self.assertEqual(self.act(self.rider, "rider", order_id, "accept").status_code, 200)
        self.assertEqual([m["data"]["status"] for m in self.messages("order_update")],
                         ["RIDER_ASSIGNED"])
        self.sent.clear()
        self.verify_order(order_id)  # unknown barcode -> pharmacy confirms -> customer
        self.assertEqual([m["data"] for m in self.messages("verification")],
                         [{"type": "verification", "order_code": code}])
        self.assertEqual(self.tokens_of("verification"), {CUST})
        self.sent.clear()
        self.assertEqual(self.act(self.rider, "rider", order_id, "picked-up").status_code, 200)
        self.assertEqual(self.act(self.rider, "rider", order_id, "delivered").status_code, 200)
        self.assertEqual([m["data"]["status"] for m in self.messages("order_update")],
                         ["PICKED_UP", "DELIVERED"])
        self.assertTrue(all(m["token"] == CUST for m in self.messages()))

    def test_prescription_rider_only_after_pharmacist_verifies(self):
        self.register_all()
        payload = {"customer": {"name": "Test Customer", "phone": "9876543210",
                                "address": "House 1, Model Town, Rohtak", "notes": "",
                                "lat": 28.90, "lng": 76.61},
                   "items": self.items(("MED-024", 1)),
                   "patient_name": "Test Customer", "prescription_consent": True}
        response = self.customer.post("/api/orders", headers=HEADERS, data={
            "order": json.dumps(payload),
            "prescription": (io.BytesIO(prescription_image(3)), "rx.jpg")},
            content_type="multipart/form-data")
        self.assertEqual(response.status_code, 201, response.get_json())
        order_id = response.get_json()["order"]["id"]; self.sent.clear()
        self.act(self.alpha, "pharmacy", order_id, "accept")
        self.assertEqual(self.messages("rider_order"), [])  # not rider-visible yet
        self.assertEqual([m["data"]["status"] for m in self.messages("order_update")],
                         ["VERIFYING_PRESCRIPTION"])
        self.sent.clear()
        self.assertEqual(self.alpha.post(
            f"/api/pharmacy/orders/{order_id}/verify-prescription",
            headers=HEADERS).status_code, 200)
        self.assertEqual(self.tokens_of("rider_order"), {RIDER})
        self.assertEqual([m["data"]["status"] for m in self.messages("order_update")],
                         ["ACCEPTED"])

    def test_rebroadcast_remaining_shops_and_rider_drop(self):
        self.register_all()
        order_id, _t, _d = self.order_id_and_token()
        self.act(self.alpha, "pharmacy", order_id, "accept"); self.sent.clear()
        cancelled = self.alpha.post(f"/api/pharmacy/orders/{order_id}/cancel",
                                    headers=HEADERS,
                                    json={"reason": "pack damaged at the last moment"})
        self.assertEqual(cancelled.get_json()["status"], "SEARCHING")
        self.assertEqual(self.tokens_of("new_order"), {BETA})  # never the canceller
        self.assertEqual([m["data"]["status"] for m in self.messages("order_update")],
                         ["SEARCHING"])
        self.act(self.beta, "pharmacy", order_id, "accept")
        self.act(self.rider, "rider", order_id, "accept"); self.sent.clear()
        dropped = self.rider.post(f"/api/rider/orders/{order_id}/drop",
                                  headers=HEADERS, json={"reason": "bike problem"})
        self.assertEqual(dropped.status_code, 200, dropped.get_json())
        self.assertEqual(self.messages("rider_order"), [])  # only rider, and he said no
        self.assertEqual([m["data"]["status"] for m in self.messages("order_update")],
                         ["ACCEPTED"])

    def test_unavailable_timeout_once_cancelled_and_delivery_failed(self):
        self.register_all()
        order_id, _t, _d = self.order_id_and_token(); self.sent.clear()
        self.act(self.alpha, "pharmacy", order_id, "decline")
        self.assertEqual(self.messages(), [])  # still searching
        self.act(self.beta, "pharmacy", order_id, "decline")
        self.assertEqual([m["data"]["status"] for m in self.messages("order_update")],
                         ["UNAVAILABLE"])
        # Lazy timeout: one push on the real transition, none on later reads.
        order_id, _t, _d = self.order_id_and_token(); self.shift(order_id, 11)
        self.sent.clear(); self.customer.get("/api/customer/orders")
        self.assertEqual([m["data"]["status"] for m in self.messages("order_update")],
                         ["TIMED_OUT"])
        self.sent.clear(); self.customer.get("/api/customer/orders")
        self.assertEqual(self.messages(), [])
        # Customer cancellation, then a failed delivery on a fresh order.
        order_id, _t, _d = self.order_id_and_token(); self.sent.clear()
        self.customer.post(f"/api/customer/orders/{order_id}/cancel",
                           headers=HEADERS, json={"reason": "not needed"})
        self.assertEqual([m["data"]["status"] for m in self.messages("order_update")],
                         ["CANCELLED"])
        order_id, _t, _d = self.order_id_and_token()
        self.act(self.alpha, "pharmacy", order_id, "accept")
        self.act(self.rider, "rider", order_id, "accept"); self.sent.clear()
        self.verify_order(order_id)  # barcodes known by now: straight to customer
        self.assertEqual(self.tokens_of("verification"), {CUST})
        self.act(self.rider, "rider", order_id, "picked-up"); self.sent.clear()
        failed = self.rider.post(f"/api/rider/orders/{order_id}/delivery-failed",
                                 headers=HEADERS, json={"reason": "no answer"})
        self.assertEqual(failed.status_code, 200, failed.get_json())
        self.assertEqual([m["data"]["status"] for m in self.messages("order_update")],
                         ["DELIVERY_FAILED"])

    # -- failures stay harmless -------------------------------------------
    def test_no_credentials_leaves_order_flow_unchanged(self):
        config = self.app.config["MEDINEARBY"]
        self.assertIsNone(_REAL_CREDENTIALS(config))  # absent file: push off
        Path(config.firebase_service_account_file).write_text("{not json")
        self.assertIsNone(_REAL_CREDENTIALS(config))  # invalid file: still off
        Path(config.firebase_service_account_file).write_text(
            json.dumps({"project_id": "x"}))
        self.assertIsNone(_REAL_CREDENTIALS(config))  # incomplete: still off
        self.creds = None
        self.register_all()
        order_id, token, _d = self.order_id_and_token()
        self.assertEqual(self.act(self.alpha, "pharmacy", order_id, "accept").status_code, 200)
        self.assertEqual(self.tracked(token)["status"], "ACCEPTED")
        self.assertEqual(self.messages(), [])

    def test_push_exceptions_never_break_an_order(self):
        self.register_all()
        self.responses = {ALPHA: ConnectionError("fcm down"),
                          BETA: TimeoutError("slow")}
        order_id, token, _d = self.order_id_and_token()
        self.assertEqual(self.tracked(token)["status"], "SEARCHING")
        with patch.object(push, "_credentials",
                          side_effect=RuntimeError("oauth exploded")):
            self.assertEqual(self.act(self.alpha, "pharmacy", order_id,
                                      "accept").status_code, 200)
        self.assertEqual(self.tracked(token)["status"], "ACCEPTED")

    def test_dead_tokens_pruned_but_payload_errors_are_not(self):
        self.register_all()
        self.responses = {
            ALPHA: fcm_error("NOT_FOUND", 404, "Requested entity was not found.",
                             "UNREGISTERED"),
            BETA: fcm_error("INVALID_ARGUMENT", 400,
                            "The registration token is not a valid FCM token",
                            "INVALID_ARGUMENT")}
        self.order_id_and_token()
        self.assertEqual({r["token"] for r in self.sql("SELECT token FROM push_tokens")},
                         {CUST, RIDER})
        # A 400 about the message itself must not wipe every device.
        self.register(self.alpha, ALPHA, "partner")
        self.responses = {ALPHA: fcm_error("INVALID_ARGUMENT", 400,
                                           "Invalid ttl value", "INVALID_ARGUMENT")}
        self.order_id_and_token()
        self.assertIn(ALPHA, {r["token"] for r in self.sql("SELECT token FROM push_tokens")})

    def test_service_account_jwt_and_token_cache(self):
        try:
            from cryptography.hazmat.primitives import hashes, serialization
            from cryptography.hazmat.primitives.asymmetric import padding, rsa
        except ImportError:
            self.skipTest("cryptography not installed")
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = key.private_bytes(serialization.Encoding.PEM,
                                serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
        config = self.app.config["MEDINEARBY"]
        Path(config.firebase_service_account_file).write_text(json.dumps({
            "type": "service_account", "project_id": "medinearby-test",
            "private_key_id": "fake-kid", "private_key": pem,
            "client_email": "fake@medinearby-test.iam.gserviceaccount.com",
            "token_uri": "https://oauth2.googleapis.com/token"}))
        calls = []

        def fake_oauth(url, data=None, timeout=None):
            calls.append((url, data, timeout))
            return FakeResponse(200, {"access_token": "fake-oauth-token",
                                      "expires_in": 3600})

        with patch.object(push.requests, "post", fake_oauth):
            self.assertEqual(_REAL_CREDENTIALS(config),
                             ("medinearby-test", "fake-oauth-token"))
            self.assertEqual(_REAL_CREDENTIALS(config),
                             ("medinearby-test", "fake-oauth-token"))
        self.assertEqual(len(calls), 1)  # cached until near expiry
        url, data, timeout = calls[0]
        self.assertEqual((url, timeout), ("https://oauth2.googleapis.com/token", 5))
        self.assertEqual(data["grant_type"],
                         "urn:ietf:params:oauth:grant-type:jwt-bearer")
        header, claims, signature = data["assertion"].split(".")

        def decode(part):
            return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))

        self.assertEqual(decode(header), {"alg": "RS256", "typ": "JWT", "kid": "fake-kid"})
        body = decode(claims)
        self.assertEqual(body["iss"], "fake@medinearby-test.iam.gserviceaccount.com")
        self.assertEqual(body["scope"],
                         "https://www.googleapis.com/auth/firebase.messaging")
        self.assertEqual(body["exp"] - body["iat"], 3600)
        key.public_key().verify(  # a real RS256 signature, not a look-alike
            base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4)),
            f"{header}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256())


# PushTest reuses the flow fixtures/helpers only; the flow tests
# themselves already run in tests.test_flow, so do not run them twice.
for _name in vars(_flow.MediNearbyTest):
    if _name.startswith("test_"):
        setattr(PushTest, _name, None)
del _name
