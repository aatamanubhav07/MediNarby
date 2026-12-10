from datetime import date, timedelta
from decimal import Decimal
from sqlalchemy.orm import Session

from app.core.enums import UserRole, PrescriptionCategory, LicenceStatus
from app.models.entities import (
    User,
    Customer,
    CustomerAddress,
    Pharmacy,
    PharmacyStaff,
    PharmacyLicence,
    DeliveryPartner,
    Medicine,
    MedicineIngredient,
)
from app.security.auth import hash_password
from app.services.inventory_service import InventoryService


def seed_initial_data(db: Session):
    """
    Seeds realistic Indian hyperlocal pharmacies, medicines, multi-batch inventory,
    customers, delivery partners, and admin accounts if the database is empty.
    """
    if db.query(User).count() > 0:
        return

    default_pw = hash_password("MediNearby@123")

    # 1. Admin & Pharmacist Reviewer
    admin_user = User(
        mobile_number="+919876543299",
        email="admin@medinearby.in",
        full_name="Dr. Vikramaditya Sen (Chief Compliance Admin)",
        hashed_password=default_pw,
        role=UserRole.ADMIN.value,
        is_active=True,
        is_mobile_verified=True,
    )
    reviewer_user = User(
        mobile="+919876543298",
        email="pharmacist.reviewer@medinearby.in",
        full_name="Meenakshi Iyer (Registered Pharmacist Reviewer)",
        hashed_password=default_pw,
        role=UserRole.PHARMACIST_REVIEWER.value,
        is_active=True,
        is_mobile_verified=True,
    )

    # 2. Demo Customer (Rohtak / NCR)
    cust_user = User(
        mobile="+919876543210",
        email="customer@medinearby.in",
        full_name="Aarav Hooda",
        hashed_password=default_pw,
        role=UserRole.CUSTOMER.value,
        is_active=True,
        is_mobile_verified=True,
    )
    db.add_all([admin_user, reviewer_user, cust_user])
    db.flush()

    customer = Customer(
        user_id=cust_user.id,
        date_of_birth=date(1995, 6, 15),
        gender="Male",
        blood_group="O+",
        known_allergies="None reported",
        emergency_contact="+919811122233",
        current_lat=28.8955,
        current_lng=76.6066,
    )
    db.add(customer)
    db.flush()

    addr = CustomerAddress(
        customer_id=customer.id,
        label="Home",
        address_line1="House No. 412, Sector 14",
        address_line2="Near HUDA Market",
        landmark="Opposite Community Center",
        city="Rohtak",
        state="Haryana",
        pincode="124001",
        latitude=28.8955,
        longitude=76.6066,
        is_default=True,
    )
    db.add(addr)

    # 3. Three Nearby Pharmacies (Within 1 km to 12 km of Rohtak Sector 14)
    pharm_owners_data = [
        {
            "mobile": "+919876543220",
            "email": "apollo.rohtak@medinearby.in",
            "owner_name": "Rajesh Gupta",
            "store_name": "Apollo Pharmacy - Sector 14 Market",
            "legal_name": "Apollo Pharmacies Retail Pvt Ltd",
            "gstin": "06AABCA1111A1Z5",
            "address": "SCO 18, Sector 14 Main Market, Rohtak",
            "lat": 28.8980,
            "lng": 76.6090,
            "prep_mins": 8,
            "licence_no": "HR-RTK-20B-2023-1001",
            "pharmacist": "Dr.Suresh Malik (B.Pharm)",
            "reg_no": "HSBPE-19402",
        },
        {
            "mobile": "+919876543221",
            "email": "medplus.modeltown@medinearby.in",
            "owner_name": "Anil Deshmukh",
            "store_name": "MedPlus Health Store - Model Town",
            "legal_name": "Optival Health Solutions Pvt Ltd",
            "gstin": "06AABCM2222B1Z2",
            "address": "Shop 4, Model Town Double Park Road, Rohtak",
            "lat": 28.8895,
            "lng": 76.5975,
            "prep_mins": 10,
            "licence_no": "HR-RTK-20B-2023-1002",
            "pharmacist": "Neha Dahiya (B.Pharm)",
            "reg_no": "HSBPE-22819",
        },
        {
            "mobile": "+919876543222",
            "email": "wellness.medical@medinearby.in",
            "owner_name": "Dr. Pawan Kadian",
            "store_name": "Jan Aushadhi & Wellness Medicos - PGIMS Road",
            "legal_name": "Kadian Healthcare & Medicos LLP",
            "gstin": "06AABCK3333C1Z9",
            "address": "Medical Mor, Near PGIMS Gate No. 2, Rohtak",
            "lat": 28.8825,
            "lng": 76.6010,
            "prep_mins": 12,
            "licence_no": "HR-RTK-20B-2024-1003",
            "pharmacist": "Sanjay Phogat (M.Pharm)",
            "reg_no": "HSBPE-30911",
        },
    ]

    pharmacies = []
    for pdata in pharm_owners_data:
        p_user = User(
            mobile=pdata["mobile"],
            email=pdata["email"],
            full_name=pdata["owner_name"],
            hashed_password=default_pw,
            role=UserRole.PHARMACY.value,
            is_active=True,
            is_mobile_verified=True,
        )
        db.add(p_user)
        db.flush()

        pharm = Pharmacy(
            owner_user_id=p_user.id,
            store_name=pdata["store_name"],
            legal_business_name=pdata["legal_name"],
            gstin=pdata["gstin"],
            contact_phone=pdata["mobile"],
            address_line=pdata["address"],
            city="Rohtak",
            state="Haryana",
            pincode="124001",
            latitude=pdata["lat"],
            longitude=pdata["lng"],
            is_open=True,
            opening_hours="07:00 AM - 11:30 PM",
            is_verified=True,
            supports_delivery=True,
            avg_prep_time_mins=pdata["prep_mins"],
            rating=4.8,
        )
        db.add(pharm)
        db.flush()

        lic = PharmacyLicence(
            pharmacy_id=pharm.id,
            licence_type="Form 20 & Form 21 Retail Drug Licence",
            licence_number=pdata["licence_no"],
            issuing_authority="Food & Drugs Administration (FDA), Haryana",
            valid_from=date.today() - timedelta(days=365),
            valid_until=date.today() + timedelta(days=1095),
            verification_status=LicenceStatus.VERIFIED.value,
            verified_by_admin_id=admin_user.id,
            admin_remarks="Verified retail drug licence and registered pharmacist certificate.",
        )
        staff = PharmacyStaff(
            pharmacy_id=pharm.id,
            full_name=pdata["pharmacist"],
            role_title="Registered Pharmacist",
            pharmacist_registration_no=pdata["reg_no"],
            is_active=True,
        )
        db.add_all([lic, staff])
        pharmacies.append(pharm)

    # 4. Delivery Partners
    rider_user = User(
        mobile="+919876543230",
        email="rider.ravi@medinearby.in",
        full_name="Ravi Kumar Sangwan",
        hashed_password=default_pw,
        role=UserRole.DELIVERY.value,
        is_active=True,
        is_mobile_verified=True,
    )
    db.add(rider_user)
    db.flush()

    rider = DeliveryPartner(
        user_id=rider_user.id,
        vehicle_type="Electric Two-Wheeler (Ather)",
        vehicle_Plate_number="HR-12-AB-7788",
        driving_licence_no="HR1220190045123",
        is_verified=True,
        is_available=True,
        current_lat=28.8965,
        current_lng=76.6075,
        rating=4.9,
        completed_deliveries_count=142,
    )
    db.add(rider)

    # 5. Structured Medicine Catalogue (Sample testing records; no medical invention or auto-substitution)
    meds_seed = [
        {
            "medicine_name": "Dolo 650 Tablet",
            "brand_name": "Dolo",
            "generic_name": "Paracetamol",
            "salt_composition": "Paracetamol (650mg)",
            "strength": "650 mg",
            "dosage_form": "Tablet",
            "manufacturer": "Micro Labs Ltd",
            "pack_size": "Strip of 15 Tablets",
            "barcode": "8901234560001",
            "prescription_category": PrescriptionCategory.OTC.value,
            "mrp": Decimal("33.75"),
            "aliases": "dolo, dolo650, paracetamol, fever, headache",
            "ingredients": [("Paracetamol", "650 mg", "IP")],
        },
        {
            "medicine_name": "Augmentin 625 Duo Tablet",
            "brand_name": "Augmentin",
            "generic_name": "Amoxycillin + Clavulanic Acid",
            "salt_composition": "Amoxycillin (500mg) + Clavulanic Acid (125mg)",
            "strength": "625 mg",
            "dosage_form": "Tablet",
            "manufacturer": "GlaxoSmithKline Pharmaceuticals Ltd",
            "pack_size": "Strip of 10 Tablets",
            "barcode": "8901234560002",
            "prescription_category": PrescriptionCategory.SCHEDULE_H.value,
            "mrp": Decimal("223.40"),
            "aliases": "augmentin, amoxicillin, clavulanate, antibiotic",
            "ingredients": [("Amoxycillin", "500 mg", "IP"), ("Clavulanic Acid", "125 mg", "IP")],
        },
        {
            "medicine_name": "Pan 40 Tablet",
            "brand_name": "Pan",
            "generic_name": "Pantoprazole",
            "salt_composition": "Pantoprazole (40mg)",
            "strength": "40 mg",
            "dosage_form": "Tablet",
            "manufacturer": "Alkem Laboratories Ltd",
            "pack_size": "Strip of 15 Tablets",
            "barcode": "8901234560003",
            "prescription_category": PrescriptionCategory.SCHEDULE_H.value,
            "mrp": Decimal("165.00"),
            "aliases": "pan40, pantoprazole, acidity, gas, antacid",
            "ingredients": [("Pantoprazole", "40 mg", "IP")],
        },
        {
            "medicine_name": "Cetrizine 10mg Tablet (Okacet)",
            "brand_name": "Okacet",
            "generic_name": "Cetirizine Hydrochloride",
            "salt_composition": "Cetirizine (10mg)",
            "strength": "10 mg",
            "dosage_form": "Tablet",
            "manufacturer": "Cipla Ltd",
            "pack_size": "Strip of 10 Tablets",
            "barcode": "8901234560004",
            "prescription_category": PrescriptionCategory.OTC.value,
            "mrp": Decimal("21.50"),
            "aliases": "cetirizine, okacet, allergy, cold, antihistamine",
            "ingredients": [("Cetirizine Hydrochloride", "10 mg", "IP")],
        },
        {
            "medicine_name": "Shelcal 500 Tablet",
            "brand_name": "Shelcal",
            "generic_name": "Calcium + Vitamin D3",
            "salt_composition": "Elemental Calcium (500mg) + Vitamin D3 (250 IU)",
            "strength": "500 mg / 250 IU",
            "dosage_form": "Tablet",
            "manufacturer": "Torrent Pharmaceuticals Ltd",
            "pack_size": "Strip of 15 Tablets",
            "barcode": "8901234560005",
            "prescription_category": PrescriptionCategory.OTC.value,
            "mrp": Decimal("144.00"),
            "aliases": "shelcal, calcium, vitamin d3, bone supplement",
            "ingredients": [("Elemental Calcium", "500 mg", "IP"), ("Vitamin D3", "250 IU", "IP")],
        },
        {
            "medicine_name": "Electral ORS Powder Sachet",
            "brand_name": "Electral",
            "generic_name": "Oral Rehydration Salts (WHO Formula)",
            "salt_composition": "Sodium Chloride + Potassium Chloride + Sodium Citrate + Dextrose",
            "strength": "21.8 g",
            "dosage_form": "Powder Sachet",
            "manufacturer": "FDC Ltd",
            "pack_size": "Sachet of 21.8g",
            "barcode": "8901234560006",
            "prescription_category": PrescriptionCategory.OTC.value,
            "mrp": Decimal("22.35"),
            "aliases": "electral, ors, rehydration, dehydration",
            "ingredients": [("Oral Rehydration Salts IP", "21.8 g", "IP")],
        },
    ]

    medicines = []
    for m in meds_seed:
        med_obj = Medicine(
            medicine_name=m["medicine_name"],
            brand_name=m["brand_name"],
            generic_name=m["generic_name"],
            salt_composition=m["salt_composition"],
            strength=m["strength"],
            dosage_form=m["dosage_form"],
            manufacturer=m["manufacturer"],
            pack_size=m["pack_size"],
            barcode=m["barcode"],
            prescription_category=m["prescription_category"],
            mrp_indicative=m["mrp"],
            search_aliases=m["aliases"],
        )
        db.add(med_obj)
        db.flush()

        for ing_name, ing_str, std in m["ingredients"]:
            db.add(
                MedicineIngredient(
                    medicine_id=med_obj.id,
                    ingredient_name=ing_name,
                    strength_value=ing_str,
                    pharmacopoeia_standard=std,
                )
            )
        medicines.append(med_obj)

    db.flush()

    # 6. Multi-batch Inventory across the 3 Pharmacies (competitive pricing)
    today = date.today()
    price_multipliers = [Decimal("0.90"), Decimal("0.86"), Decimal("0.82")]  # 10%, 14%, 18% discounts

    for p_idx, pharm in enumerate(pharmacies):
        mult = price_multipliers[p_idx]
        for m_idx, med in enumerate(medicines):
            selling = (med.mrp_indicative * mult).quantize(Decimal("0.01"))
            # Add Batch A (Expiring in ~8 months - FEFO primary batch)
            InventoryService.add_medicine_batch(
                db=db,
                pharmacy_id=pharm.id,
                medicine_id=med.id,
                batch_number=f"B26A-P{p_idx+1}M{m_idx+1}",
                manufacturing_date=today - timedelta(days=120),
                expiry_date=today + timedelta(days=240),
                quantity=35,
                mrp=med.mrp_indicative,
                selling_price=selling,
                actor_user_id=pharm.owner_user_id,
            )
            # Add Batch B (Expiring in ~18 months - secondary fresh batch)
            InventoryService.add_medicine_batch(
                db=db,
                pharmacy_id=pharm.id,
                medicine_id=med.id,
                batch_number=f"B27B-P{p_idx+1}M{m_idx+1}",
                manufacturing_date=today - timedelta(days=30),
                expiry_date=today + timedelta(days=540),
                quantity=50,
                mrp=med.mrp_indicative,
                selling_price=selling,
                actor_user_id=pharm.owner_user_id,
            )

    db.commit()
