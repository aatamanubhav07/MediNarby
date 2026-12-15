"""Medicine library: master names, classification and prices -- never stock.

The bundled seed (``app/data/medicine_catalog.json``) has 196 items:
108 that need no prescription (including 43 generic neighbourhood-chemist
essentials added 2026-12-12), 85 prescription-required and orderable,
and 3 blocked controlled items that can never be ordered. It is NOT every
medicine in India, prices are TEST prices, and a registered pharmacist must
verify classification, packs and prices before launch (docs/MEDICINE_LIBRARY.md).
A full licensed library can be loaded later with ``import_catalog.py``.

There are no quantities or per-shop availability here, on purpose: pharmacy
owners answer availability when an order is proposed to them.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

SEED_PATH = Path(__file__).resolve().parent / "data" / "medicine_catalog.json"
# The 12 generic test items of the delivery-only version. On migration they
# are deactivated (old orders keep their snapshots), never left orderable
# alongside the real library.
LEGACY_TEST_SKUS = tuple(f"OTC-{n:03d}" for n in range(1, 13))

PRODUCT_COLUMNS = (
    "sku", "name", "description", "price_paise", "brand", "manufacturer",
    "composition_json", "dosage_form", "pack_size", "price_type", "category",
    "schedule", "prescription_required", "blocked", "blocked_reason",
    "source_note",
)


def composition_text(composition) -> str:
    return " + ".join(f"{c['salt']} {c['strength']}".strip() for c in composition)


def product_values(item: dict) -> tuple:
    """One catalog dict (seed JSON or validated CSV row) -> DB column values."""
    composition = item["composition"]
    description = item.get("description") or (
        f"{composition_text(composition)} - {item['dosage_form']}, {item['pack_size']}")
    values = {
        "sku": item["sku"], "name": item["name"], "description": description,
        "price_paise": int(item["price_paise"]), "brand": item.get("brand", ""),
        "manufacturer": item.get("manufacturer", ""),
        "composition_json": json.dumps(composition, ensure_ascii=False),
        "dosage_form": item["dosage_form"], "pack_size": item["pack_size"],
        "price_type": item.get("price_type", "test"), "category": item["category"],
        "schedule": item["schedule"],
        "prescription_required": 1 if item["prescription_required"] else 0,
        "blocked": 1 if item["blocked"] else 0,
        "blocked_reason": item.get("blocked_reason", ""),
        "source_note": item.get("source_note", ""),
    }
    return tuple(values[c] for c in PRODUCT_COLUMNS)


def seed_catalog(conn) -> None:
    """Insert seed items that are not present yet; deactivate legacy tests.

    INSERT OR IGNORE by SKU means a pharmacist-verified price/classification
    edited in the database (or loaded by CSV) is never overwritten by the
    seed on restart.
    """
    items = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    placeholders = ",".join("?" * len(PRODUCT_COLUMNS))
    conn.executemany(
        f"INSERT OR IGNORE INTO products ({','.join(PRODUCT_COLUMNS)})"
        f" VALUES ({placeholders})",
        [product_values(i) for i in items],
    )
    conn.execute(
        f"UPDATE products SET active = 0 WHERE sku IN ({','.join('?' * len(LEGACY_TEST_SKUS))})",
        LEGACY_TEST_SKUS,
    )


# Product images, in precedence order (docs/PRODUCT_PHOTOS.md):
#   1. a REAL photo of the pack, taken in MediNearby's own shop, at
#      app/static/product-photos/<SKU>.jpg (or .webp / .jpeg), imported
#      with add_product_photo.py -- never a retailer/manufacturer photo;
#   2. the original local pack illustration (tools/make_pack_images.py),
#      one per seeded SKU;
#   3. a fallback illustration per shape kind for items added later.
# No database column is involved: the stable SKU is the filename, so an
# existing live database keeps working untouched and dropping a photo in
# (then reloading the web app) is the whole update.
PRODUCT_IMAGE_DIR = Path(__file__).resolve().parent / "static" / "products"
PRODUCT_PHOTO_DIR = (Path(__file__).resolve().parent / "static"
                     / "product-photos")
# Deterministic order if more than one extension is ever present; the
# import tool writes .jpg and removes the others for that SKU.
PHOTO_EXTENSIONS = (".jpg", ".webp", ".jpeg")
_SKU_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*\Z")
_image_cache: tuple[int | None, frozenset] = (None, frozenset())

# First match wins, so the specific forms come before the general ones
# (lip balm before balm, talcum powder before powder, gel pack before gel).
_IMAGE_KIND_RULES = (
    (("nasal",), "nasal-spray"),
    (("lip balm",), "lip-balm"),
    (("gel pack", "hot water"), "first-aid"),
    (("talcum", "talc"), "bottle"),
    (("sunscreen",), "tube"),
    (("inhaler",), "inhaler"),
    (("injection", "vial", "ampoule"), "vial"),
    (("capsule",), "capsule"),
    (("tablet", "lozenge", "caplet"), "tablet"),
    (("spray", "aerosol"), "spray"),
    (("tube", "cream", "ointment", "gel", "toothpaste", "face wash"), "tube"),
    (("balm", "jar", "petroleum jelly"), "jar"),
    (("powder", "sachet", "granule"), "sachet"),
    (("device", "test", "thermometer", "monitor", "oximeter", "meter",
      "lancet", "strip"), "device"),
    (("soap",), "soap"),
    (("toothbrush", "razor", "nail", "comb", "tongue", "floss",
      "menstrual cup"), "card"),
    (("pad", "napkin", "liner", "diaper", "wipe", "tissue", "underpad",
      "period", "tampon"), "soft-pack"),
    (("bandage", "gauze", "cotton", "tape", "swab", "glove", "mask",
      "support"), "first-aid"),
    (("lotion", "shampoo", "conditioner", "body wash", "hand wash"),
     "pump-bottle"),
    (("bottle", "syrup", "suspension", "solution", "liquid", "drops",
      "oil", "mouthwash", "wash", "water", "glycerin"), "bottle"),
)


def product_image_kind(dosage_form: str) -> str:
    """Pack-illustration shape kind for a dosage form (fallback routing)."""
    form = str(dosage_form or "").lower()
    for words, kind in _IMAGE_KIND_RULES:
        if any(w in form for w in words):
            return kind
    return "pack"


def _product_image_files() -> frozenset:
    """Directory listing, cached until the directory itself changes."""
    global _image_cache
    try:
        mtime = PRODUCT_IMAGE_DIR.stat().st_mtime_ns
    except OSError:
        return frozenset()
    if _image_cache[0] != mtime:
        _image_cache = (mtime, frozenset(
            p.name for p in PRODUCT_IMAGE_DIR.iterdir() if p.is_file()))
    return _image_cache[1]


def real_photo_path(sku: str) -> Path | None:
    """The SKU's real shop photo on disk, or None.

    The specific files are stat'ed per lookup rather than served from a
    directory listing cached on the directory's mtime: replacing a photo
    in place does not change its directory's mtime, and a few stats per
    product is nothing at this catalog's size, PythonAnywhere included.
    The SKU pattern also keeps a crafted SKU from escaping the folder.
    """
    if not _SKU_RE.match(str(sku or "")):
        return None
    for extension in PHOTO_EXTENSIONS:
        path = PRODUCT_PHOTO_DIR / f"{sku}{extension}"
        try:
            if path.is_file() and path.stat().st_size:
                return path
        except OSError:
            continue
    return None


def product_image_info(sku: str, dosage_form: str, name: str,
                       blocked: bool = False) -> dict:
    """{image_url, image_alt, image_kind} for one product.

    A real shop photo wins over the illustration everywhere this is
    serialised (home cards, the dedicated page, cart/checkout and
    same-salt alternatives all read the same fields). Blocked controlled
    items never get a real pack photo, even if a file is dropped in by
    hand -- they stay an illustration of an item that cannot be ordered.

    The photo URL carries ?v=<mtime>-<size>, so replacing a photo busts
    browser and phone caches without any manual version bump, while an
    unchanged photo keeps a stable, cacheable URL.
    """
    photo = None if blocked else real_photo_path(sku)
    if photo is not None:
        try:
            stat = photo.stat()
        except OSError:
            photo = None
        else:
            return {
                "image_url": (f"/static/product-photos/{photo.name}"
                              f"?v={stat.st_mtime_ns}-{stat.st_size}"),
                "image_alt": f"Photo of the {name} pack",
                "image_kind": "real_photo",
            }
    files = _product_image_files()
    if _SKU_RE.match(str(sku or "")) and f"{sku}.svg" in files:
        filename = f"{sku}.svg"
    else:
        filename = f"fallback-{product_image_kind(dosage_form)}.svg"
        if filename not in files:
            filename = "fallback-pack.svg"
    return {"image_url": f"/static/products/{filename}",
            "image_alt": f"Pack illustration of {name}",
            "image_kind": "illustration"}


def product_image(sku: str, dosage_form: str, name: str) -> tuple[str, str]:
    """(image_url, image_alt) -- see product_image_info for the kind."""
    info = product_image_info(sku, dosage_form, name)
    return info["image_url"], info["image_alt"]


def serialize_product(row) -> dict:
    composition = json.loads(row["composition_json"] or "[]")
    blocked = bool(row["blocked"])
    rx = bool(row["prescription_required"])
    image = product_image_info(row["sku"], row["dosage_form"], row["name"],
                               blocked=blocked)
    return {
        "id": row["id"], "sku": row["sku"], "name": row["name"],
        "description": row["description"], "brand": row["brand"],
        "manufacturer": row["manufacturer"], "composition": composition,
        "composition_text": composition_text(composition),
        "dosage_form": row["dosage_form"], "pack_size": row["pack_size"],
        "price_paise": row["price_paise"], "price_type": row["price_type"],
        "category": row["category"], "schedule": row["schedule"],
        "prescription_required": rx, "blocked": blocked,
        "blocked_reason": row["blocked_reason"], "source_note": row["source_note"],
        "orderable": not blocked,
        "prescription_label": "Prescription required" if rx else "No prescription needed",
        # image_kind: "real_photo" (our own shop photo) or "illustration";
        # the UI shows the "Pack illustration" caption only for the latter.
        **image,
    }


def _norm(value: str) -> str:
    return re.sub(r"[^a-z0-9%./]+", " ", str(value).lower()).strip()


def composition_key(row_or_composition, dosage_form: str | None = None) -> tuple:
    """Exact salt-match key: every salt + strength, plus dosage form.

    Combinations must match in full -- ibuprofen+paracetamol never matches
    ibuprofen alone, and a different strength or form never matches.
    """
    if dosage_form is None:  # a products row
        composition = json.loads(row_or_composition["composition_json"] or "[]")
        dosage_form = row_or_composition["dosage_form"]
    else:
        composition = row_or_composition
    salts = tuple(sorted((_norm(c["salt"]), _norm(c["strength"])) for c in composition))
    return salts, _norm(dosage_form)


_UNIT_RE = re.compile(r"^(\d+)\s+(tablets?|capsules?|metered doses?)$", re.I)


def pack_units(pack_size: str):
    """(count, unit) for countable packs, else None (bottles, grams, ml...)."""
    match = _UNIT_RE.match(str(pack_size).strip())
    if not match:
        return None
    unit = match.group(2).lower().rstrip("s")
    return int(match.group(1)), unit


def alternatives(conn, product) -> list[dict]:
    """Same composition + strengths + form, cheapest per unit first.

    Display aid only: the customer chooses explicitly, nothing is ever
    auto-substituted, the prescription requirement carries over (same
    composition is classified the same), and a pharmacist confirms before
    dispensing. Blocked items are never offered.
    """
    # Non-drug essentials (bandages, thermometers...) and Ayurvedic
    # products have no salt/strength to match on -- never invent a
    # "same salt" alternative for them.
    if product["schedule"] in ("non-drug", "ayurvedic"):
        return []
    key = composition_key(product)
    if not key[0]:
        return []
    rows = conn.execute(
        "SELECT * FROM products WHERE active = 1 AND blocked = 0 AND id != ?"
        " AND lower(dosage_form) = ?",
        (product["id"], product["dosage_form"].lower()),
    ).fetchall()
    base_units = pack_units(product["pack_size"])
    results = []
    for row in rows:
        if row["schedule"] in ("non-drug", "ayurvedic") or composition_key(row) != key:
            continue
        item = serialize_product(row)
        units = pack_units(row["pack_size"])
        item["per_unit_paise"] = None
        item["unit_label"] = None
        item["savings_percent"] = None
        item["savings_basis"] = "pack"
        if units and base_units and units[1] == base_units[1]:
            mine = row["price_paise"] / units[0]
            base = product["price_paise"] / base_units[0]
            item["per_unit_paise"] = round(mine, 2)
            item["unit_label"] = units[1]
            item["savings_basis"] = "per_unit"
            if base:
                item["savings_percent"] = round((base - mine) / base * 100, 1)
        elif product["price_paise"]:
            # Different pack kinds: compare pack price only, sizes are shown.
            item["savings_percent"] = round(
                (product["price_paise"] - row["price_paise"])
                / product["price_paise"] * 100, 1)
        item["pack_savings_paise"] = product["price_paise"] - row["price_paise"]
        results.append(item)
    results.sort(key=lambda i: (i["per_unit_paise"] is None,
                                i["per_unit_paise"] or i["price_paise"]))
    return results
