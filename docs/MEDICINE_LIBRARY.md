# Medicine library

Seed: **153 items — 65 no-prescription, 85 prescription-required and orderable,
3 blocked** controlled items (shown as not available for delivery, never
orderable through the UI or API). Every item carries name, brand, manufacturer
(blank where not consistently verified), composition (salts + strengths),
dosage form, pack size, price, category, schedule, prescription classification,
blocked reason and a source note. Search/filter works by name, salt, brand and
category, and every medicine is badged **No prescription needed** or
**Prescription required**.

**Plainly:** this seed is **not every medicine in India**, all prices are
**TEST prices** (not verified MRPs), and a **registered pharmacist must verify
every classification, pack and price** against the current Drugs Rules, Gazette
notifications and the physical pack before launch.

**Legal risk to confirm first:** doorstep-delivery notification G.S.R. 220(E)
(2020) is reported to exclude Schedule **H1 and X** and to speak of prescriptions
received physically or by email — which may not cover **in-app upload**, and may
limit delivery to the pharmacy's revenue district. Its present status could not
be confirmed from the sources below. The 3 orderable H1 seed items (cefixime x2,
levofloxacin) and app upload must be confirmed with the **Haryana state drugs
controller / a drugs-law lawyer** before any real sale; if H1 delivery is not
permitted, set those rows `blocked=true` by CSV update. See docs/SCANNER.md.

## Loading a full licensed library

```bash
python import_catalog.py my_library.csv                    # new SKUs only
python import_catalog.py my_library.csv --on-duplicate skip
python import_catalog.py my_library.csv --on-duplicate update
```

Start from `catalog_template.csv`. Composition is `Salt:Strength; Salt:Strength`,
prices are paise, and classification is required on every row — the importer
never guesses, rejects Schedule H/H1/X rows that are not prescription-required,
requires a reason for blocked rows, and rejects the whole file (with line
numbers) if any row is bad. Only import a library you are licensed to use and a
pharmacist has verified. There is no stock/inventory column, by design.

An optional `barcodes` column may carry real pack barcodes from the licensed
file, separated by semicolons. They are catalog mappings for MediNearby
Verification (docs/VERIFICATION.md), never stock, and a barcode already
mapped to a different medicine rejects the whole file. Leave it empty rather
than inventing a code: there is no free complete Indian barcode database, and
unknown barcodes are mapped only when a pharmacy confirms one on a real order.

## Generic salt-matching

Alternatives must match **every salt, every strength and the dosage form**
(combinations in full). Prices are compared per tablet/capsule/dose where packs
are countable, otherwise per pack with pack sizes shown. The customer chooses
explicitly — nothing is auto-substituted, the prescription requirement carries
over, and the pharmacist confirms substitution, release type and device before
dispensing.

---

# MediNearby medicine library — sources and classification notes

Accessed: 2026-12-11. Catalog: `app/data/medicine_catalog.json` (102 items: 17 no-prescription, 82 prescription-required and orderable, 3 blocked; 85 prescription-required including blocked).

This is a seeded MVP catalog, not legal/medical advice and not a launch-ready formulary. A registered pharmacist / drug-licence adviser must verify every SKU, pack, schedule label and price against the current Drugs Rules, Gazette notifications and the physical pack before launch.

## Legal framework used

- India has no simple official "OTC list" for everything. A Lok Sabha answer states the term OTC is not defined under the Drugs and Cosmetics Act, 1940 and rules, and non-prescription drugs such as aspirin/paracetamol are permitted at licensed premises without a prescription: https://eparlib.sansad.in/bitstream/123456789/437544/1/51591.pdf
- Secondary reading of the CDSCO-compiled Drugs Rules: Rule 65(9)(a) requires a prescription for Schedule H, H1 and X; Schedule K item 13 is only a household-remedies sale-licence exemption (including aspirin/paracetamol tablets, analgesic balms, antacid preparations, gripe water, cough preparations), not a general OTC list: https://www.medyzen.in/medicine/schedule/otc and https://cafoli.in/blog/export-otc-general-medicines-from-india-markets-rules
- CDSCO compilation of the Drugs Rules, 1945 (Schedule H "Prescription Drugs", including the class entries "Antibiotics" and "Corticosteroids"): https://drugscontrol.org/pdf/schedule_h.pdf
- Gazette Schedule H substitution, G.S.R. 160(E), 16 March 2006: https://rajasthanpharmacycouncil.in/admin/attachments/Schedule%20H.pdf
- Current Schedule H list reconciliations checked against that text: https://laafon.com/understanding-schedule-h-drugs-regulations-and-restrictions-in-india/ and https://www.trumachealthcare.net/schedule-h-drugs/
- Schedule H1 list (originally G.S.R. 588(E); cefixime, levofloxacin, codeine, alprazolam, tramadol etc.): https://medabha.com/blog/schedule-h1-drugs-list and https://www.searchmymed.com/blog/drug-reference/schedule-h1-complete-list
- Schedule X (16 substances including ketamine hydrochloride and methylphenidate; separate licence, duplicate prescription): https://www.trumachealthcare.net/schedule-x-drugs-list/ and https://www.medicolegalservices.in/schedule-x-drugs-india-list-prescription-rules/
- Schedule G (medical-supervision caution; metformin, insulin all types, chlorpheniramine/diphenhydramine etc.; Rule 65(9) does not name G): https://www.medyzen.in/blog/schedule-g-drugs and https://www.trumachealthcare.net/schedule-g-drugs-list/

