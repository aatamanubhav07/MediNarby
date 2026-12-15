"""Import REAL pack photos taken in MediNearby's own shop - shell only.

    python add_product_photo.py MED-001 ~/photos/crocin.jpg   # one photo
    python add_product_photo.py --folder ~/incoming-photos    # a folder of
                                                              # <SKU>.jpg files
    python add_product_photo.py --missing                     # what is left

A photo lands at app/static/product-photos/<SKU>.jpg and from then on wins
over the pack illustration everywhere (cards, product page, cart, same-salt
options); items without a photo keep their illustration. There is no
database change -- the stable SKU is the filename -- so the live database
is untouched. On PythonAnywhere, reload the web app after importing.

Only MediNearby's own shop photos belong here. Never copy a retailer or
manufacturer photo into this folder: that is somebody else's copyrighted
work, and it may not even be the pack the shop actually sells.

What the tool does to every photo, and why:
- validates the SKU against the live catalog (unknown SKU = refused, and
  blocked controlled items are refused outright -- do not photograph them);
- auto-orients from the phone's EXIF, then strips EXIF, GPS location and
  every other metadata block, so a public product photo never leaks where
  or when it was taken;
- converts to RGB (transparency flattened onto white) and pads -- never
  crops -- onto a consistent 900x900 white square, so no part of a pack
  can be cut off. Borders are deliberately NOT auto-trimmed: a white pack
  on white paper would be trimmed into itself. Frame the pack tightly
  when shooting instead;
- refuses non-images, corrupt files and photos under 400x400, which would
  only look blurry on the product page.

Pillow is already a project requirement (requirements.txt), so this runs
in the same virtualenv as the website, PythonAnywhere included.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from app import catalog as catalog_module
from app.catalog import PHOTO_EXTENSIONS

CANVAS = 900                 # square output, plenty for cards + detail
MIN_SIDE = 400               # smaller than this is blurry on a phone
MAX_BYTES = 30 * 1024 * 1024
MAX_PIXELS = 60_000_000      # a phone photo, not a decompression bomb
JPEG_QUALITY = 86
SOURCE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
SOURCE_FORMATS = {"JPEG", "MPO", "PNG", "WEBP", "BMP", "TIFF"}


class PhotoError(ValueError):
    """One photo refused, with the plain reason to show the operator."""


def _photo_dir(photo_dir=None) -> Path:
    # Read through the module so tests (and a relocated tree) can point
    # app.catalog.PRODUCT_PHOTO_DIR elsewhere and everything follows.
    return Path(photo_dir) if photo_dir else catalog_module.PRODUCT_PHOTO_DIR


def load_catalog(conn) -> dict:
    """{SKU: row-dict} for every active product in the live database, so
    products added later with add_product.py / CSV can get photos too."""
    return {row["sku"]: dict(row) for row in conn.execute(
        "SELECT sku, name, category, dosage_form, pack_size, blocked"
        " FROM products WHERE active = 1 ORDER BY sku")}


def _check_sku(sku: str, catalog: dict) -> tuple[str, dict]:
    """(catalog's exact SKU, product). Typing med-001 is fine, but the
    file is always named with the catalog's own spelling, because that
    is what the website looks up."""
    matches = [key for key in catalog if key.upper() == sku.upper()]
    if len(matches) != 1:
        raise PhotoError(
            f"unknown SKU {sku!r} - it is not in the catalog, so nothing "
            "was imported (check the code against --missing)")
    sku, product = matches[0], catalog[matches[0]]
    if product.get("blocked"):
        raise PhotoError(
            f"{sku} is a blocked controlled item - do not photograph it; "
            "it keeps its illustration and can never be ordered")
    return sku, product


def process_photo(source: Path) -> Image.Image:
    """One source file -> a clean 900x900 RGB image with no metadata."""
    source = Path(source)
    if not source.is_file():
        raise PhotoError(f"{source} does not exist")
    if source.suffix.lower() not in SOURCE_SUFFIXES:
        hint = (" (HEIC is not supported - set the phone camera to JPEG, "
                "or convert the file first)"
                if source.suffix.lower() in (".heic", ".heif") else "")
        raise PhotoError(f"{source.name} is not a photo file this tool "
                         f"accepts{hint}")
    if source.stat().st_size > MAX_BYTES:
        raise PhotoError(f"{source.name} is over {MAX_BYTES // (1024 * 1024)}"
                         " MB - send the phone original, not a huge export")
    try:
        with Image.open(source) as probe:
            probe.verify()          # corrupt/truncated files fail here
        with Image.open(source) as opened:
            if opened.format not in SOURCE_FORMATS:
                raise PhotoError(f"{source.name} is not a JPEG/PNG/WebP photo")
            if opened.width * opened.height > MAX_PIXELS:
                raise PhotoError(f"{source.name} is implausibly large")
            opened.seek(0)          # first frame of an animated WebP/MPO
            # Rotate the pixels upright FIRST; the EXIF that said how is
            # dropped with everything else below.
            image = ImageOps.exif_transpose(opened)
            image.load()
    except PhotoError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise PhotoError(f"{source.name} could not be read as a photo "
                         f"(corrupt or not an image): {exc}") from exc
    if min(image.size) < MIN_SIDE:
        raise PhotoError(
            f"{source.name} is only {image.width}x{image.height} - too "
            f"small (at least {MIN_SIDE}x{MIN_SIDE}); retake it or send "
            "the original, not a thumbnail")
    if image.mode in ("RGBA", "LA", "PA") or (
            image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        flat = Image.new("RGB", rgba.size, "white")
        flat.paste(rgba, mask=rgba.getchannel("A"))
        image = flat
    else:
        image = image.convert("RGB")
    # Fit INSIDE the square and pad with white: the whole pack always
    # survives, whatever shape the phone photo was.
    image.thumbnail((CANVAS, CANVAS), Image.LANCZOS)
    if max(image.size) < CANVAS:    # a small-but-allowed photo, scaled up
        scale = CANVAS / max(image.size)
        image = image.resize((round(image.width * scale),
                              round(image.height * scale)), Image.LANCZOS)
    canvas = Image.new("RGB", (CANVAS, CANVAS), "white")
    canvas.paste(image, ((CANVAS - image.width) // 2,
                         (CANVAS - image.height) // 2))
    # A brand-new image: no EXIF, no GPS, no ICC, no comment, nothing
    # carried over from the phone file.
    canvas.info.clear()
    return canvas


def import_photo(sku: str, source, catalog: dict, photo_dir=None) -> Path:
    """Import one photo for one SKU. Raises PhotoError, importing nothing,
    on an unknown/blocked SKU or an unusable file. Returns the saved path."""
    sku, _product = _check_sku(str(sku or "").strip(), catalog)
    image = process_photo(Path(source))
    folder = _photo_dir(photo_dir)
    folder.mkdir(parents=True, exist_ok=True)
    destination = folder / f"{sku}.jpg"
    temporary = folder / f".{sku}.jpg.tmp"
    try:
        image.save(temporary, "JPEG", quality=JPEG_QUALITY, optimize=True,
                   progressive=True)
        temporary.replace(destination)   # atomic: never a half photo live
    finally:
        temporary.unlink(missing_ok=True)
    # One photo per SKU: an older hand-dropped .webp/.jpeg must not linger
    # and confuse the next person (the .jpg would win anyway).
    for extension in PHOTO_EXTENSIONS:
        if extension != ".jpg":
            (folder / f"{sku}{extension}").unlink(missing_ok=True)
    return destination


def import_folder(folder, catalog: dict, photo_dir=None) -> dict:
    """Import every <SKU>.<photo> file in a folder.

    Returns {"imported": [(sku, name, path)], "skipped": [(file, reason)]}.
    A bad file never stops the batch, and two files claiming the same SKU
    are both skipped rather than guessed between.
    """
    folder = Path(folder)
    if not folder.is_dir():
        raise PhotoError(f"{folder} is not a folder")
    files = sorted(p for p in folder.iterdir()
                   if p.is_file() and not p.name.startswith("."))
    by_sku: dict[str, list[Path]] = {}
    for path in files:
        by_sku.setdefault(path.stem.strip().upper(), []).append(path)
    imported, skipped = [], []
    for path in files:
        sku = path.stem.strip().upper()
        if len(by_sku[sku]) > 1:
            skipped.append((path.name,
                            f"more than one file for {sku} - keep the one "
                            "photo you want and run this again"))
            continue
        try:
            destination = import_photo(sku, path, catalog, photo_dir)
        except PhotoError as exc:
            skipped.append((path.name, str(exc)))
        else:
            imported.append((destination.stem,
                             catalog[destination.stem]["name"], destination))
    return {"imported": imported, "skipped": skipped}


def has_real_photo(sku: str, photo_dir=None) -> bool:
    folder = _photo_dir(photo_dir)
    return any((folder / f"{sku}{ext}").is_file()
               and (folder / f"{sku}{ext}").stat().st_size
               for ext in PHOTO_EXTENSIONS)


def missing_photos(catalog: dict, photo_dir=None) -> list[dict]:
    """Catalog rows still showing an illustration, blocked items excluded
    (they are never photographed)."""
    return [product for sku, product in sorted(catalog.items())
            if not product.get("blocked")
            and not has_real_photo(sku, photo_dir)]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Import MediNearby's own shop pack photos "
                    "(docs/PRODUCT_PHOTOS.md).")
    parser.add_argument("args", nargs="*",
                        help="SKU and photo file, e.g. MED-001 crocin.jpg")
    parser.add_argument("--folder", metavar="DIR",
                        help="import a folder of <SKU>.jpg photos")
    parser.add_argument("--missing", action="store_true",
                        help="list the SKUs still showing an illustration")
    parsed = parser.parse_args(argv)
    if bool(parsed.folder) + parsed.missing + bool(parsed.args) != 1:
        parser.print_usage(sys.stderr)
        print("Give exactly one of: SKU + photo, --folder DIR, --missing.",
              file=sys.stderr)
        return 2

    from app.config import Config
    from app.db import connect, init_db
    config = Config.from_env()
    init_db(config.database_path)
    conn = connect(config.database_path)
    try:
        catalog = load_catalog(conn)
    finally:
        conn.close()

    if parsed.missing:
        missing = missing_photos(catalog)
        photographable = sum(1 for p in catalog.values()
                             if not p.get("blocked"))
        print(f"Real shop photos: {photographable - len(missing)} of "
              f"{photographable} items. Still showing an illustration "
              f"({len(missing)}):\n")
        for product in missing:
            print(f"  {product['sku']}.jpg  {product['name']} "
                  f"({product['dosage_form']}, {product['pack_size']})"
                  f"  [{product['category']}]")
        if not missing:
            print("  Nothing - every item has a real photo.")
        return 0

    try:
        if parsed.folder:
            result = import_folder(parsed.folder, catalog)
        else:
            if len(parsed.args) != 2:
                parser.print_usage(sys.stderr)
                print("One photo needs both: SKU and photo file, "
                      "e.g. MED-001 crocin.jpg", file=sys.stderr)
                return 2
            destination = import_photo(parsed.args[0], parsed.args[1], catalog)
            sku = destination.stem
            result = {"imported": [(sku, catalog[sku]["name"], destination)],
                      "skipped": []}
    except PhotoError as exc:
        print(f"Nothing imported: {exc}", file=sys.stderr)
        return 1

    for sku, name, destination in result["imported"]:
        print(f"  imported  {sku}  {name}  ->  {destination}")
    for filename, reason in result["skipped"]:
        print(f"  SKIPPED   {filename}: {reason}")
    print(f"\n{len(result['imported'])} imported, "
          f"{len(result['skipped'])} skipped. "
          f"{len(missing_photos(catalog))} items still show an illustration "
          "(--missing lists them).")
    if result["imported"]:
        print("On PythonAnywhere: Web -> Reload, then the photos are live. "
              "The URL version changes by itself, so phones fetch the new "
              "photo instead of a cached illustration.")
    return 1 if result["skipped"] and not result["imported"] else 0


if __name__ == "__main__":
    sys.exit(main())
