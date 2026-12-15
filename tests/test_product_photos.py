"""Real shop photos: precedence, the caption, and the import tool.

A photo MediNearby took in its own shop, at
app/static/product-photos/<SKU>.jpg, wins over the pack illustration in
every view (they all read the same API fields); an item without one keeps
its illustration and its "Pack illustration" caption. Blocked controlled
items never get a real photo. add_product_photo.py validates the SKU
against the catalog, auto-orients, strips EXIF/location, pads (never
crops) to a 900x900 square and refuses anything unusable. No database
column is involved, so a live database is untouched.

Every test points the photo folder at a temp directory: no test photo is
ever written into the real static tree.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from PIL import Image

import add_product_photo as tool
from app import catalog as catalog_module
from app import create_app
from app.auth import create_or_update_pharmacy
from app.catalog import product_image_info
from app.db import connect
from tests.test_flow import SHOP_A, SHOP_PW, signup_customer

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "app" / "static" / "js"
CATALOG = {
    "MED-001": {"sku": "MED-001", "name": "Crocin Advance 500",
                "category": "Pain & fever", "dosage_form": "tablet",
                "pack_size": "15 tablets", "blocked": 0},
    "COM-001": {"sku": "COM-001", "name": "Adhesive Bandages (Plasters)",
                "category": "First Aid", "dosage_form": "bandage",
                "pack_size": "20 strips", "blocked": 0},
    "MED-100": {"sku": "MED-100", "name": "Blocked Item",
                "category": "Blocked - controlled", "dosage_form": "tablet",
                "pack_size": "10 tablets", "blocked": 1},
}


def _photo(path: Path, size=(1200, 800), colour=(180, 30, 30), **save):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, colour).save(path, **save)
    return path


class PhotoFolderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.photos = Path(self.tmp.name) / "product-photos"
        self.photos.mkdir()
        self.original = catalog_module.PRODUCT_PHOTO_DIR
        catalog_module.PRODUCT_PHOTO_DIR = self.photos

    def tearDown(self):
        catalog_module.PRODUCT_PHOTO_DIR = self.original
        self.tmp.cleanup()


class PrecedenceTest(PhotoFolderTest):
    def test_real_photo_wins_and_illustration_is_the_fallback(self):
        before = product_image_info("MED-001", "tablet", "Crocin Advance 500")
        self.assertEqual(before["image_kind"], "illustration")
        self.assertEqual(before["image_url"], "/static/products/MED-001.svg")
        self.assertIn("Pack illustration", before["image_alt"])

        _photo(self.photos / "MED-001.jpg")
        after = product_image_info("MED-001", "tablet", "Crocin Advance 500")
        self.assertEqual(after["image_kind"], "real_photo")
        self.assertTrue(after["image_url"].startswith(
            "/static/product-photos/MED-001.jpg?v="), after)
        self.assertEqual(after["image_alt"],
                         "Photo of the Crocin Advance 500 pack")
        # A neighbour without a photo is untouched, and so is a future SKU.
        self.assertEqual(product_image_info("MED-002", "tablet", "Calpol")
                         ["image_kind"], "illustration")
        self.assertEqual(product_image_info("FUT-001", "sunscreen lotion",
                                            "New Sun")["image_url"],
                         "/static/products/fallback-tube.svg")

    def test_webp_works_jpg_wins_and_replacing_busts_the_cache(self):
        _photo(self.photos / "MED-001.webp")
        self.assertIn("MED-001.webp?v=", product_image_info(
            "MED-001", "tablet", "Crocin")["image_url"])
        path = _photo(self.photos / "MED-001.jpg")
        first = product_image_info("MED-001", "tablet", "Crocin")["image_url"]
        self.assertIn("MED-001.jpg?v=", first)
        self.assertEqual(first, product_image_info(
            "MED-001", "tablet", "Crocin")["image_url"])   # stable unchanged
        _photo(path, colour=(20, 90, 160))
        stat = path.stat()
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))
        self.assertNotEqual(first, product_image_info(
            "MED-001", "tablet", "Crocin")["image_url"])

    def test_blocked_and_crafted_skus_never_get_a_photo(self):
        _photo(self.photos / "MED-100.jpg")     # dropped in by hand
        info = product_image_info("MED-100", "tablet", "Blocked Item",
                                  blocked=True)
        self.assertEqual(info["image_kind"], "illustration")
        self.assertNotIn("product-photos", info["image_url"])
        for sku in ("../MED-100", "MED-100/../MED-100", "", "MED 100"):
            self.assertIsNone(catalog_module.real_photo_path(sku), sku)


class EveryViewTest(PhotoFolderTest):
    def setUp(self):
        super().setUp()
        self.db_path = Path(self.tmp.name) / "test.db"
        self.app = create_app({"database_path": self.db_path})
        conn = connect(self.db_path)
        create_or_update_pharmacy(conn, "alpha", SHOP_PW, "Alpha Owner",
                                  **SHOP_A)
        conn.close()
        self.customer = self.app.test_client()
        self.assertEqual(signup_customer(self.customer).status_code, 201)

    def products(self):
        return {p["sku"]: p for p in self.customer.get(
            "/api/products?limit=500").get_json()["products"]}

    def test_list_detail_alternatives_and_cart_source_all_agree(self):
        _photo(self.photos / "MED-001.jpg")     # Crocin Advance 500
        _photo(self.photos / "MED-002.jpg")     # Calpol 500, a same-salt option
        _photo(self.photos / "MED-100.jpg")     # blocked: must be ignored
        listed = self.products()
        self.assertEqual(listed["MED-001"]["image_kind"], "real_photo")
        self.assertEqual(listed["MED-003"]["image_kind"], "illustration")
        self.assertEqual(listed["MED-100"]["image_kind"], "illustration")

        detail = self.customer.get(
            f"/api/products/{listed['MED-001']['id']}").get_json()
        self.assertEqual(detail["product"]["image_url"],
                         listed["MED-001"]["image_url"])
        alternatives = {a["sku"]: a for a in detail["alternatives"]}
        self.assertEqual(alternatives["MED-002"]["image_kind"], "real_photo")
        self.assertEqual(alternatives["MED-002"]["image_url"],
                         listed["MED-002"]["image_url"])
        # The cart/checkout renders the very products this list returned
        # (customer.js `known`), through the same helper as cards and detail.
        for script, marker in (("common.js", "productCard(p"),
                               ("product.js", "detail-media"),
                               ("customer.js", "cart-thumb")):
            text = (JS / script).read_text(encoding="utf-8")
            section = text[text.index(marker):]
            self.assertIn("MN.productImage(p)", section[:1200], script)

    def test_illustration_caption_only_for_illustrations(self):
        product_js = (JS / "product.js").read_text(encoding="utf-8")
        self.assertIn('p.image_kind === "real_photo" ? ""', product_js)
        self.assertEqual(product_js.count("Pack illustration - actual pack"),
                         1)
        # No other view labels a photo an illustration.
        for script in JS.glob("*.js"):
            if script.name != "product.js":
                self.assertNotIn("Pack illustration -",
                                 script.read_text(encoding="utf-8"), script.name)

    @unittest.skipUnless(shutil.which("node"),
                         "node not available to run the shared JS")
    def test_shared_js_accepts_versioned_photo_and_rejects_foreign_urls(self):
        harness = """