## Conservative rule applied

`prescription_required=false` only for plain paracetamol, WHO ORS, a listed antacid gel, vitamins/folic acid/calcium-D3, povidone iodine solution and ispaghula husk. Anything doubtful, scheduled, antimicrobial, hormonal, steroid, inhaler, insulin, or chronic-therapy is `prescription_required=true`, even if it is commonly sold at counters without a prescription in practice.

Verified traps marked Rx:
- Ibuprofen (including Combiflam/Ibugesic Plus), diclofenac, cetirizine, levocetirizine, fexofenadine, omeprazole, pantoprazole, esomeprazole, rabeprazole, loperamide, domperidone, albendazole, acyclovir, allopurinol, glimepiride, amlodipine, atenolol, atorvastatin, clopidogrel, losartan, ramipril, telmisartan, enalapril, salbutamol, budesonide — named in Schedule H sources above.
- Antibiotics: Schedule H class entry; cefixime and levofloxacin specifically Schedule H1. Ciprofloxacin/azithromycin were not in the H1 list checked, so they are H, not H1.
- Steroids: "Corticosteroids" class entry in Schedule H (Wysolone, Foracort).
- Codeine cough syrup and alprazolam: Schedule H1, and blocked in this MVP. Ketamine: Schedule X, blocked.
- Metformin: Schedule G, not named in Rule 65(9), but marked prescription-required conservatively.
- Insulin: human insulin in Schedule H sources; insulin also appears in Schedule G/C discussions. Rx, cold-chain note.
- Sildenafil, levothyroxine, ondansetron: Schedule H examples at https://instapdf.in/schedule-h-drug-list/ — Rx.
- Emergency contraception (levonorgestrel 1.5 mg): progestational substances are a Schedule H class entry; marked Rx conservatively for the MVP, regardless of retail practice/exemptions that may apply.
- Low-dose aspirin 75 mg: aspirin was not found in the H list checked and paracetamol/aspirin are discussed as non-prescription in the Lok Sabha answer, but the antiplatelet SKU is marked `schedule="none/OTC", prescription_required=true` conservatively. Do not use this as a legal classification.
- Metronidazole: antimicrobial, Rx; schedule recorded H conservatively.
- Rosuvastatin, bisoprolol, cilnidipine, furosemide, metoprolol: cardiac Schedule H products in https://www.trumachealthcare.net/cardiac-medicines-list/ — Rx; verify exact current Schedule H entry/pack label before launch.
- High-dose cholecalciferol 60,000 IU: retailer listing said prescription not required, so kept no-prescription with a pharmacist-advice note; re-check policy before launch.

Excluded entirely: abortifacients (e.g. mifepristone/misoprostol products), narcotics/psychotropics other than the 3 blocked examples, tramadol/tapentadol, benzodiazepines other than blocked alprazolam, anti-TB drugs, injectables other than insulin/blocked ketamine, topical steroids/antifungals and cough/cold combinations whose schedule/formula was doubtful, and products whose composition could not be verified in the sources below. Blocked items have `price_paise=0`, `blocked=true` and must never be orderable.

## Product/composition sources (accessed 2026-12-11)

Brand compositions were checked in these retrieved listings/tenders, not from memory alone. Manufacturers are left `""` where they were not consistently verified across sources. Some pack sizes are explicitly seed packs in `source_note` and must be verified.

