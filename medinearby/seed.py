
PHARMACIES = [
    {"id": "PH-101", "name": "Apollo Pharmacy 24x7", "lat": 28.8955, "lng": 76.6066,
     "eta": "14 mins", "rating": 4.9, "reviews": 1420, "license": "DL-HR-2026-8821",
     "address": "Model Town Main Market, Near D-Park", "pharmacist": "Dr. Rakesh Verma (B.Pharm)",
     "phone": "9812000001"},
    {"id": "PH-102", "name": "MedPlus Wellness Hub", "lat": 28.9012, "lng": 76.5980,
     "eta": "22 mins", "rating": 4.7, "reviews": 980, "license": "DL-HR-2025-4410",
     "address": "Sector 14 Shopping Complex, SCO-19", "pharmacist": "Neha Sharma (M.Pharm)",
     "phone": "9812000002"},
    {"id": "PH-103", "name": "Jan Aushadhi Kendra (Govt)", "lat": 28.8870, "lng": 76.6140,
     "eta": "30 mins", "rating": 4.8, "reviews": 2150, "license": "PMBJK-GOV-092",
     "address": "Medical Mor, PGIMS Gate No. 2", "pharmacist": "Suresh Hooda (B.Pharm)",
     "phone": "9812000003"},
    {"id": "PH-104", "name": "Sanjivani Medicos & Surgical", "lat": 28.9100, "lng": 76.6210,
     "eta": "38 mins", "rating": 4.5, "reviews": 610, "license": "DL-HR-2024-1920",
     "address": "Civil Road, Near Railway Station", "pharmacist": "Amit Bansal (D.Pharm)",
     "phone": "9812000004"},
]


MEDICINES = [
    ("MED-101", "Augmentin 625 Duo Tablet", "Amoxicillin (500mg) + Clavulanic Acid (125mg)",
     "GlaxoSmithKline (GSK)", 223, "Moxikind-CV 625", "Mankind Pharma", 95, 1, 42,
     "B26-AX9", "08/2027", "Antibiotics", "Strip of 10 Tablets",
     "Bacterial infections of lungs, airways, ears, urinary tract, and skin.",
     "1 tablet every 12 hours after a full meal.", "Mild nausea, diarrhea, or skin rash."),
    ("MED-102", "Dolo 650mg Tablet", "Paracetamol / Acetaminophen (650mg)",
     "Micro Labs Ltd", 34, "Pacimol 650", "Ipca Laboratories", 14, 0, 185,
     "DL-9921", "12/2027", "Fever & Pain", "Strip of 15 Tablets",
     "Fever reduction, headache, muscle ache, dental pain, and post-vaccine pyrexia.",
     "1 tablet every 6-8 hours as needed. Max 4 tablets in 24 hours.", "Rare at recommended dosage. Avoid alcohol."),
    ("MED-103", "Pan-D Capsule PR", "Pantoprazole (40mg) + Domperidone (30mg)",
     "Alkem Laboratories", 199, "Pantocid-DSR", "Sun Pharma", 78, 1, 64,
     "PA-4410", "05/2027", "Gastric & Acidity", "Strip of 15 Capsules",
     "GERD, heartburn, acid reflux, and peptic ulcers.",
     "1 capsule daily in the morning, 30 minutes before breakfast.", "Dry mouth, mild dizziness, or headache."),
    ("MED-104", "Telma 40 Tablet", "Telmisartan (40mg)",
     "Glenmark Pharmaceuticals", 245, "Telmikind 40", "Mankind Pharma", 65, 1, 50,
     "TM-302", "09/2028", "Cardiac & BP", "Strip of 30 Tablets",
     "Essential hypertension (high blood pressure) and cardiovascular risk reduction.",
     "1 tablet once daily at a fixed time.", "Dizziness upon standing, sinus inflammation, or back pain."),
    ("MED-105", "Allegra 120mg Tablet", "Fexofenadine Hydrochloride (120mg)",
     "Sanofi India Ltd", 218, "Fexo-120 Generic", "Cipla Ltd", 82, 0, 31,
     "AL-881", "11/2027", "Allergy & Cold", "Strip of 10 Tablets",
     "Seasonal allergic rhinitis, sneezing, runny nose, watery eyes, and skin hives.",
     "1 tablet once daily with water (avoid fruit juices).", "Non-drowsy formula; rare mild headache."),
    ("MED-106", "Shelcal 500mg Tablet", "Elemental Calcium (500mg) + Vitamin D3 (250 IU)",
     "Torrent Pharmaceuticals", 144, "Cipcal 500", "Cipla Ltd", 58, 0, 95,
     "SH-119", "04/2027", "Vitamins & Bones", "Strip of 15 Tablets",
     "Calcium and Vitamin D3 deficiency, osteoporosis support, and bone health.",
     "1 tablet daily after lunch or dinner.", "Well tolerated; drink plenty of water."),
    ("MED-107", "Glycomet-GP 2 Tablet PR", "Glimepiride (2mg) + Metformin (500mg SR)",
     "USV Pvt Ltd", 215, "Glimestar-M2", "Discovery Mankind", 88, 1, 44,
     "GL-772", "10/2027", "Diabetes Care", "Strip of 15 Tablets",
     "Type 2 Diabetes Mellitus glycemic control when diet and exercise alone are insufficient.",
     "1 tablet daily with breakfast or first main meal.", "Monitor blood sugar to prevent hypoglycemia."),
    ("MED-108", "Azithral 500 Tablet", "Azithromycin (500mg)",
     "Alembic Pharmaceuticals", 132, "Azee 500", "Cipla Ltd", 54, 1, 9,
     "AZ-104", "02/2027", "Antibiotics", "Strip of 5 Tablets",
     "Throat infections, tonsillitis, bronchitis, sinusitis, and skin infections.",
     "1 tablet once daily for 3 to 5 days as prescribed.", "Abdominal cramping or loose stools."),
]

