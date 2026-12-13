"""Load a licensed medicine library CSV into MediNearby.

    python import_catalog.py my_library.csv
    python import_catalog.py my_library.csv --on-duplicate update

Start from catalog_template.csv. Classification is required on every row and
must be verified by a registered pharmacist first -- this tool never guesses
whether a medicine needs a prescription. One bad row rejects the whole file.
"""
from __future__ import annotations
import argparse, sys
from pathlib import Path
from app.catalog_import import import_items, parse_catalog_csv
from app.config import Config
from app.db import connect, init_db

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv_file")
    parser.add_argument("--on-duplicate", choices=("error", "skip", "update"),
                        default="error")
    args = parser.parse_args()
    items, errors = parse_catalog_csv(Path(args.csv_file).read_text(encoding="utf-8-sig"))
    if errors:
        print("Nothing imported. Fix these rows first:")
        print("\n".join(f"  {e}" for e in errors))
        return 1
    config = Config.from_env(); init_db(config.database_path)
    conn = connect(config.database_path)
    try:
        counts = import_items(conn, items, args.on_duplicate)
    except ValueError as exc:
        print(f"Nothing imported: {exc}"); return 1
    finally:
        conn.close()
    print(f"Done: {counts['inserted']} inserted, {counts['updated']} updated, "
          f"{counts['skipped']} skipped, "
          f"{counts.get('barcodes_mapped', 0)} barcode(s) mapped.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
