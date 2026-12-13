"""Catalog barcode mappings - server shell only, never a web page.

    python barcodes.py list
    python barcodes.py map <code-read-off-the-pack> MED-001
    python barcodes.py unmap <code-read-off-the-pack>
    python barcodes.py demo-barcode MED-001
    python barcodes.py demo-barcode MED-001 --svg test-med001.svg

A mapping says only "this printed barcode belongs to this catalog
medicine". It is catalog data, never stock: no quantities and no
per-shop availability live here. There is no free complete Indian
barcode database to import, so mappings are built honestly -- a
pharmacy confirms an unknown barcode during MediNearby Verification,
the owner maps a code read off a real pack with ``map``, or a licensed
catalog CSV carries a ``barcodes`` column. Never map a code you have
not read off a pack (or a licensed file): an invented barcode would
make the verification check a lie.

``demo-barcode`` is the one exception, and it is labelled as such: it
makes a clearly-TEST typed code (for example TEST-MED001) so the whole
verification flow can be demonstrated without a real pack, and can
write a printable Code 39 SVG label of that TEST code. Typing the code
always works, whatever a camera can or cannot read.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from app.config import Config
from app.db import connect, init_db
from app.verification import VerificationError, map_barcode, normalize_barcode

# Code 39: nine elements per character (bar, space, bar...), three of
# them wide. Enough for a printable TEST label with no new dependency.
_CODE39 = {
    "0": "000110100", "1": "100100001", "2": "001100001", "3": "101100000",
    "4": "000110001", "5": "100110000", "6": "001110000", "7": "000100101",
    "8": "100100100", "9": "001100100", "A": "100001001", "B": "001001001",
    "C": "101001000", "D": "000011001", "E": "100011000", "F": "001011000",
    "G": "000001101", "H": "100001100", "I": "001001100", "J": "000011100",
    "K": "100000011", "L": "001000011", "M": "101000010", "N": "000010011",
    "O": "100010010", "P": "001010010", "Q": "000000111", "R": "100000110",
    "S": "001000110", "T": "000010110", "U": "110000001", "V": "011000001",
    "W": "111000000", "X": "010010001", "Y": "110010000", "Z": "011010000",
    "-": "010000101", ".": "110000100", " ": "011000100", "$": "010101000",
    "/": "010100010", "+": "010001010", "%": "000101010", "*": "010010100",
}


def code39_svg(code: str, caption: str = "") -> str:
    """A printable Code 39 label. The code is also printed as text, so
    it can always simply be typed."""
    code = code.upper()
    if not code or any(c not in _CODE39 or c == "*" for c in code):
        raise ValueError("This code cannot be printed as Code 39.")
    narrow, wide, height, quiet = 2, 6, 90, 20
    bars, x = [], quiet
    for char in f"*{code}*":
        for index, element in enumerate(_CODE39[char]):
            width = wide if element == "1" else narrow
            if index % 2 == 0:  # bars on even elements, spaces on odd
                bars.append(f'<rect x="{x}" y="10" width="{width}" '
                            f'height="{height}" fill="#000"/>')
            x += width
        x += narrow  # inter-character gap
    width = x - narrow + quiet
    text = (caption or code).replace("&", "&amp;").replace("<", "&lt;")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" '
            f'height="{height + 55}" viewBox="0 0 {width} {height + 55}">'
            f'<rect width="{width}" height="{height + 55}" fill="#fff"/>'
            + "".join(bars)
            + f'<text x="{width // 2}" y="{height + 32}" text-anchor="middle" '
              f'font-family="monospace" font-size="18">{code}</text>'
              f'<text x="{width // 2}" y="{height + 50}" text-anchor="middle" '
              f'font-family="sans-serif" font-size="11">{text}</text></svg>\n')


def test_code(sku: str) -> str:
    return "TEST-" + re.sub(r"[^A-Z0-9]", "", sku.upper())


def _product(conn, value: str):
    row = conn.execute("SELECT * FROM products WHERE sku = ?", (value,)).fetchone()
    if row is None and value.isdigit():
        row = conn.execute("SELECT * FROM products WHERE id = ?",
                           (int(value),)).fetchone()
    return row


def main() -> int:
    config = Config.from_env()
    init_db(config.database_path)
    conn = connect(config.database_path)
    args = sys.argv[1:]
    try:
        if not args or args[0] == "list":
            rows = conn.execute(
                "SELECT b.barcode, b.source, p.sku, p.name"
                " FROM product_barcodes b JOIN products p ON p.id = b.product_id"
                " ORDER BY p.sku, b.barcode").fetchall()
            print(f"{len(rows)} catalog barcode mapping(s) "
                  "(catalog data, never stock):")
            for row in rows:
                print(f"  {row['barcode']:<20} {row['sku']:<12} "
                      f"{row['name']}  [{row['source']}]")
            if not rows:
                print("  (none yet - a pharmacy confirms the first real one "
                      "during MediNearby Verification)")
            return 0
        if args[0] == "map" and len(args) == 3:
            product = _product(conn, args[2])
            if product is None:
                print(f"No catalog medicine with SKU or id {args[2]!r}.")
                return 2
            result = map_barcode(conn, args[1], product["id"], "owner")
            conn.commit()
            print(f"{normalize_barcode(args[1])} -> {product['sku']} "
                  f"{product['name']} ({result}). Only map a code read off "
                  "a real pack or a licensed file.")
            return 0
        if args[0] == "unmap" and len(args) == 2:
            cursor = conn.execute("DELETE FROM product_barcodes WHERE barcode = ?",
                                  (normalize_barcode(args[1]),))
            conn.commit()
            print("Mapping removed." if cursor.rowcount else "No such mapping.")
            return 0 if cursor.rowcount else 2
        if args[0] == "demo-barcode" and len(args) in (2, 4):
            product = _product(conn, args[1])
            if product is None:
                print(f"No catalog medicine with SKU or id {args[1]!r}.")
                return 2
            code = test_code(product["sku"])
            result = map_barcode(conn, code, product["id"], "test")
            conn.commit()
            print(f"TEST code for {product['sku']} {product['name']}: {code} "
                  f"({result})")
            print("This is a demo code, not a real pack barcode. The rider "
                  "can type it during MediNearby Verification; batch and "
                  "expiry are still typed in the demo, exactly as a rider "
                  "reads them off a real pack.")
            if len(args) == 4:
                if args[2] != "--svg":
                    print(__doc__)
                    return 2
                Path(args[3]).write_text(
                    code39_svg(code, f"TEST ONLY - {product['name']}"),
                    encoding="utf-8")
                print(f"Printable Code 39 TEST label written to {args[3]}. "
                      "Typing the code always works if a camera cannot "
                      "read it.")
            return 0
        print(__doc__)
        return 2
    except VerificationError as exc:
        conn.rollback()
        print(f"Nothing changed. {exc}")
        return 2
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