# Each pharmacy stocks the same 8 medicines under its own ids, so each
# shop has its own stock. PH-101 keeps the original MED-101..108 ids.
# The other shops get the same medicines with a slightly lower stock.
PHARMACY_STOCK_OFFSET = {"PH-101": 0, "PH-102": 2, "PH-103": 4, "PH-104": 6}

def _medicine_rows():
    """One row per (pharmacy, medicine): MED-1xx for PH-101, MED-2xx for
    PH-102, MED-3xx for PH-103, MED-4xx for PH-104."""
    rows = []
    for shop in PHARMACIES:
        prefix = shop["id"][-1]  # "1" for PH-101, "2" for PH-102...
        offset = PHARMACY_STOCK_OFFSET[shop["id"]]
        for i, med in enumerate(MEDICINES):
            med_id = f"MED-{prefix}0{i + 1}"
            stock = max(0, med[9] - offset - (i % 3)) if offset else med[9]
            rows.append((med_id,) + med[1:9] + (stock,) + med[10:] + (shop["id"],))
    return rows


def seed(conn):
    # Seed data is inserted ONLY once per database, tracked by a marker in
    # the meta table. Checking "pharmacies is empty" was not enough: after
    # a user removes ALL pharmacies the table is empty too, and the next
    # server restart resurrected all 4 seeded shops and their 32 medicines.
    # Deletions must stick across restarts.
    seeded = conn.execute(
        "SELECT value FROM meta WHERE key = 'seeded'").fetchone()
    if seeded is None:
        for p in PHARMACIES:
            conn.execute(
                """INSERT OR IGNORE INTO pharmacies
                   (id, name, lat, lng, eta, rating, reviews, license, address, pharmacist, phone)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (p["id"], p["name"], p["lat"], p["lng"], p["eta"], p["rating"],
                 p["reviews"], p["license"], p["address"], p["pharmacist"], p["phone"]))
        conn.executemany(
            """INSERT OR IGNORE INTO medicines
               (id, name, salt, brand, mrp, generic_name, generic_brand, generic_price,
                sched_h, stock, batch, expiry, category, pack_size, uses, dosage, side_effects,
                pharmacy_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            _medicine_rows())
        conn.execute("INSERT INTO meta (key, value) VALUES ('seeded', '1')")
    # Migrations that must run on every start:
    # Fill in the phone only where a seeded pharmacy still has none, so a
    # re-registered pharmacy that re-used a seeded id keeps its own phone.
    for p in PHARMACIES:
        conn.execute(
            "UPDATE pharmacies SET phone = ? WHERE id = ? "
            "AND (phone IS NULL OR phone = '')",
            (p["phone"], p["id"]))
    # Medicines seeded before pharmacy_id existed belong to PH-101.
    conn.execute("UPDATE medicines SET pharmacy_id = 'PH-101' "
                 "WHERE pharmacy_id IS NULL AND id LIKE 'MED-1%'")
    # The old seeded demo order MN-88412 is removed: it used to show up
    # in every pharmacy console. Delete it from old databases too.
    conn.execute("DELETE FROM orders WHERE id = 'MN-88412'")
    conn.execute("DELETE FROM notifications WHERE order_id = 'MN-88412'")
    conn.commit()
