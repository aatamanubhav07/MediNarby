"""Dedicated product pages, pack illustrations and the shared cart.

The shopping rule these tests pin down: a card in the grid is only a link
to the item's own page -- tapping it never puts anything in the cart, and
Add to Cart exists only on that dedicated page, after the customer has
seen the composition, pack, prescription rule and price. Blocked
controlled items stay described-but-never-orderable, non-drug essentials
get no invented "same salt" alternatives, every listed item has a local
pack illustration that really exists on disk, and the cart shared across
pages stores nothing but validated product ids and quantities.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from app import create_app
from app.auth import create_or_update_pharmacy
from app.catalog import product_image
from app.db import connect, init_db
from tests.test_flow import HEADERS, SHOP_A, SHOP_PW, signup_customer

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "app" / "static" / "js"
# The 43 generic neighbourhood-chemist essentials added 2026-12-12.
NEW_ESSENTIALS = tuple(f"COM-{n:03d}" for n in range(49, 92))


def _slice(text: str, start: str, end: str) -> str:
    """One function/section of a JS file, so assertions stay scoped to the
    rendering they mean (e.g. a quantity stepper in the checkout cart must
    not be mistaken for one on a shopping card)."""
    begin = text.index(start)
    return text[begin:text.index(end, begin)]


class ProductPagesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test.db"
        self.app = create_app({"database_path": self.db_path})
        conn = connect(self.db_path)
        create_or_update_pharmacy(conn, "alpha", SHOP_PW, "Alpha Owner", **SHOP_A)
        conn.close()
        self.guest = self.app.test_client()
        self.customer = self.app.test_client()
        self.assertEqual(signup_customer(self.customer).status_code, 201)
        self.products = {p["sku"]: p for p in self.customer.get(
            "/api/products?limit=500").get_json()["products"]}

    def tearDown(self):
        self.tmp.cleanup()

    def detail(self, sku):
        response = self.customer.get(f"/api/products/{self.products[sku]['id']}")
        self.assertEqual(response.status_code, 200, sku)
        return response.get_json()

    # -- the login wall covers product pages too -------------------------
    def test_guest_product_page_is_login_only_and_api_and_script_gated(self):
        html = self.guest.get("/product/1").get_data(as_text=True)
        self.assertIn("Log in", html)
        self.assertIn("Create account", html)
        for leaked in ("product-detail", "product.js", "Crocin",
                       "Scheduled Meds", "Medicine library", "Add to Cart"):
            self.assertNotIn(leaked, html)
        self.assertEqual(self.guest.get("/api/products/1").status_code, 401)
        self.assertEqual(
            self.guest.get("/static/js/product.js").status_code, 404)
        # The same page for a logged-in customer is the real detail page.
        product_id = self.products["MED-001"]["id"]
        page = self.customer.get(f"/product/{product_id}")
        self.assertEqual(page.status_code, 200)
        body = page.get_data(as_text=True)
        self.assertIn("product-detail", body)
        self.assertIn("product.js", body)
        self.assertIn(f'data-product-id="{product_id}"', body)
        script = self.customer.get("/static/js/product.js")
        self.assertEqual(script.status_code, 200)
        script.close()

    # -- detail API --------------------------------------------------------
    def test_detail_otc_rx_and_same_salt_rules(self):
        otc = self.detail("MED-001")  # Crocin Advance 500
        product = otc["product"]
        self.assertFalse(product["prescription_required"])
        self.assertTrue(product["orderable"])
        self.assertEqual(product["prescription_label"], "No prescription needed")
        self.assertTrue(otc["alternatives"])
        for alt in otc["alternatives"]:
            self.assertEqual(alt["composition_text"], product["composition_text"])
            self.assertEqual(alt["dosage_form"], product["dosage_form"])
            self.assertFalse(alt["prescription_required"])
            self.assertFalse(alt["blocked"])

        rx = self.detail("MED-024")  # Cetzine 10, Schedule H
        product = rx["product"]
        self.assertTrue(product["prescription_required"])
        self.assertTrue(product["orderable"])
        self.assertEqual(product["prescription_label"], "Prescription required")
        self.assertTrue(rx["alternatives"])
        for alt in rx["alternatives"]:  # the prescription rule carries over
            self.assertEqual(alt["composition_text"], product["composition_text"])
            self.assertEqual(alt["dosage_form"], product["dosage_form"])
            self.assertTrue(alt["prescription_required"])
            self.assertFalse(alt["blocked"])

    def test_detail_blocked_no_alternatives_and_never_orderable(self):
        blocked = [p for p in self.products.values() if p["blocked"]]
        self.assertEqual(len(blocked), 3)
        for item in blocked:
            data = self.detail(item["sku"])
            self.assertEqual(data["alternatives"], [], item["sku"])
            self.assertFalse(data["product"]["orderable"], item["sku"])
            self.assertTrue(data["product"]["blocked_reason"], item["sku"])
            response = self.customer.post("/api/orders", headers=HEADERS, json={
                "customer": {"name": "Test Customer", "phone": "9876543210",
                             "address": "House 1, Model Town, Rohtak", "notes": "",
                             "lat": 28.90, "lng": 76.61},
                "items": [{"product_id": item["id"], "quantity": 1}]})
            self.assertEqual(response.status_code, 400, item["sku"])
            self.assertIn("not available for delivery",
                          response.get_json()["error"])

    def test_detail_missing_or_inactive_is_404(self):
        self.assertEqual(self.customer.get("/api/products/999999").status_code, 404)
        conn = connect(self.db_path)
        conn.execute("UPDATE products SET active = 0 WHERE sku = 'MED-001'")
        conn.commit(); conn.close()
        self.assertEqual(self.customer.get(
            f"/api/products/{self.products['MED-001']['id']}").status_code, 404)

    def test_new_non_drug_essential_has_no_salt_alternatives(self):
        data = self.detail("COM-057")  # Sunscreen Lotion, a new essential
        self.assertEqual(data["product"]["schedule"], "non-drug")
        self.assertFalse(data["product"]["prescription_required"])
        self.assertTrue(data["product"]["orderable"])
        self.assertEqual(data["alternatives"], [])

    # -- images ------------------------------------------------------------
    def test_every_listed_product_image_exists_on_disk_with_alt(self):
        self.assertEqual(len(self.products), 196)
        for product in self.products.values():
            url = product["image_url"]
            # Our own shop photo when one exists, else the illustration
            # (tests/test_product_photos.py pins the precedence down).
            self.assertTrue(url.startswith(("/static/products/",
                                            "/static/product-photos/")),
                            product["sku"])
            self.assertIn(product["image_kind"],
                          ("real_photo", "illustration"), product["sku"])
            self.assertNotIn("://", url, product["sku"])  # local images only
            self.assertTrue((ROOT / "app" / url.split("?")[0].lstrip("/")).is_file(),
                            f"{product['sku']}: {url}")
            self.assertIn(product["name"], product["image_alt"], product["sku"])

    def test_future_sku_gets_a_form_fallback_image(self):
        # Direct routing: known form -> its shape, unknown form -> the pack.
        self.assertEqual(product_image("FUT-001", "sunscreen lotion", "New Sun")[0],
                         "/static/products/fallback-tube.svg")
        self.assertEqual(product_image("FUT-002", "mystery thing", "New Thing")[0],
                         "/static/products/fallback-pack.svg")
        # And through the real API, for a row added after the seed (no
        # illustration was ever drawn for its SKU).
        conn = connect(self.db_path)
        row = dict(conn.execute(
            "SELECT * FROM products WHERE sku = 'COM-057'").fetchone())
        row.pop("id")
        row.update(sku="FUT-001", name="Future Test Sunscreen")
        columns = ", ".join(row)
        conn.execute(
            f"INSERT INTO products ({columns})"
            f" VALUES ({','.join('?' * len(row))})", tuple(row.values()))
        conn.commit(); conn.close()
        found = self.customer.get(
            "/api/products?q=FUT-001").get_json()["products"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["image_url"],
                         "/static/products/fallback-tube.svg")
        self.assertTrue((ROOT / "app" / found[0]["image_url"].lstrip("/")).is_file())
        detail = self.customer.get(f"/api/products/{found[0]['id']}").get_json()
        self.assertEqual(detail["product"]["image_url"], found[0]["image_url"])
        self.assertIn("Future Test Sunscreen", detail["product"]["image_alt"])

    # -- cards navigate; Add to Cart is detail-only ------------------------
    def test_cards_are_links_with_image_first_and_no_cart_controls(self):
        common = (JS / "common.js").read_text(encoding="utf-8")
        customer = (JS / "customer.js").read_text(encoding="utf-8")
        # The grid renders the shared card; rendering a card never touches
        # the cart (the checkout cart's own stepper is a different section).
        grid = _slice(customer, "function renderProducts()",
                      "async function loadProducts()")
        self.assertIn("MN.productCard(", grid)
        for forbidden in ("cart.set(", "cart.delete(", "MN.cart.set",
                          "MN.cart.save", "data-step", "data-cart-step",
                          "add-cart"):
            self.assertNotIn(forbidden, grid)
        # The card itself: one anchor to the item's own page, image above
        # the name, and no button/stepper/ADD control of any kind inside it.
        card = _slice(common, "productCard(p", "\n};")
        self.assertRegex(card, re.compile(
            r'<a\b[^>]*href="/product/\$\{[^}]+\}"', re.S))
        self.assertLess(card.index("<img"), card.index("product-name"))
        self.assertIn("image", card.lower())
        for forbidden in ("<button", "data-step", "data-cart-step",
                          "add-cart", "Add to Cart", ">ADD<", "MN.cart"):
            self.assertNotIn(forbidden, card)

    def test_add_to_cart_exists_only_on_the_product_page(self):
        for script in sorted(JS.glob("*.js")):
            text = script.read_text(encoding="utf-8")
            if script.name == "product.js":
                self.assertIn('id="add-cart"', text)
                self.assertIn("Add to Cart", text)
                self.assertIn("MN.cart.set(p.id, quantity)", text)
                self.assertIn("if (p.blocked) return;", text)  # never wired up
            else:
                self.assertNotIn('id="add-cart"', text, script.name)
                self.assertNotIn("Add to Cart -", text, script.name)

    @unittest.skipUnless(shutil.which("node"),
                         "node not available to run the cart JS")
    def test_cart_localstorage_logic_in_node(self):
        """Run the real MN.cart from common.js: ids+quantities only,
        validated and clamped, tampered/corrupt storage smuggles nothing."""
        harness = """
