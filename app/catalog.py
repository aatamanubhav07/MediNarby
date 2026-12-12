"""Medicine library: master names, classification and prices -- never stock.

The bundled seed (``app/data/medicine_catalog.json``) has 153 researched
items: 65 that need no prescription, 85 prescription-required and orderable,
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


def serialize_product(row) -> dict:
    composition = json.loads(row["composition_json"] or "[]")
    blocked = bool(row["blocked"])
    rx = bool(row["prescription_required"])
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
