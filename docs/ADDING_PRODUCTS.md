# Baad mein Ayurvedic juice / naya product kaise add karein

Sabse aasan tareeka: ek-ek product, sawal-jawab se. CSV edit karne ki
zaroorat nahi.

## Ek product add karna (sabse aasan)

Packet saamne rakho, phir PythonAnywhere ki Bash console mein:

```bash
cd ~/medinearby-mvp && ~/.virtualenvs/medinearby-venv/bin/python add_product.py
```

Tool simple sawal puchega:

1. Ayurvedic hai ya nahi (yes/no)
2. Pack label verify kiya ya nahi — Ayurvedic ke liye pehle AYUSH licence
   aur label check karna zaroori hai
3. SKU — unique code, jaise `AYU-001`, agla `AYU-002`
4. Product ka naam, brand, manufacturer (pakka na ho to blank)
5. Ingredients packet se, jaise `Amla:as per label; Aloe Vera:as per label`
6. Form (juice), pack size (500 ml), category (Ayurvedic)
7. Price rupees mein, jaise `199`
8. Prescription chahiye ya nahi — ye jawab label / pharmacist se dena hai,
   tool kabhi khud guess nahi karta
9. Barcode sirf asli packet se padh kar, warna blank

Done aate hi product website par dikhne lagega. Restart ki zaroorat nahi.
Wahi SKU dobara doge to tool mana kar dega — kuch overwrite nahi hoga.

## Bahut saare product ek saath (CSV)

`ayurvedic_template.csv` se shuru karo (uski EXAMPLE rows delete karke),
phir:

```bash
cd ~/medinearby-mvp && ~/.virtualenvs/medinearby-venv/bin/python import_catalog.py my_products.csv
```

Fields: `sku, name, brand, manufacturer, composition, dosage_form,
pack_size, price_paise, price_type, category, schedule,
prescription_required, blocked, blocked_reason, source_note, barcodes`.
Price paise mein hoti hai (19900 = Rs. 199). Ayurvedic ke liye
`schedule=ayurvedic`, `category=Ayurvedic`. Ek bhi row galat ho to poori
file reject hogi, line number ke saath.

## Zaroori baatein

- Kisi bhi product par bimari theek karne ka claim mat likho.
- Ayurvedic medicines/juices ko AYUSH licence aur sahi label chahiye hota
  hai; kuch restricted bhi ho sakte hain. Pharmacist/owner pehle verify
  kare, importer kabhi guess nahi karta.
- Barcode kabhi invent mat karo; sirf asli packet wala.
- Stock quantity kahin nahi hai, by design — shopkeeper order aane par
  Accept karke availability batata hai.
- Ayurvedic aur non-drug essentials par "same salt" options nahi dikhte,
  kyunki unka salt/strength match hota hi nahi.