const fs = require("fs");
const store = new Map();
globalThis.localStorage = {
  getItem: (k) => store.has(k) ? store.get(k) : null,
  setItem: (k, v) => store.set(k, String(v)),
  removeItem: (k) => store.delete(k),
};
globalThis.document = { getElementById: () => null,
  querySelectorAll: () => [], addEventListener: () => {} };
globalThis.navigator = {};
globalThis.setInterval = () => 0;
eval(fs.readFileSync(COMMON_PATH, "utf8") + ";globalThis.MN = MN;");
const out = {};
MN.cart.set(5, 2); MN.cart.set(7, 99);          // 99 clamps to 20
out.stored = JSON.parse(store.get(MN.cart.KEY));
out.count = MN.cart.count();
MN.cart.set(5, 0);                              // 0 removes
out.afterRemove = [...MN.cart.read()];
store.set(MN.cart.KEY, JSON.stringify([         // hand-edited storage
  {id: -1, qty: 1}, {id: 2, qty: 99}, {id: 3, qty: 2, price_paise: 1},
  {id: "x", qty: 1}, {id: 4.5, qty: 1}, {id: 6, qty: 0}, null, "junk"]));
out.tampered = [...MN.cart.read()];
MN.cart.save(MN.cart.read());                   // re-save strips extras
out.resaved = JSON.parse(store.get(MN.cart.KEY));
store.set(MN.cart.KEY, "{not json");
out.corrupt = [...MN.cart.read()];
MN.cart.set(9, 1); MN.cart.clear();
out.cleared = store.has(MN.cart.KEY);
console.log(JSON.stringify(out));
""".replace("COMMON_PATH", json.dumps(str(JS / "common.js")))
        result = subprocess.run([shutil.which("node"), "-"], input=harness,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(out["stored"], [{"id": 5, "qty": 2},
                                         {"id": 7, "qty": 20}])
        self.assertEqual(out["count"], 22)
        self.assertEqual(out["afterRemove"], [[7, 20]])
        self.assertEqual(out["tampered"], [[3, 2]])
        self.assertEqual(out["resaved"], [{"id": 3, "qty": 2}])  # no prices
        self.assertEqual(out["corrupt"], [])
        self.assertFalse(out["cleared"])

    # -- seeding a database that already exists ---------------------------
    def test_new_essentials_seed_into_old_db_without_overwriting_edits(self):
        conn = connect(self.db_path)
        conn.execute(
            f"DELETE FROM products WHERE sku IN ({','.join('?' * len(NEW_ESSENTIALS))})",
            NEW_ESSENTIALS)
        # A pharmacist-verified edit to a row that was already there.
        conn.execute("UPDATE products SET price_paise = 9999,"
                     " name = 'Verified Test Name' WHERE sku = 'MED-001'")
        conn.commit(); conn.close()
        init_db(self.db_path); init_db(self.db_path)  # twice: still once each
        conn = connect(self.db_path)
        self.assertEqual(conn.execute(
            "SELECT COUNT(*) n FROM products WHERE active = 1").fetchone()["n"], 196)
        self.assertEqual(conn.execute(
            f"SELECT COUNT(*) n FROM products WHERE active = 1"
            f" AND sku IN ({','.join('?' * len(NEW_ESSENTIALS))})",
            NEW_ESSENTIALS).fetchone()["n"], len(NEW_ESSENTIALS))
        self.assertEqual(conn.execute(
            "SELECT COUNT(*) n FROM (SELECT sku FROM products"
            " GROUP BY sku HAVING COUNT(*) > 1)").fetchone()["n"], 0)
        edited = conn.execute("SELECT price_paise, name FROM products"
                              " WHERE sku = 'MED-001'").fetchone()
        self.assertEqual((edited["price_paise"], edited["name"]),
                         (9999, "Verified Test Name"))
        # An edit to a newly seeded essential also survives the next start.
        conn.execute("UPDATE products SET price_paise = 12345 WHERE sku = 'COM-057'")
        conn.commit(); conn.close()
        init_db(self.db_path)
        conn = connect(self.db_path)
        self.assertEqual(conn.execute(
            "SELECT price_paise FROM products WHERE sku = 'COM-057'"
        ).fetchone()[0], 12345)
        conn.close()

    def test_exact_scheduled_meds_section_preserved(self):
        html = self.customer.get("/").get_data(as_text=True)
        self.assertIn("📋 Prescription Option ( Scheduled Meds)", html)


if __name__ == "__main__":
    unittest.main()