- Paracetamol brands/packs: https://www.medyzen.in/medicine/paracetamol-500 , https://vibcare.co.in/paracetamol , https://pharmeasy.in/online-medicine-order/crocin-advance-500mg-strip-of-15-tablets-42306
- Jan Aushadhi / PMBJP product list and examples (paracetamol 500/650, amlodipine, telmisartan, losartan, metformin, atorvastatin, cetirizine, omeprazole, amoxicillin, azithromycin, glimepiride, ibuprofen): https://avantiscdnprodstorage.blob.core.windows.net/legalupdatedocs/52454/MoCF-issued-a-notification-regarding-the-Pradhan-Mantri-Bhartiya-Janaushadhi-Pariyojana-February062026.pdf , https://haqdaar.in/pm-jan-aushadhi-pariyojana-generic-medicines-guide-2026/ , https://thewitfire.in/jan-aushadhi-medicines-price-list-quality-how-to-buy/
- Combiflam = Ibugesic Plus (ibuprofen 400 mg + paracetamol 325 mg): https://www.medyzen.in/compare/combiflam-vs-ibugesic-plus
- Montair-LC = Telekast-L (montelukast 10 mg + levocetirizine 5 mg): https://www.medyzen.in/compare/telekast-l-vs-montair-lc
- Augmentin/Moxikind-CV/Clavam 625 (amoxicillin 500 mg + clavulanic acid 125 mg): https://www.indiamart.com/proddetail/amoxicillin-625-mg-2856610073948.html
- Telma-AM / Telmed AM (telmisartan 40 mg + amlodipine 5 mg): https://www.magicinepharma.com/tablet/telma-am-40-mg-tablet , https://www.kauverymeds.com/product/telmed-am-tablet-51877
- Electral WHO ORS (glucose 13.5 g, sodium chloride 2.6 g, sodium citrate 2.9 g, potassium chloride 1.5 g per sachet): https://smpcs.mcaz.co.zw/admin/file-uploads/5296_Electral for for oral solution_FDC.pdf , https://kilocare.in/store/electral-ors-powder
- Uprise-D3 60K and Shelcal 500: https://www.swiftpharma.in/medical-supplies/catalogue/uprise-d3-60k-capsule , https://www.rupapharmac.com/nutritional-supplement.html
- Asthalin 100 mcg/200 doses and Foracort 200 (formoterol 6 mcg + budesonide 200 mcg, 120 doses): https://www.gracemedmart.com/asthma-medicine.html
- Government/institutional tender and formulary listings used for many brand-salt pairs (ICMR, GeM, NIT Andhra, JIPMER): https://www.icmr.gov.in/icmrobject/uploads/Tender/1775457316_quotationenquiryfordrugsandmedicines.pdf , https://mkp.gem.gov.in/uploaded_documents/51/16/877/OrderItem/BoqDocument/2025/8/6/product_specification_2025-08-06-17-11-24_6f4ebc7cda8649f2fd599b968847311f.pdf , https://jipmer.edu.in/sites/default/files/Tender%20Document%20%281%29.pdf
- Other brand-salt checks: https://dosefacts.org/ , https://rkmedicos.com/medicine/ , https://www.snmedicalcenter.in/medicines , https://trustmedspharma.com/store/shop?cat=Cardiac%20(BP%2FHeart) , https://www.netmeds.com/product/manforce-50mg-tablet-9s-lui1gt-8221698 , https://pharmeasy.in/online-medicine-order/eskuf-syp-138342