const fs = require("fs");
globalThis.localStorage = { getItem: () => null, setItem: () => {},
  removeItem: () => {} };
globalThis.document = { getElementById: () => null,
  querySelectorAll: () => [], addEventListener: () => {} };
globalThis.navigator = {};
globalThis.setInterval = () => 0;
eval(fs.readFileSync(COMMON_PATH, "utf8") + ";globalThis.MN = MN;");
const photo = { name: "Crocin", image_kind: "real_photo",
  image_url: "/static/product-photos/MED-001.jpg?v=123-456" };
console.log(JSON.stringify({
  photo: MN.productImage(photo), alt: MN.productAlt(photo),
  art: MN.productImage({ image_url: "/static/products/MED-003.svg" }),
  foreign: MN.productImage({ image_url: "https://shop.example/x.jpg" }),
  sneaky: MN.productImage({ image_url: "/static/x.jpg?next=https://e.example" }),
}));
""".replace("COMMON_PATH", json.dumps(str(JS / "common.js")))
        result = subprocess.run([shutil.which("node"), "-"], input=harness,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(out["photo"],
                         "/static/product-photos/MED-001.jpg?v=123-456")
        self.assertEqual(out["alt"], "Photo of the Crocin pack")
        self.assertEqual(out["art"], "/static/products/MED-003.svg")
        self.assertEqual(out["foreign"], "/static/icons/logo-mark.png")
        self.assertEqual(out["sneaky"], "/static/icons/logo-mark.png")


class ImportToolTest(PhotoFolderTest):
    def setUp(self):
        super().setUp()
        self.incoming = Path(self.tmp.name) / "incoming"
        self.incoming.mkdir()

    def test_import_pads_to_a_square_without_cropping_the_pack(self):
        source = self.incoming / "phone.jpg"
        image = Image.new("RGB", (1200, 600), (180, 30, 30))
        for x in range(40):                     # pack edges, both sides
            for y in range(600):
                image.putpixel((x, y), (20, 60, 200))
                image.putpixel((1199 - x, y), (20, 60, 200))
        image.save(source, quality=95)
        saved = tool.import_photo("med-001", source, CATALOG, self.photos)
        self.assertEqual(saved, self.photos / "MED-001.jpg")
        with Image.open(saved) as out:
            self.assertEqual(out.size, (900, 900))
            self.assertEqual(out.mode, "RGB")
            self.assertEqual(out.format, "JPEG")
            for point in ((8, 450), (891, 450)):        # edges survived
                red, _green, blue = out.getpixel(point)
                self.assertGreater(blue, red + 60, point)
            self.assertEqual(out.getpixel((450, 10)), (255, 255, 255))
            self.assertEqual(out.getpixel((450, 889)), (255, 255, 255))

    def test_exif_location_and_metadata_are_stripped_after_orienting(self):
        source = self.incoming / "sideways.jpg"
        exif = Image.Exif()
        exif[271] = "SecretPhoneMake"           # Make
        exif[272] = "SecretPhoneModel"          # Model
        exif[274] = 6                           # rotate 90 degrees CW
        exif[306] = "2026:12:12 19:00:00"       # DateTime
        exif[34853] = {1: "N", 2: (28.0, 53.0, 42.0),
                       3: "E", 4: (76.0, 36.0, 24.0)}   # GPS
        Image.new("RGB", (1000, 500), (180, 30, 30)).save(
            source, exif=exif, comment=b"taken at the shop")
        with Image.open(source) as check:       # the fixture really has it
            self.assertTrue(check.getexif())
        saved = tool.import_photo("MED-001", source, CATALOG, self.photos)
        with Image.open(saved) as out:
            self.assertEqual(dict(out.getexif()), {})
            self.assertNotIn("exif", out.info)
            self.assertNotIn("comment", out.info)
            self.assertNotIn("icc_profile", out.info)
            # Oriented upright: a tall pack now, white at the sides.
            red, _g, _b = out.getpixel((450, 12))
            self.assertGreater(red, 120)
            self.assertEqual(out.getpixel((10, 450)), (255, 255, 255))
        for leaked in (b"SecretPhoneMake", b"SecretPhoneModel",
                       b"taken at the shop", b"2026:12:12"):
            self.assertNotIn(leaked, saved.read_bytes())

    def test_unknown_blocked_tiny_corrupt_and_non_images_are_refused(self):
        good = _photo(self.incoming / "good.jpg")
        with self.assertRaisesRegex(tool.PhotoError, "unknown SKU"):
            tool.import_photo("MED-999", good, CATALOG, self.photos)
        with self.assertRaisesRegex(tool.PhotoError, "blocked"):
            tool.import_photo("MED-100", good, CATALOG, self.photos)
        tiny = _photo(self.incoming / "tiny.jpg", size=(300, 300))
        with self.assertRaisesRegex(tool.PhotoError, "too small"):
            tool.import_photo("MED-001", tiny, CATALOG, self.photos)
        corrupt = self.incoming / "corrupt.jpg"
        corrupt.write_bytes(b"\xff\xd8\xff" + b"not really a jpeg" * 40)
        with self.assertRaises(tool.PhotoError):
            tool.import_photo("MED-001", corrupt, CATALOG, self.photos)
        notes = self.incoming / "notes.txt"
        notes.write_text("Crocin, trust me")
        with self.assertRaisesRegex(tool.PhotoError, "not a photo"):
            tool.import_photo("MED-001", notes, CATALOG, self.photos)
        with self.assertRaises(tool.PhotoError):
            tool.import_photo("MED-001", self.incoming / "gone.jpg",
                              CATALOG, self.photos)
        self.assertEqual(list(self.photos.iterdir()), [])   # nothing landed

    def test_folder_import_reports_and_missing_excludes_blocked(self):
        _photo(self.incoming / "MED-001.jpg")
        _photo(self.incoming / "MED-999.jpg")            # unknown SKU
        _photo(self.incoming / "MED-100.jpg")            # blocked
        _photo(self.incoming / "COM-001.jpg")
        _photo(self.incoming / "COM-001.png")            # ambiguous pair
        (self.incoming / "readme.txt").write_text("hello")
        result = tool.import_folder(self.incoming, CATALOG, self.photos)
        self.assertEqual([sku for sku, _n, _p in result["imported"]],
                         ["MED-001"])
        skipped = dict(result["skipped"])
        self.assertIn("unknown SKU", skipped["MED-999.jpg"])
        self.assertIn("blocked", skipped["MED-100.jpg"])
        self.assertIn("more than one file", skipped["COM-001.jpg"])
        self.assertIn("more than one file", skipped["COM-001.png"])
        self.assertIn("readme.txt", skipped)
        self.assertEqual([p["sku"] for p in
                          tool.missing_photos(CATALOG, self.photos)],
                         ["COM-001"])       # blocked MED-100 never listed

    def test_reimport_replaces_and_removes_an_older_extension(self):
        _photo(self.photos / "MED-001.webp")
        tool.import_photo("MED-001", _photo(self.incoming / "new.png"),
                          CATALOG, self.photos)
        self.assertTrue((self.photos / "MED-001.jpg").is_file())
        self.assertFalse((self.photos / "MED-001.webp").exists())


if __name__ == "__main__":
    unittest.main()
