Real pack photos taken in MediNearby's own shop, one per SKU:
    <SKU>.jpg        e.g. MED-001.jpg

A photo here wins over the pack illustration in ../products/ everywhere
(cards, product page, cart, same-salt options). Import with
add_product_photo.py at the project root -- it validates the SKU, strips
EXIF/location metadata and makes a 900x900 square. See docs/PRODUCT_PHOTOS.md.

Only MediNearby's own shop photos. Never a retailer or manufacturer photo,
never a blocked controlled item, and nothing private: this folder is public.
