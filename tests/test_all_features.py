"""Medicine library, salt-matching, scanner, scheduled meds, app API, PWA."""

from __future__ import annotations

import io
import json
import random
import sqlite3
import struct
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw
from PIL.PngImagePlugin import PngInfo

from app import create_app, scanner
from app.auth import create_or_update_pharmacy, create_or_update_user
from app.catalog_import import import_items, parse_catalog_csv
from app.db import connect
from tests.test_flow import (CUSTOMER_PW, HEADERS, RIDER_PW, SHOP_A, SHOP_B,
                             SHOP_PW, signup_customer)

ROOT = Path(__file__).resolve().parent.parent


def prescription_image(seed=1, size=(1200, 900), fmt="JPEG", camera=True,
                       png_text=None):
    """Synthetic, clearly fake test image with document-like detail."""
    rng = random.Random(seed)
    img = Image.new("RGB", size, (248, 246, 238))
    draw = ImageDraw.Draw(img)
    draw.rectangle([30, 30, size[0] - 30, 130], outline=(20, 60, 90), width=5)
    draw.text((60, 60), f"TEST CLINIC {seed} - SYNTHETIC, NOT A REAL PRESCRIPTION",
              fill=(10, 10, 10))
    y = 180
    while y < size[1] - 80:
        x = 60 + rng.randint(0, 180)
        draw.line([x, y, x + rng.randint(250, 700), y + rng.randint(-6, 6)],
                  fill=(25, 25, 60), width=4)
        draw.text((x, y + 8), f"test line {seed} {y} medicine dosage morning night",
                  fill=(15, 15, 15))
        y += 58
    # Big seed-dependent blocks so different test images are not near-duplicates.
    for i in range(6):
        x, y = rng.randint(0, size[0] - 220), rng.randint(0, size[1] - 160)
        draw.rectangle([x, y, x + 180, y + 60], outline=(90, 30, 30), width=6)
    buffer = io.BytesIO()
    if fmt == "JPEG":
        exif = Image.Exif()
        if camera:
            exif[271], exif[272] = "TestPhone", "TestPhone Camera 1"
            exif[306] = "2026:12:01 10:00:00"
        img.save(buffer, "JPEG", quality=88, exif=exif)
    else:
        info = PngInfo()
        for key, value in (png_text or {}).items():
            info.add_text(key, value)
        img.save(buffer, "PNG", pnginfo=info)
    return buffer.getvalue()


def extraction(**overrides):
    data = {
        "doctor_name": "Dr Test Doctor", "registration_number": "HN-TEST-1234",
        "patient_name": "Test Customer",
        "date": (date.today() - timedelta(days=10)).isoformat(),
        "signature_or_stamp": True, "repeat_instruction": None,
        "medicines": [{"name": "Cetzine 10", "strength": "10 mg",
                       "dosage": "night", "quantity_or_duration": "10 tablets"}],
        "serious_inconsistencies": [], "unreadable": False,
    }
    data.update(overrides)
    return data


class AllFeaturesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test.db"
        self.app = create_app({"database_path": self.db_path})
        conn = connect(self.db_path)
        create_or_update_pharmacy(conn, "alpha", SHOP_PW, "Alpha Owner", **SHOP_A)
        create_or_update_pharmacy(conn, "beta", SHOP_PW, "Beta Owner", **SHOP_B)
        create_or_update_user(conn, "rider", RIDER_PW, "rider", "Test Rider")
        conn.close()
        self.customer, self.alpha = self.app.test_client(), self.app.test_client()
        self.beta, self.rider = self.app.test_client(), self.app.test_client()
        self.assertEqual(signup_customer(self.customer).status_code, 201)
        self.products = {p["sku"]: p for p in self.customer.get(
            "/api/products?limit=500").get_json()["products"]}
        for client, name, pw, role in ((self.alpha, "alpha", SHOP_PW, "pharmacy"),
                                       (self.beta, "beta", SHOP_PW, "pharmacy"),
                                       (self.rider, "rider", RIDER_PW, "rider")):
            self.assertEqual(client.post("/api/auth/login", headers=HEADERS, json={
                "username": name, "password": pw, "role": role}).status_code, 200)

    def tearDown(self):
        self.tmp.cleanup()

    def payload(self, sku="MED-024", phone="9876543210", **extra):
        data = {"customer": {"name": "Test Customer", "phone": phone,
                             "address": "House 1, Model Town, Rohtak", "notes": "",
                             "lat": 28.90, "lng": 76.61},
                "items": [{"product_id": self.products[sku]["id"], "quantity": 1}],
                "patient_name": "Test Customer", "prescription_consent": True}
        data.update(extra)
        return data

    def place_rx(self, seed=1, image=None, **kwargs):
        return self.customer.post("/api/orders", headers=HEADERS, data={
            "order": json.dumps(self.payload(**kwargs)),
            "prescription": (io.BytesIO(image or prescription_image(seed)), "rx.jpg")},
            content_type="multipart/form-data")

    # -- library -------------------------------------------------------
    def test_catalog_counts_badges_search_and_blocked(self):
        self.assertEqual(len(self.products), 196)
        self.assertEqual(sum(not p["prescription_required"]
                             for p in self.products.values()), 108)
        self.assertEqual(sum(p["prescription_required"] and not p["blocked"]
                             for p in self.products.values()), 85)
        self.assertEqual(sum(p["blocked"] for p in self.products.values()), 3)
        self.assertTrue(all(p["price_type"] == "test" for p in self.products.values()))
        self.assertEqual(self.products["MED-001"]["prescription_label"],
                         "No prescription needed")
        self.assertEqual(self.products["MED-024"]["prescription_label"],
                         "Prescription required")
        found = self.customer.get("/api/products?q=cetirizine").get_json()
        self.assertGreaterEqual(found["total"], 3)  # salt search
        self.assertTrue(self.customer.get(
            "/api/products?category=Allergy").get_json()["products"])
        blocked = next(p for p in self.products.values() if p["blocked"])
        response = self.customer.post("/api/orders", headers=HEADERS,
                                      json=self.payload(sku=blocked["sku"]))
        self.assertEqual(response.status_code, 400)
        self.assertIn("not available for delivery", response.get_json()["error"])

    def test_salt_matching_is_exact_and_per_unit_aware(self):
        def alts(sku):
            return self.customer.get(
                f"/api/products/{self.products[sku]['id']}/alternatives").get_json()
        combiflam = alts("MED-020")["alternatives"]
        self.assertEqual([a["sku"] for a in combiflam], ["MED-021"])  # not ibuprofen alone
        self.assertTrue(all(a["prescription_required"] for a in combiflam))
        telma = alts("MED-069")["alternatives"]  # 15 tabs vs 10 tabs
        self.assertEqual([a["sku"] for a in telma], ["MED-070"])
        self.assertEqual(telma[0]["savings_basis"], "per_unit")
        self.assertAlmostEqual(telma[0]["per_unit_paise"], 1450)
        self.assertGreater(telma[0]["savings_percent"], 20)
        # Different strength never matches.
        self.assertNotIn("MED-004", [a["sku"] for a in alts("MED-001")["alternatives"]])

    # -- scanner, local -------------------------------------------------
    def test_scanner_local_synthetic_images(self):
        conn = connect(self.db_path)
        try:
            ok = scanner.local_checks(conn, prescription_image(7))
            self.assertIn("camera_metadata", [s["code"] for s in ok["signals"]])
            with self.assertRaises(scanner.ScannerRejected):  # corrupt
                scanner.local_checks(conn, b"not an image at all")
            with self.assertRaises(scanner.ScannerRejected):  # SD PNG parameters
                scanner.local_checks(conn, prescription_image(
                    8, fmt="PNG", png_text={"parameters": "a prescription, Steps: 30"}))
            # C2PA APP11 with trainedAlgorithmicMedia
            jpeg = prescription_image(9)
            payload = b"jumb c2pa trainedAlgorithmicMedia test"
            segment = b"\xff\xeb" + struct.pack(">H", len(payload) + 2) + payload
            with self.assertRaises(scanner.ScannerRejected):
                scanner.local_checks(conn, jpeg[:2] + segment + jpeg[2:])
            shot = scanner.local_checks(conn, prescription_image(
                10, size=(1080, 2400), fmt="PNG", camera=False))
            codes = [s["code"] for s in shot["signals"]]
            self.assertIn("screenshot_size", codes)
            self.assertIn("no_camera_metadata", codes)
            blank = io.BytesIO(); Image.new("RGB", (1000, 800), "white").save(blank, "JPEG")
            with self.assertRaises(scanner.ScannerRejected):  # blurred/blank
                scanner.local_checks(conn, blank.getvalue())
        finally:
            conn.close()

    def test_scanner_ai_rules_mocked(self):
        conn = connect(self.db_path)
        config = self.app.config["MEDINEARBY"]
        product = conn.execute("SELECT * FROM products WHERE sku='MED-024'").fetchone()
        try:
            scanner.check_extraction(conn, config, extraction(), "Test Customer", [product])
            bad = [
                extraction(patient_name="Someone Else"),
                extraction(registration_number=None),
                extraction(patient_name=None), extraction(date=None),
                extraction(signature_or_stamp=False), extraction(doctor_name=None),
                extraction(medicines=[{"name": "Paracetamol 500"}]),
                extraction(date=(date.today() - timedelta(days=400)).isoformat()),
                extraction(date=(date.today() + timedelta(days=5)).isoformat()),
                extraction(serious_inconsistencies=["gibberish AI text"]),
            ]
            for data in bad:
                with self.assertRaises(scanner.ScannerRejected, msg=str(data)):
                    scanner.check_extraction(conn, config, data, "Test Customer", [product])
        finally:
            conn.close()

    # -- prescription flow ----------------------------------------------
    def test_rx_blocked_without_prescription_and_consent(self):
        response = self.customer.post("/api/orders", headers=HEADERS, json=self.payload())
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["code"], "prescription_required")
        response = self.place_rx(prescription_consent=False)
        self.assertEqual(response.get_json()["code"], "consent_required")

    def test_rx_manual_flow_pharmacist_only_verify_before_rider(self):
        next_date = (date.today() + timedelta(days=30)).isoformat()
        response = self.place_rx(3, scheduled={"repeat_every_days": 30,
                                               "next_date": next_date})
        self.assertEqual(response.status_code, 201, response.get_json())
        order = response.get_json()["order"]
        self.assertEqual(order["prescription"]["verdict"], "MANUAL_VERIFICATION_REQUIRED")
        self.assertFalse(order["prescription"]["ai_enabled"])  # no fake AI
        self.assertEqual(order["scheduled"]["repeat_every_days"], 30)
        self.assertEqual(order["scheduled"]["next_date"], next_date)
        self.assertNotIn("image_url", json.dumps(order))
        oid = order["id"]

        # Proposals: verdict only, no image for either shop; rider sees nothing.
        for shop in (self.alpha, self.beta):
            seen = shop.get("/api/pharmacy/orders").get_json()["orders"][0]
            self.assertNotIn("image_url", json.dumps(seen))
            self.assertEqual(seen["scheduled"]["repeat_every_days"], 30)
        self.assertEqual(self.rider.get("/api/rider/orders").get_json()["orders"], [])
        image = f"/api/pharmacy/orders/{oid}/prescription-image"
        self.assertEqual(self.app.test_client().get(image).status_code, 401)
        self.assertEqual(self.rider.get(image).status_code, 403)
        self.assertEqual(self.alpha.get(image).status_code, 404)  # not accepted yet

        accepted = self.alpha.post(f"/api/pharmacy/orders/{oid}/accept", headers=HEADERS)
        self.assertEqual(accepted.get_json()["order"]["status"], "VERIFYING_PRESCRIPTION")
        self.assertEqual(self.rider.get("/api/rider/orders").get_json()["orders"], [])
        self.assertEqual(self.alpha.get(image).status_code, 200)   # accepting shop
        self.assertEqual(self.beta.get(image).status_code, 404)    # other shop
        self.assertEqual(self.beta.post(
            f"/api/pharmacy/orders/{oid}/verify-prescription",
            headers=HEADERS).status_code, 409)

        verified = self.alpha.post(f"/api/pharmacy/orders/{oid}/verify-prescription",
                                   headers=HEADERS)
        self.assertEqual(verified.get_json()["order"]["status"], "ACCEPTED")
        rider_orders = self.rider.get("/api/rider/orders").get_json()["orders"]
        self.assertEqual([o["id"] for o in rider_orders], [oid])
        self.assertNotIn("prescription", rider_orders[0])  # never image/URL/verdict
        self.assertNotIn("image_url", json.dumps(rider_orders))
        conn = connect(self.db_path)
        actions = [r["action"] for r in conn.execute(
            "SELECT action FROM prescription_audit WHERE order_id=?", (oid,))]
        conn.close()
        self.assertEqual(actions, ["viewed", "verified"])  # audit-logged

        # Same image again = duplicate reuse, rejected by the gate.
        again = self.place_rx(3, phone="9876543211")
        self.assertEqual(again.status_code, 422)
        self.assertIn("already used", again.get_json()["error"])

    def test_rx_rejected_by_pharmacist_is_not_rebroadcast(self):
        oid = self.place_rx(4).get_json()["order"]["id"]
        self.alpha.post(f"/api/pharmacy/orders/{oid}/accept", headers=HEADERS)
        rejected = self.alpha.post(f"/api/pharmacy/orders/{oid}/reject-prescription",
                                   headers=HEADERS, json={"reason": "Illegible test"})
        self.assertEqual(rejected.get_json()["order"]["status"], "PRESCRIPTION_REJECTED")
        self.assertEqual(self.beta.get("/api/pharmacy/orders").get_json()["orders"], [])
        self.assertEqual(self.rider.get("/api/rider/orders").get_json()["orders"], [])
        self.assertEqual(self.beta.post(f"/api/pharmacy/orders/{oid}/accept",
                                        headers=HEADERS).status_code, 409)

    def test_rx_ai_mocked_full_gate(self):
        app = create_app({"database_path": self.db_path,
                          "gemini_api_key": "test-key-not-real"})
        client = app.test_client()
        self.assertEqual(client.post("/api/auth/customer/login", headers=HEADERS,
                                     json={"mobile": "9876543210",
                                           "password": CUSTOMER_PW}).status_code, 200)
        with patch("app.scanner.gemini_extract", return_value=extraction()) as mocked:
            response = client.post("/api/orders", headers=HEADERS, data={
                "order": json.dumps(self.payload()),
                "prescription": (io.BytesIO(prescription_image(5)), "rx.jpg")},
                content_type="multipart/form-data")
        self.assertTrue(mocked.called)
        self.assertEqual(response.status_code, 201, response.get_json())
        self.assertEqual(response.get_json()["order"]["prescription"]["verdict"],
                         "AI_CHECKS_PASSED_PHARMACIST_MUST_VERIFY")

    # -- app API / CSV / PWA ---------------------------------------------
    def test_bearer_auth_and_revoke(self):
        client = self.app.test_client()
        login = client.post("/api/auth/token", json={
            "username": "alpha", "password": SHOP_PW, "role": "pharmacy"})
        self.assertEqual(login.status_code, 200)
        headers = {"Authorization": f"Bearer {login.get_json()['access_token']}"}
        self.assertEqual(client.get("/api/pharmacy/orders", headers=headers).status_code, 200)
        self.assertEqual(client.post("/api/auth/logout", headers=headers).status_code, 200)
        self.assertEqual(client.get("/api/pharmacy/orders", headers=headers).status_code, 401)
        error = client.get("/api/pharmacy/orders").get_json()
        self.assertEqual(set(error), {"error", "code"})

    def test_csv_import_validation_and_duplicates(self):
        header = ("sku,name,brand,manufacturer,composition,dosage_form,pack_size,"
                  "price_paise,price_type,category,schedule,prescription_required,"
                  "blocked,blocked_reason,source_note\n")
        good = header + ("NEW-1,New Med,New,,Paracetamol:500 mg,tablet,10 tablets,"
                         "1500,verified,Pain & fever,none/OTC,false,false,,checked\n")
        items, errors = parse_catalog_csv(good)
        self.assertEqual(errors, [])
        conn = connect(self.db_path)
        try:
            self.assertEqual(import_items(conn, items)["inserted"], 1)
            with self.assertRaises(ValueError):
                import_items(conn, items)  # duplicate, default error
            self.assertEqual(import_items(conn, items, "skip")["skipped"], 1)
            self.assertEqual(import_items(conn, items, "update")["updated"], 1)
        finally:
            conn.close()
        bad = header + ("NEW-2,Bad,Bad,,Cetirizine:10 mg,tablet,10 tablets,1500,"
                        "verified,Allergy,H,,false,,missing classification\n"
                        "NEW-3,Bad2,Bad,,X:1 mg,tablet,10 tablets,1500,verified,"
                        "Allergy,H1,false,false,,H1 not Rx\n")
        _, errors = parse_catalog_csv(bad)
        self.assertGreaterEqual(len(errors), 2)

    def test_pwa_exact_title_and_no_rider_prescription_text(self):
        html = self.customer.get("/").get_data(as_text=True)
        self.assertIn("📋 Prescription Option ( Scheduled Meds)", html)
        self.assertEqual(self.customer.get("/service-worker.js").status_code, 200)
        manifest = self.customer.get("/static/manifest.webmanifest").get_json()
        self.assertEqual(manifest["display"], "standalone")
        for icon in manifest["icons"]:
            self.assertEqual(self.customer.get(icon["src"]).status_code, 200)
        worker = (ROOT / "app/static/service-worker.js").read_text()
        self.assertIn("network-only", worker)
        self.assertNotIn("/api/products", worker)
        app_text = "\n".join(p.read_text(errors="ignore") for p in (ROOT / "app").rglob("*")
                             if p.suffix in (".py", ".js", ".html", ".css")).lower()
        self.assertNotIn("show prescription to " + "delivery partner", app_text)
        self.assertNotIn("whatsapp ordering", app_text.replace("no whatsapp ordering", ""))


