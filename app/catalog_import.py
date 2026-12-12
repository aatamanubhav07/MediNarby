"""Load a full licensed medicine library from CSV (see import_catalog.py).

Every row is validated before anything is written: classification is
required (never guessed), Schedule H/H1/X must be prescription-required,
blocked items need a reason, compositions must parse, and duplicates are
handled explicitly. One bad row rejects the whole file with line numbers,
so a half-imported library can never go live.
"""

from __future__ import annotations

import csv
import io

from .catalog import PRODUCT_COLUMNS, product_values
from .verification import VerificationError, map_barcode, normalize_barcode

FIELDS = ["sku", "name", "brand", "manufacturer", "composition", "dosage_form",
          "pack_size", "price_paise", "price_type", "category", "schedule",
          "prescription_required", "blocked", "blocked_reason", "source_note"]
SCHEDULES = {"none/OTC", "G", "H", "H1", "X", "K", "C", "other",
             "non-drug", "ayurvedic"}
_TRUE = {"true", "yes", "1"}
_FALSE = {"false", "no", "0"}


def _bool(value, field, line, errors):
    text = str(value or "").strip().lower()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    errors.append(f"line {line}: {field} must be true or false (required, never guessed)")
    return False


def parse_catalog_csv(text: str):
    """Returns (items, errors). Composition: ``Salt:Strength; Salt:Strength``."""
    reader = csv.DictReader(io.StringIO(text))
    missing = [f for f in FIELDS if f not in (reader.fieldnames or [])]
    if missing:
        return [], [f"missing columns: {', '.join(missing)}"]
    items, errors, seen, seen_barcodes = [], [], {}, {}
    for line, row in enumerate(reader, start=2):
        if not any(str(v or "").strip() for v in row.values()):
            continue
        row = {k: str(v or "").strip() for k, v in row.items() if k}
        before = len(errors)
        for field in ("sku", "name", "composition", "dosage_form", "pack_size",
                      "category", "schedule"):
            if not row[field]:
                errors.append(f"line {line}: {field} is required")
        if row["sku"] in seen:
            errors.append(f"line {line}: duplicate sku {row['sku']!r} "
                          f"(also line {seen[row['sku']]})")
        seen[row["sku"]] = line
        composition = []
        for part in row["composition"].split(";"):
            salt, sep, strength = part.partition(":")
            if not sep or not salt.strip() or not strength.strip():
                errors.append(f"line {line}: composition must be 'Salt:Strength; ...'")
                break
            composition.append({"salt": salt.strip(), "strength": strength.strip()})
        rx = _bool(row["prescription_required"], "prescription_required", line, errors)
        blocked = _bool(row["blocked"], "blocked", line, errors)
        if row["schedule"] not in SCHEDULES:
            errors.append(f"line {line}: schedule must be one of {sorted(SCHEDULES)}")
        if row["schedule"] in ("H", "H1", "X") and not rx:
            errors.append(f"line {line}: Schedule {row['schedule']} must be "
                          "prescription_required=true")
        if blocked and not row["blocked_reason"]:
            errors.append(f"line {line}: blocked items need blocked_reason")
        try:
            price = int(row["price_paise"])
            if price < 0 or (price == 0 and not blocked):
                errors.append(f"line {line}: price_paise must be positive "
                              "(0 only for blocked items)")
        except ValueError:
            price = 0
            errors.append(f"line {line}: price_paise must be a whole number of paise")
        # Optional: real pack barcodes from the licensed file, separated
        # by semicolons. Catalog data only, never stock, and never a code
        # anyone invented to fill the column.
        barcodes = []
        for code in (row.get("barcodes") or "").split(";"):
            if not code.strip():
                continue
            try:
                code = normalize_barcode(code)
            except VerificationError:
                errors.append(f"line {line}: invalid barcode in barcodes")
                continue
            if code in seen_barcodes and seen_barcodes[code] != row["sku"]:
                errors.append(f"line {line}: barcode {code} is also given "
                              f"for {seen_barcodes[code]}")
            seen_barcodes[code] = row["sku"]
            if code not in barcodes:
                barcodes.append(code)
        if len(errors) == before:
            items.append({**row, "composition": composition, "price_paise": price,
                          "prescription_required": rx, "blocked": blocked,
                          "barcodes": barcodes,
                          "price_type": row["price_type"] or "verified"})
    return items, errors


def import_items(conn, items, on_duplicate: str = "error") -> dict:
    """Insert validated items. on_duplicate: error | skip | update."""
    if on_duplicate not in ("error", "skip", "update"):
        raise ValueError("on_duplicate must be error, skip or update")
    existing = {r["sku"] for r in conn.execute("SELECT sku FROM products")}
    duplicates = [i["sku"] for i in items if i["sku"] in existing]
    if duplicates and on_duplicate == "error":
        raise ValueError(f"SKUs already in the library: {', '.join(duplicates[:10])}"
                         " (use --on-duplicate skip or update)")
    # A barcode that already belongs to another medicine rejects the
    # whole file before anything is written, like every other bad row.
    owners = {r["barcode"]: r["sku"] for r in conn.execute(
        "SELECT b.barcode, p.sku FROM product_barcodes b"
        " JOIN products p ON p.id = b.product_id")}
    clashes = [f"{code} (file: {i['sku']}, already: {owners[code]})"
               for i in items for code in i.get("barcodes", [])
               if code in owners and owners[code] != i["sku"]]
    if clashes:
        raise ValueError("Barcodes already mapped to a different medicine: "
                         + ", ".join(clashes[:10]))
    counts = {"inserted": 0, "updated": 0, "skipped": 0, "barcodes_mapped": 0}
    placeholders = ",".join("?" * len(PRODUCT_COLUMNS))
    for item in items:
        if item["sku"] in existing and on_duplicate == "skip":
            counts["skipped"] += 1
            continue
        if item["sku"] in existing:  # update, keeping the row id and old orders
            sets = ",".join(f"{c} = ?" for c in PRODUCT_COLUMNS if c != "sku")
            values = dict(zip(PRODUCT_COLUMNS, product_values(item)))
            conn.execute(f"UPDATE products SET {sets}, active = 1 WHERE sku = ?",
                         (*[values[c] for c in PRODUCT_COLUMNS if c != "sku"],
                          item["sku"]))
            counts["updated"] += 1
        else:
            conn.execute(f"INSERT INTO products ({','.join(PRODUCT_COLUMNS)})"
                         f" VALUES ({placeholders})", product_values(item))
            counts["inserted"] += 1
        product = conn.execute("SELECT id FROM products WHERE sku = ?",
                               (item["sku"],)).fetchone()
        for code in item.get("barcodes", []):
            if map_barcode(conn, code, product["id"], "catalog_csv") == "mapped":
                counts["barcodes_mapped"] += 1
    conn.commit()
    return counts
