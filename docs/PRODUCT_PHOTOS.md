# Real product photos (MediNearby's own shop)

Every item shows, in this order:

1. **A real photo of the pack taken in MediNearby's own shop**, at
   `app/static/product-photos/<SKU>.jpg` (`.webp` / `.jpeg` also recognised
   if dropped in by hand; the import tool always writes `.jpg`);
2. the original local pack illustration, `app/static/products/<SKU>.svg`;
3. a fallback illustration for the dosage-form shape (items added later).

The choice is made once, in `app/catalog.py` (`product_image_info`), and the
API carries `image_url`, `image_alt` and `image_kind` (`real_photo` or
`illustration`). Home cards, the dedicated product page, cart/checkout and
same-salt alternatives all read those same fields, so a photo appears in all
of them at once. The product page's *"Pack illustration — actual pack may
look different"* caption is shown **only** for illustrations.

**Only MediNearby's own photos belong in that folder.** Retailer and
manufacturer pack photos are somebody else's copyrighted work, and they may
not be the pack, brand or size the shop actually sells. **Blocked controlled
items are never photographed**: the import tool refuses them, and the website
ignores a photo file dropped in for one by hand.

## No database change

There is no image column and no migration: the stable SKU is the filename.
The existing live database keeps working untouched, prices and pharmacist
edits included, and products added later with `add_product.py` or a CSV can
get a photo the same way.

## Importing (server shell only)

```bash
python add_product_photo.py MED-001 ~/photos/crocin.jpg   # one photo
python add_product_photo.py --folder ~/incoming-photos    # <SKU>.jpg files
python add_product_photo.py --missing                     # still illustrated
```

Pillow is already in `requirements.txt`, so this runs in the website's own
virtualenv, PythonAnywhere included. For every photo the tool:

- validates the SKU against the **live catalog** — an unknown SKU is refused,
  a blocked item is refused, and `med-001` still files under the catalog's
  own `MED-001` spelling;
- auto-orients from the phone's EXIF, then **strips EXIF, GPS location and
  all other metadata**, so a public photo never leaks where or when it was
  taken;
- converts to RGB (transparency onto white) and **pads, never crops**, onto a
  900×900 white square at JPEG quality 86. Borders are deliberately not
  auto-trimmed — a white pack on white paper would be trimmed into itself —
  so frame the pack tightly when shooting;
- refuses non-images, corrupt files, files over 30 MB and photos under
  400×400, and reports every imported and skipped file with the reason. Two
  files claiming one SKU are both skipped rather than guessed between;
- writes atomically and removes an older `.webp`/`.jpeg` for that SKU.

HEIC is not supported: set the phone camera to JPEG, or convert first.

## Caching

A photo URL carries `?v=<file mtime>-<size>`, so **replacing a photo busts
browser and phone caches by itself** — no manual version bump — while an
unchanged photo keeps a stable, cacheable URL. The service worker caches only
the app shell, never product images. The JavaScript that reads `image_kind`
shipped with the `?v=10` static bump and `medinearby-shell-v10`.

On PythonAnywhere after importing or uploading photos: **Web → Reload**.
Nothing else — no database step, no restart of anything else. Note that
`app/static/` is public, as the illustrations already were: a photo URL can
be opened by anyone who has it, which is why metadata stripping matters and
why nothing private (prescriptions, bills, people) may ever go in this folder.

## Shooting

The prioritised shot list with the exact filename for every item is kept with
the goal files, not in the code. In short: white paper or sheet, front of the
pack straight on, daylight without flash glare, one item per photo, pack
filling the frame, no price sticker covering the name, and send the originals.
Generic/unbranded items must be the actual brand the shop sells, and that
brand, pack size and price must be reported so the catalog row can be
corrected to match the photo — a real photo of a different pack than the row
describes is worse than an illustration.