class DeliveryDatabaseMigrationTest(unittest.TestCase):
    def test_delivery_only_database_migrates(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "delivery.db"
            conn = sqlite3.connect(path)
            conn.executescript("""
            CREATE TABLE products (id INTEGER PRIMARY KEY, sku TEXT NOT NULL UNIQUE,
              name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
              price_paise INTEGER NOT NULL, active INTEGER NOT NULL DEFAULT 1);
            INSERT INTO products VALUES (1,'OTC-001','Old test','',3000,1);
            CREATE TABLE orders (id INTEGER PRIMARY KEY, public_code TEXT NOT NULL UNIQUE,
              tracking_token_hash TEXT NOT NULL UNIQUE, customer_name TEXT NOT NULL,
              customer_phone TEXT NOT NULL, customer_address TEXT NOT NULL,
              customer_notes TEXT NOT NULL DEFAULT '', customer_lat REAL NOT NULL,
              customer_lng REAL NOT NULL,
              status TEXT NOT NULL CHECK (status IN ('SEARCHING','ACCEPTED',
                'RIDER_ASSIGNED','PICKED_UP','DELIVERED','UNAVAILABLE')),
              subtotal_paise INTEGER NOT NULL, delivery_fee_paise INTEGER NOT NULL,
              delivery_free_reason TEXT, total_paise INTEGER NOT NULL,
              pharmacy_id INTEGER, rider_id INTEGER, rider_lat REAL, rider_lng REAL,
              rider_location_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
            INSERT INTO orders VALUES (1,'MN-OLD1','hash1','Old','+919876543210',
              'House 1, Rohtak','',28.9,76.61,'ACCEPTED',3000,0,'FIRST_ORDER',3000,
              NULL,NULL,NULL,NULL,NULL,'2026-12-11T06:00:00+00:00',
              '2026-12-11T06:00:00+00:00');
            """)
            conn.commit(); conn.close()
            app = create_app({"database_path": path})
            self.assertEqual(app.test_client().get("/api/health").status_code, 200)
            conn = connect(path)
            self.assertEqual(conn.execute(
                "SELECT status FROM orders").fetchone()["status"], "ACCEPTED")
            self.assertEqual(conn.execute(
                "SELECT active FROM products WHERE sku='OTC-001'").fetchone()["active"], 0)
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) n FROM products WHERE active=1").fetchone()["n"], 196)
            conn.close()
            create_app({"database_path": path})  # second open is a no-op


if __name__ == "__main__":
    unittest.main()
