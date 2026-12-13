"""Add ONE product to the MediNearby catalog - server shell only.

    python add_product.py

Made for adding things like an Ayurvedic juice later, one at a time,
without editing a CSV. It asks simple questions, validates everything
with the same rules as the CSV importer, and refuses a SKU that already
exists (nothing is ever overwritten).

Honest rules built in:
- This tool never guesses whether a prescription is needed. You must
  answer, from the physical pack label / pharmacist verification.
- Ayurvedic products: verify the AYUSH licence and label first, copy
  ingredients from the label, and never write disease-cure claims.
- Barcode is optional and must be read off the real pack, never invented.
- There is no stock quantity anywhere, by design.
"""
from __future__ import annotations

import csv
import io
import sys

from app.catalog_import import FIELDS, import_items, parse_catalog_csv
from app.config import Config
from app.db import connect, init_db

CATEGORIES = ("Ayurvedic", "Daily Essentials", "First Aid", "Cold & Cough",
              "Pain Relief", "Digestive & ORS", "Vitamins", "Personal Care",
              "Baby & Mother Care", "Health Devices", "Other")


def build_csv(answers: dict) -> str:
    """One answers dict -> a one-row catalog CSV (same validation path)."""
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=[*FIELDS, "barcodes"])
    writer.writeheader()
    writer.writerow({k: answers.get(k, "") for k in [*FIELDS, "barcodes"]})
    return out.getvalue()


def add_one(conn, answers: dict) -> dict:
    """Validate and insert one product. Raises ValueError with plain errors."""
    items, errors = parse_catalog_csv(build_csv(answers))
    if errors:
        raise ValueError("; ".join(errors))
    return import_items(conn, items, "error")  # duplicate SKU = refusal


def _ask(label, default=""):
    value = input(f"  {label}{f' [{default}]' if default else ''}: ").strip()
    return value or default


def _required(label, default=""):
    while True:
        value = _ask(label, default)
        if value:
            return value
        print("  This is required.")


def _yes_no(label):
    while True:
        value = input(f"  {label} (yes/no): ").strip().lower()
        if value in ("yes", "y"):
            return True
        if value in ("no", "n"):
            return False
        print("  Please type yes or no. This is never guessed for you.")


def main() -> int:
    print("MediNearby - add one product (for example an Ayurvedic juice)")
    print("Keep the physical pack in front of you and copy from its label.\n")
    ayurvedic = _yes_no("Is this an Ayurvedic product?")
    if ayurvedic:
        print("  First verify the AYUSH licence and label on the pack, and")
        print("  do not write any disease-cure claim anywhere.")
        if not _yes_no("Have you / a pharmacist verified the pack label?"):
            print("Nothing added. Verify the pack first, then run this again.")
            return 1
    answers = {
        "sku": _required("SKU (unique code, e.g. AYU-001)",
                         "AYU-001" if ayurvedic else ""),
        "name": _required("Product name (as on the pack)"),
        "brand": _ask("Brand (blank if none)"),
        "manufacturer": _ask("Manufacturer (blank if not sure - never guess)"),
        "composition": _required(
            "Ingredients, e.g. 'Amla:as per label; Aloe Vera:as per label'"),
        "dosage_form": _required("Form (juice / bottle / tablet / powder ...)",
                                 "juice" if ayurvedic else ""),
        "pack_size": _required("Pack size (e.g. 500 ml)"),
        "category": _required("Category", "Ayurvedic" if ayurvedic else ""),
        "schedule": "ayurvedic" if ayurvedic else _required(
            "Schedule (none/OTC, non-drug, G, H, H1, X, K, C, other)",
            "none/OTC"),
        "blocked": "false", "blocked_reason": "",
        "price_type": "verified",
        "source_note": "Added with add_product.py from the physical pack label.",
        "barcodes": _ask("Barcode read off the real pack (blank if none)"),
    }
    while True:
        raw = _required("Price in rupees (e.g. 199 or 199.50)")
        try:
            answers["price_paise"] = str(round(float(raw) * 100))
            break
        except ValueError:
            print("  Please type a number, e.g. 199")
    answers["prescription_required"] = (
        "true" if _yes_no("Does this need a prescription? "
                          "(answer from the label / pharmacist)") else "false")
    config = Config.from_env()
    init_db(config.database_path)
    conn = connect(config.database_path)
    try:
        counts = add_one(conn, answers)
    except ValueError as exc:
        print(f"\nNothing added: {exc}")
        return 1
    finally:
        conn.close()
    print(f"\nDone: {counts['inserted']} product added "
          f"({answers['sku']} - {answers['name']}).")
    print("It will show on the website straight away; no restart needed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