Note: the Manforce SKU in the catalog is Manforce 100 (sildenafil 100 mg, listed at https://www.medyzen.in/medicine ); the Netmeds link above was only a prescription-status check for the 50 mg product.

## Prices and salt matching

All prices are `price_type="test"` — plausible seed prices only, NOT verified MRPs, even where a source happened to show a price. They must be replaced with verified pack MRPs / pharmacy prices before launch. Generic/Jan Aushadhi and lower-priced alternatives are seeded cheaper than the branded item so savings UI works; where packs differ (Telma-AM vs Telmed AM, Thyronorm vs Eltroxin) the UI must compare per tablet, not per pack.

Salt names and strengths are normalized identically within each exact-match group. Validation found 30 same-composition + same-dosage-form groups, including 4 combination groups: ibuprofen+paracetamol, montelukast+levocetirizine, amoxicillin+clavulanic acid, and telmisartan+amlodipine.

Substitution warning for the app: exact salt/strength/form matching is a display aid only. A pharmacist must confirm substitution, release type (e.g. extended-release metoprolol), device (inhalers), and the prescription before dispensing.


---

# MediNearby — conservative no-prescription additions (research, 2026-12-11)

Read first: `~/workspace/medinearby-mvp/docs/MEDICINE_LIBRARY.md` (102 items, 17 no-Rx; test prices; pharmacist must verify every classification/pack/price; importer rejects Schedule H/H1/X rows not marked Rx). Nothing below duplicates the existing 17 except item 47, which is a generic WHO-ORS alternative to Electral — drop it if duplicates are unwanted.

**No MRPs, barcodes or manufacturers are asserted here. Every pack is a seed/test suggestion only. This is not legal/medical advice.**

## Legal basis and its limits

- India has no official general OTC list in the sources checked. A secondary reading of the CDSCO-compiled Drugs Rules, 1945 (to 1 July 2024) says Rule 65(9)(a) requires a prescription for Schedule H, H1 and X. The same secondary summaries, and an older Gazette snippet (G.S.R. 904(E), 1 Dec 2000, substituting Schedule H Note 2), describe an exclusion for preparations intended for topical/external use, with eye/ear/nose antibiotic-or-steroid and topical steroid/hydroquinone preparations brought back in (Notes 2 and 4). **I did not verify the current, consolidated Notes 2/4 text in a primary Drugs Rules source in this pass, so that topical exclusion is NOT treated below as settled law for any specific product** — see the Volini trap. Sources: https://www.medyzen.in/medicine/schedule/otc , https://www.medyzen.in/medicine/schedule/schedule-h , http://ia601508.us.archive.org/4/items/in.gazette.e.2000.1445/E_608_2013_016.pdf
- Drugs Rules compilation naming e.g. diclofenac sodium/potassium/acid in Schedule H: https://drugscontrol.org/pdf/schedule_h.pdf
- Schedule H list reconciliation (secondary) naming cetirizine, clotrimazole, corticosteroids/antibiotics class entries, diclofenac, loperamide, betamethasone: https://laafon.com/understanding-schedule-h-drugs-regulations-and-restrictions-in-india/
- Schedule K household remedies are a sale-licence exemption, not an OTC list, and must not contain Schedule G/H/X substances (secondary summary; cough *syrups* reportedly removed from that exemption 9 June 2026 — verify Gazette): https://pharmaguddu.com/drugs-schedule-c-c1-g-h-h1-k-p-m-n-and-x/ and https://laafon.com/top-7-wet-cough-syrups-in-india/
- **Devices:** a secondary compliance summary names dressings/cotton/gauze/bandages/tape/gloves/masks/alcohol swabs/cotton buds/thermometers/BP monitors/pulse oximeters/glucometers+strips/lancets/nebulisers/condoms/pregnancy kits as medical devices. I do **not** record any device risk class from it — verify the current CDSCO classification and the pharmacy's sale registration before launch: https://otoecom.com/india-product-licence-compliance-guide.php
- A 2026 DTAB *proposal* to widen sale-licence exemptions for pregnancy kits, glucometers, BP monitors, pulse oximeters, thermometers, cotton/gauze/plaster is a proposal in the source, **not** evidence of a current exemption. Do not rely on it: https://www.indiahealthbuddy.com/2026/09/29/dtab-proposes-wider-exemption-for-home-use-medical-devices/
- "Sold without prescription at counters / retailer OTC flag" is never used below as legal proof. Retailer pages are used only for product existence/composition, and conflicts are flagged.

Why-no-Rx codes: **D** = non-drug device/physical article named in the cited source (device sale-registration still to verify; no Schedule H/H1/X drug); **N** = non-drug hygiene/consumer article; **A** = Ayurvedic/herbal product as described in cited source, no scheduled allopathic active identified (licence/label to verify); **U** = unscheduled actives in sources checked (no H/H1/X/G active identified — pharmacist to confirm against current Rules and pack label); **F** = food/FSSAI-type product in cited source.

## 1. Recommended NEW no-prescription items (48)

| # | Name | Category | Composition/material (only as verified) | Seed/test pack | Why | Source |
|---|---|---|---|---|---|---|
|1|Adhesive bandages (plasters)|First aid|Leave generic material; unmedicated only|20 strips|D|https://otoecom.com/india-product-licence-compliance-guide.php|
|2|Sterile gauze swabs|First aid|Gauze; sizes in source 5x5, 7.5x7.5, 10x10 cm|10 swabs|D|https://mkp.gem.gov.in/catalog_data/catalog_support_document/buyer_documents/165522/54/78/703/CatalogAttrs/SpecificationDocument/2024/11/19/specification_first_aid_kit_2024-11-19-11-38-11_de83e62679079f6c2b211967ff88b64d.pdf|
|3|Absorbent cotton wool|First aid|Cotton|100 g|D|https://otoecom.com/india-product-licence-compliance-guide.php|
|4|Crepe bandage|First aid|Leave generic material|1 roll|D|https://otoecom.com/india-product-licence-compliance-guide.php|
|5|Adhesive / microporous surgical tape|First aid|Leave generic material|1 roll|D|https://www.apollopharmacy.in/otc/apollo-pharmacy-first-aid-kit|
|6|Roller gauze bandage|First aid|Gauze (7.5cm x 4m in cited kit)|1 roll|D|https://www.apollopharmacy.in/otc/apollo-pharmacy-first-aid-kit|
|7|Triangular bandage|First aid|Leave generic material|1|D|https://mkp.gem.gov.in/catalog_data/catalog_support_document/buyer_documents/165522/54/78/703/CatalogAttrs/SpecificationDocument/2024/11/19/specification_first_aid_kit_2024-11-19-11-38-11_de83e62679079f6c2b211967ff88b64d.pdf|
|8|Cotton buds / cotton tips|First aid|Cotton tips|100|D|https://otoecom.com/india-product-licence-compliance-guide.php|
|9|Alcohol swabs|First aid|Alcohol swab; do not invent %|50|D|https://otoecom.com/india-product-licence-compliance-guide.php|
|10|Disposable examination gloves|Hygiene|Leave material to pack (latex/nitrile varies)|50|D|https://otoecom.com/india-product-licence-compliance-guide.php|
|11|Face masks|Hygiene|Leave type/material to pack; make no N95 claim unless certified|50|D|https://otoecom.com/india-product-licence-compliance-guide.php|
|12|Digital clinical thermometer|Device|Digital thermometer|1|D|https://otoecom.com/india-product-licence-compliance-guide.php|
|13|Digital blood pressure monitor|Device|Leave model blank|1|D|https://otoecom.com/india-product-licence-compliance-guide.php|
|14|Pulse oximeter|Device|Leave model blank|1|D|https://otoecom.com/india-product-licence-compliance-guide.php|
|15|Glucometer (meter only)|Device|Leave model blank; strips are model-specific|1|D|https://otoecom.com/india-product-licence-compliance-guide.php|
|16|Blood glucose test strips|Device consumable|Must name exact compatible meter on real SKU; none verified here|25|D|https://otoecom.com/india-product-licence-compliance-guide.php|
|17|Lancets|Device consumable|Leave gauge to pack|50|D|https://otoecom.com/india-product-licence-compliance-guide.php|
|18|Urine pregnancy test kit|Self-test|Leave method/brand to licensed pack|1 test|D|https://otoecom.com/india-product-licence-compliance-guide.php|
|19|Condoms|Barrier contraceptive|Leave material to pack; sources conflict on device class, so record no class|10|D|https://www.condompoint.com/standards/national-regulators/|
|20|Nebuliser machine (no medicine)|Device|Machine only; nebuliser medicines stay Rx/separate|1|D|https://otoecom.com/india-product-licence-compliance-guide.php|
|21|Reusable hot & cold gel pack|Pain support|Gel pack; cited example drug-free, reusable|1|D/N|https://www.apollopharmacy.in/otc/my-dr-multipurpose-hot-cold-gel-pack-250g|
|22|Hot water bag|Pain support|Leave material to pack; scald warning|1|N|https://www.flipkart.com/7shield-dual-therapy-hot-cold-water-bag-1l-fast-pain-relief-injuries-muscle-both-pack/p/itm9b835497a9190?pid=HCPHN948TCGNSUUX&marketplace=FLIPKART&cmpid=content_appretar_MedicalSupplies|
|23|Elastic knee cap / knee support|Support|Elastic support; size required|1 pair|N|https://limbgenix.in/orthopedic-supports-and-braces.html|
|24|Elastic ankle support|Support|Compressive support; size required|1|N|https://limbgenix.in/orthopedic-supports-and-braces.html|
|25|Wrist support / brace|Support|Leave material to pack; size/side required|1|N|https://limbgenix.in/orthopedic-supports-and-braces.html|
|26|Sanitary napkins|Hygiene|Medical textile; cited source: IS 5405, ISI mark compulsory (verify current edition)|10|N|https://www.aaditech.co.in/bis-certification/textiles/|
|27|Panty liners|Hygiene|Cited under IS 5405:2025 in secondary source|20|N|https://www.standphillindia.in/blog/sanitary-pads-diapers-period-panties-isi-mark-check|
|28|Maternity pads|Hygiene|Cited under IS 5405:2025 in secondary source|10|N|https://www.standphillindia.in/blog/sanitary-pads-diapers-period-panties-isi-mark-check|
|29|Disposable baby diapers|Baby|Cited: IS 17509; size required. Adult diapers NOT verified here|20|N|https://www.aaditech.co.in/bis-certification/textiles/|
|30|Reusable sanitary pads|Hygiene|Cited: IS 17514|3|N|https://www.aaditech.co.in/bis-certification/textiles/|
|31|Sanitizing wipes|Hygiene|Leave active/% to pack|20 wipes|N|https://mkp.gem.gov.in/catalog_data/catalog_support_document/buyer_documents/165522/54/78/703/CatalogAttrs/SpecificationDocument/2024/11/19/specification_first_aid_kit_2024-11-19-11-38-11_de83e62679079f6c2b211967ff88b64d.pdf|
|32|Vicks VapoRub|Cold rub|Ayurvedic proprietary in cited listing; camphor, menthol (pudinah), eucalyptus/nilgiri oil, turpentine, ajowan, nutmeg. **No strengths** — listings conflict on eucalyptus %|25 ml| A|https://www.truemeds.in/otc/vicks-vaporub-50ml-10ml-extra-tm-oint1-001878|
|33|Vicks Inhaler Lavender|Nasal inhaler|Cited label text: each 0.5 ml, pudinah 25, nilgiri tel 25 (%w/w as printed), fragrances incl. camphor/lavender, light liquid paraffin base q.s. Verify carton|0.5 ml|A/U|https://blinkit.com/prn/vicks-vaporub-chest-rub-balm-relieve-cold-cough-blocked-nose-lavender-inhaler-for-blocked-nose-relief-combo/prid/1440784|
|34|Vicks Cough Drops Double Power|Lozenges|Menthol, camphor, eucalyptus oil named; no strengths verified; flavour variants exist|25 drops|A|https://pharmeasy.in/health-care/products/vicks-cough-drops-double-power-850-100-free-jar-of-950-no-s-4325784|
|35|Karvol Plus inhalation capsules|Steam inhalant|Per capsule: camphor 25 mg, chlorothymol 5 mg, eucalyptus oil/eucalyptol 125 mg, menthol 55 mg, terpineol 120 mg. Inhalation only, not to swallow|10 capsules|U|https://www.medkart.in/order-medicine/karvol-plus-capsule-15s|
|36|Zandu Balm|Balm|Maker page: menthol, eucalyptus oil, gaultheria oil, cinnamon oil, clove oil, camphor; no strengths on page|25 ml|A|https://zanducare.com/products/zandu-balm|
|37|Amrutanjan Aromatic Balm|Balm|Ayurvedic ingredients incl. pudina ka phool, karpoor, gandhapura tel, nilgiri tel; omit % (variants differ)|8 ml|A|https://www.truemeds.in/otc/amrutanjan-aromatic-balm-8-ml-tm-bage1-000080|
|38|Iodex Fast Relief Balm|Balm|Ayurvedic in cited listing: wintergreen oil, menthol, turpentine, eucalyptus, clove; omit %|16 g|A|https://www.apollopharmacy.in/otc/iodex-50g|
|39|Moov Pain Relief Specialist **Ointment** (Ayurvedic one only)|Balm/ointment|Cited: 100% Ayurvedic, no diclofenac/ibuprofen; wintergreen, pudina/mint, turpentine, nilgiri. **No strengths** — sources conflict on turpentine %. Exact SKU name is safety-critical, see traps|50 g|A|https://www.apollopharmacy.in/otc/moov-knee-joints-pain-relief-crm-50g|
|40|Dettol Antiseptic Liquid|Antiseptic|Chloroxylenol (PCMX) named. **Do not record a %** — cited retail page does not state one|125 ml|U|https://www.apollopharmacy.in/otc/dettol-antiseptic-liquid-60ml|
|41|Savlon Antiseptic Liquid|Antiseptic|Cetrimide + chlorhexidine gluconate named in cited comparison. **Do not record %** — not stated there|100 ml|U|https://www.apollopharmacy.in/otc/dettol-antiseptic-liquid-60ml|
|42|Nasoclear saline nasal spray|Nasal|Sodium chloride 0.65% w/v (preservative listings vary; verify pack). Plain saline, not a decongestant spray|20 ml|U|https://www.apollopharmacy.in/otc/nasoclear-drops-20ml|
|43|Eno Fruit Salt|Antacid|Sodium bicarbonate + citric acid + sodium carbonate. No India pack strengths verified (UK SmPC must not be copied)|100 g / sachets|U|https://www.researchgate.net/publication/293477724_A_comparison_of_the_effect_of_regular_EnoR_and_placebo_on_intragastric_pH|
|44|Digene chewable antacid tablets|Antacid|Dried aluminium hydroxide gel 300 mg + magnesium aluminium silicate hydrate 50 mg + magnesium hydroxide 25 mg + simethicone 25 mg|15 tablets|U|https://www.apollopharmacy.in/otc/digene-orange-tablet|
|45|Dabur Hajmola Regular|Digestive|Ayurvedic herbs/spices/edible salts; listings vary by variant, omit per-tablet amounts unless carton checked|120 tablets|A|https://pharmeasy.in/health-care/products/dabur-hajmola-tablets-regular-120-tablets-172060|
|46|Glucon-D plain glucose powder|Food/energy|Cited plain jar: 99.4% glucose, vitamin D2, calcium, phosphorus, FSSAI approved. Flavoured variants differ — do not merge. Not ORS, not for diabetic hypoglycaemia claims in app copy|500 g|F|https://pharmeasy.in/health-care/products/glucon-d-powder-500gm-jar-49031|
|47|WHO-formula ORS sachets (generic)|Rehydration|Per litre: sodium chloride 2.6 g, glucose anhydrous 13.5 g, potassium chloride 1.5 g, trisodium citrate dihydrate 2.9 g|5 sachets|U|https://www.sugarfreefinds.com/guides/ors-vs-electrolyte-drinks-powder-india|
|48|Alcohol-based hand sanitizer|Hygiene|Ethanol or isopropyl alcohol based; leave %/form to licensed pack. Caution: cited analysis says drug stock/sale licence position has been uncertain — pharmacy licence must cover it|200 ml|U|https://www.lexology.com/library/detail.aspx?g=b44ab4bf-f596-4747-84bc-ec93c28b9ee7|

### Uncertainty — do NOT seed as verified yet
- **Plain calamine lotion:** cited review says most Indian "calamine" is calamine+diphenhydramine+camphor (e.g. Caladryl 8%/1%/0.1% in that source), and describes plain pharmacopoeial calamine in a UK context. No Indian plain pack verified. Do not seed plain calamine, and do not call Caladryl plain calamine: https://www.trumachealthcare.net/calamine-lotion-brands-india/
- **Petroleum jelly:** a Supreme Court tax case treated white petroleum jelly IP as a drug/pharmaceutical preparation; no schedule/Rx evidence checked. Verify pack licence before seeding: https://indian-supreme-court-judgments.s3.ap-south-1.amazonaws.com/data/pdf/year=2008/english/2008_9_496_534_EN.pdf
- **Povidone-iodine 5% ointment:** composition verified, but retailer Rx flags conflict (one says prescription required). Existing catalog already has solution; get pharmacist/pack-label call before adding ointment: https://www.apollopharmacy.in/otc/betadine-cream-20g and https://www.kauverymeds.com/product/betadine-5-ointment-100279
- Adult diapers, wet wipes (baby), hydrogen peroxide, glycerin, lubricating eye drops, probiotics, multivitamins, laxatives: not adequately verified in this pass — omitted rather than guessed.
- Ready-to-drink "ORS": see traps. An electrolyte drink may be a food, but no specific licensed SKU was verified.

## 2. Traps — NOT no-Rx in this MVP

**The topical question — UNVERIFIED, do not present as settled law:** secondary summaries and an older Gazette snippet (G.S.R. 904(E), 2000) describe a Schedule H Note 2 exclusion for topical/external preparations, with eye/ear/nose antibiotics/steroids and (Note 4) topical steroids/hydroquinone brought back in. I did **not** confirm the current consolidated Notes 2/4, or how they apply to diclofenac diethylamine gel/spray, from a primary Drugs Rules source in this pass. Therefore no diclofenac topical, and no other plain topical below, is classified here as outside Schedule H, and none should be seeded no-Rx on that basis. Treat them as prescription-required in the MVP, classification unverified, until a registered pharmacist / drugs-law adviser checks the current Rules/Gazette and the physical pack label (Rx symbol and Schedule H caution, if printed, decide the SKU). Retailer disagreement is a flag of doubt, not proof either way.

- **Volini gel/spray — add Rx=true by policy, or leave out.** Composition consistently listed: diclofenac diethylamine 1.16% w/w + methyl salicylate 10% + menthol 5% + linseed oil 3%. Diclofenac sodium/potassium/acid is named in the Schedule H compilation checked; whether a diclofenac diethylamine topical is prescription-required under the current schedules/notes was **not confirmed from primary sources here**, and retailers disagree (one flags Prescription Required, others shelve it as OTC). Unverified = prescription-required in this MVP. https://www.apollopharmacy.in/otc/volini-spray-15gm , https://www.medkart.in/order-medicine/volini-pain-relief-spray-62-gm , https://drugscontrol.org/pdf/schedule_h.pdf
- **Moov — three different things, never seed "Moov spray" generically.** (a) Ointment: Ayurvedic, no diclofenac (item 39). (b) Moov Strong / Advance diclofenac spray: diclofenac diethylamine 1.16% etc. — same policy as Volini, Rx/leave out: https://Pharmeasy.in/health-care/products/moov-strong-diclofenac-pain-relief-spray---80g-3045336 (c) "Moov Pain Relief Specialist Active Spray": one listing gives an Ayurvedic oil formula, another gives diclofenac for a similarly named spray — **leave out until carton barcode/label checked**: https://pharmeasy.in/health-care/products/moov-pain-relief-specialist-active-spray-80gm-4078812 and https://www.pingmedoc.com/pharmacy/products/moov-pain-relief-specialist-active-spray-35-gm
- **Vicks:** VapoRub/inhaler/cough drops above are the supportable ones. Vicks cough *syrups* / cold combos were not verified and may contain scheduled actives — leave out; never extend VapoRub status to the whole brand.
- **Iodex:** not a trap on cited evidence (Ayurvedic balm, item 38), but methyl-salicylate/wintergreen warnings and exact variant still need pack check.
- **Cough/cold combos — Rx or leave out.** Benadryl Cough Formula: diphenhydramine = Schedule G in cited analysis; bromhexine/terbutaline/salbutamol combos: Schedule H there; chlorpheniramine/diphenhydramine are Schedule G antihistamines in the Rules summary. Paracetamol in a combo does not make it no-Rx. https://laafon.com/top-7-wet-cough-syrups-in-india/
- **Cetirizine, levocetirizine, loperamide — Schedule H named; Rx.** https://laafon.com/understanding-schedule-h-drugs-regulations-and-restrictions-in-india/
- **Decongestant nasal sprays (oxymetazoline named in Schedule H lists checked; xylometazoline not confirmed in this pass) — Rx/leave out.** Only plain saline above. https://pharmafranchisehelp.com/drug-cosmetic-act-rules-schedule-h-list-prescription-drugs/?amp=1
- **Eye/ear drops — Rx.** Cited list (secondary; eye/ear antibiotic/steroid coverage also described in the Notes summaries above, not primary-verified here): ciprofloxacin/ofloxacin/tobramycin/prednisolone Schedule H, moxifloxacin Schedule H1. Lubricating drops unverified, omitted. https://www.medyzen.in/medicine/for/eye-drops
- **Antifungal creams (clotrimazole etc.) — Rx/leave out, classification unverified.** Clotrimazole is named in the Schedule H list checked; I did not verify from primary sources whether a plain clotrimazole cream is prescription-required under the current notes. Steroid combos are a further risk. Not no-Rx here.
- **Betnovate / Betnovate-N — Rx.** Betamethasone is named in the Schedule H list checked, corticosteroids are a class entry there, and the cited product source labels it Schedule H / prescription-only; N variant adds neomycin. (Topical-steroid note text itself was not primary-verified here — the Rx call does not depend on it.) https://www.pingmedoc.com/pharmacy/products/betnovate-n-cream
- **Soframycin (framycetin 1%) and Neosporin skin products (polymyxin/bacitracin/neomycin; -H adds hydrocortisone) — policy Rx/leave out.** Antibiotics are a class entry in the Schedule H list checked; current topical classification not primary-verified here and retailer Rx flags conflict; Neosporin-H (steroid) and eye/ear versions are Rx. https://www.pingmedoc.com/pharmacy/medicine/soframycin-skin-cream-2/substitutes and https://www.swiftpharma.in/medical-supplies/catalogue?category=SKIN_CARE&rx=required&inStock=1&sort=price-desc&page=2
- **Boroline SX — leave out pending label.** Cited listing: boric acid 1% + zinc oxide 3.1%. No scheduled active proven, but boric-acid safety/licence class not verified; don't seed on a retailer OTC flag. https://www.truemeds.in/otc/boroline-sx-cream-100gm-with-bo-body-lotion-20ml-free-tm-coom1-006637
- **Burnol — leave out, formula conflict.** Listings variously give aminacrine+ cetrimide, chlorhexidine+cetrimide, and an Ayurvedic ingredient list. Carton decides. https://info.srikrishnavenipharma.in/ayurvedic/dr-morepen/burnol-cream/
- **ORS drinks vs WHO ORS:** FSSAI Oct/Nov 2025 orders, as reported, bar "ORS" on food/beverage labels and ordered removal of misleading drinks; genuine WHO-formula ORS is a drug. Never list an electrolyte/energy drink as ORS. https://indianexpress.com/article/health-wellness/fssai-remove-ors-labelled-beverages-from-markets-10377357/lite/
- **Zinc 20 mg for childhood diarrhoea — leave out of no-Rx seed.** WHO/UNICEF adjunct dosing is well sourced, but it is paediatric treatment dosing and Indian pack Rx status was not verified; pharmacist-led only. https://www.ncbi.nlm.nih.gov/pmc/articles/PMC3113371/
- Also not no-Rx by analogy: ibuprofen/combiflam, aspirin analgesic packs, PPIs, albendazole, acyclovir, inhalers, emergency contraception — already handled in MEDICINE_LIBRARY.md; do not re-add as OTC.

## 3. Ayurvedic juices in India — brief

- **Classification follows claims/intended use, not the word "juice".** Ayurvedic/Siddha/Unani *medicines* are licensed by state licensing authorities under Chapter IVA of the Drugs and Cosmetics Act, 1940 (manufacture only under licence; classical vs proprietary; Schedule T GMP in the cited summaries): https://zane.marketing/selling-ayurvedic-products-online-india/ and https://legalcorner.org/drugs-and-cosmetics-act-for-ayush/
- Juices sold as **food** (e.g. amla juice as food/health supplement, or Ayurveda Aahara under the 2022 regulations) sit under FSSAI instead; therapeutic drug claims push a product toward AYUSH drug licensing. Secondary, verify per SKU: https://velcolegalindia.com/blog/fssai-license-ayurvedic-herbal-food-india and https://www.humanpharmaciainc.com/ayurvedic-juice-manufacturers-in-india/
- **Prescription status:** many ASU products are sold over the counter in the cited summary, but that is practice, not a blanket legal OTC clearance, and Schedule E1 poisonous substances / label cautions exist. Seed a juice only with its actual AYUSH or FSSAI licence, label indications and warnings checked; otherwise leave juices out of the MVP catalog. https://oriz.in/blog/health/ayurveda-ayush-evidence-india/
- **No cure claims in app copy:** Schedule J diseases and the Drugs and Magic Remedies Act, 1954 restrict cure/treat advertising for listed diseases (diabetes, cancer etc. in cited summaries); Rule 170 ASU advertising status has been litigated — check current status before any marketing copy. Safe app copy = name, licence type, label directions only; no "controls sugar / detoxes liver / cures" claims, and never suggest stopping prescribed medicine.
- Practical risks to flag to a pharmacist: herb-drug interactions, pregnancy, sugar content in juices, heavy-metal/quality variability, and karela/jamun-type products marketed to diabetics.

## Bottom line for implementation
Add items 1–48 (47 optional) as `prescription_required=false`, schedule `none/device/ayurvedic/food` as appropriate (never H/H1/X, or the importer will reject), test prices only, blank manufacturer/barcode unless the real pack is in hand, and a source_note with the URL + "pharmacist verify pack/licence". Keep Volini/Moov diclofenac and antifungal/antibiotic creams prescription-required, with their topical classification recorded as unverified pending a pharmacist's check of the current Drugs Rules/Gazette and the pack label — that is the honest, defensible position for sir/viva. Do not tell sir the topical exclusion is settled law.

## Implemented 2026-12-11 (v8)
Items 1-48 above seeded as COM-001..COM-048, no-prescription (non-drug
essentials have no salt composition and never get same-salt alternatives;
Ayurvedic balms likewise). Volini spray/gel and Moov Strong diclofenac spray
seeded MED-103..105 prescription-required, topical classification unverified
as explained above. Everything in the traps/uncertainty lists was left out or
kept prescription-required. New SKUs are inserted into an existing database
on startup (INSERT OR IGNORE by SKU); existing rows, orders, users and barcode
mappings are never overwritten. See docs/ADDING_PRODUCTS.md for adding
Ayurvedic juices later with add_product.py.
