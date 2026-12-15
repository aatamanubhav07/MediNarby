"""Common no-prescription expansion + adding Ayurvedic products later."""
from __future__ import annotations
import tempfile, unittest
from pathlib import Path
from app import create_app
from app.auth import create_or_update_pharmacy
from app.db import connect, init_db
from add_product import add_one
from tests.test_flow import HEADERS, SHOP_A, SHOP_PW, signup_customer

class CommonOtcTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.db=Path(self.tmp.name)/"t.db"
        self.app=create_app({"database_path":self.db})
        conn=connect(self.db); create_or_update_pharmacy(conn,"alpha",SHOP_PW,"Owner",**SHOP_A); conn.close()
        self.c=self.app.test_client(); self.assertEqual(signup_customer(self.c).status_code,201)
        self.p={x["sku"]:x for x in self.c.get("/api/products?limit=500").get_json()["products"]}
    def tearDown(self): self.tmp.cleanup()
    def test_counts_traps_categories_search(self):
        self.assertEqual(len(self.p),196)
        self.assertEqual(sum(not x["prescription_required"] for x in self.p.values()),108)
        for sku in ("MED-103","MED-104","MED-105"): # diclofenac sprays/gel
            self.assertTrue(self.p[sku]["prescription_required"],sku)
        self.assertFalse(self.p["COM-039"]["prescription_required"]) # Moov Ayurvedic ointment
        cats=self.c.get("/api/products").get_json()["categories"]
        for cat in ("First Aid","Daily Essentials","Cold & Cough","Pain Relief","Health Devices"):
            self.assertIn(cat,cats)
        self.assertGreaterEqual(self.c.get("/api/products?q=Vicks").get_json()["total"],3)
        self.assertTrue(self.c.get("/api/products?category=First Aid").get_json()["products"])
    def test_essential_orderable_no_salt_nonsense(self):
        for sku in ("COM-001","COM-012","COM-039"):
            data=self.c.get(f"/api/products/{self.p[sku]['id']}/alternatives").get_json()
            self.assertEqual(data["alternatives"],[],sku)
        r=self.c.post("/api/orders",headers=HEADERS,json={
            "customer":{"name":"Test Customer","phone":"9876543210","address":"House 1, Rohtak","notes":"","lat":28.9,"lng":76.61},
            "items":[{"product_id":self.p["COM-001"]["id"],"quantity":1},
                     {"product_id":self.p["COM-032"]["id"],"quantity":1}]})
        self.assertIn(r.status_code,(200,201),r.get_json())
    def test_old_db_gets_new_items_once_and_keeps_edits(self):
        conn=connect(self.db)
        conn.execute("DELETE FROM products WHERE sku LIKE 'COM-%' OR sku IN ('MED-103','MED-104','MED-105')")
        conn.execute("UPDATE products SET price_paise=9999 WHERE sku='MED-001'"); conn.commit(); conn.close()
        init_db(self.db); init_db(self.db)
        conn=connect(self.db)
        self.assertEqual(conn.execute("SELECT COUNT(*) n FROM products WHERE active=1").fetchone()["n"],196)
        self.assertEqual(conn.execute("SELECT price_paise FROM products WHERE sku='MED-001'").fetchone()[0],9999)
        self.assertEqual(conn.execute("SELECT COUNT(*) n FROM (SELECT sku FROM products GROUP BY sku HAVING COUNT(*)>1)").fetchone()["n"],0)
        conn.close()
    def test_add_ayurvedic_juice_and_duplicate_refused(self):
        answers={"sku":"AYU-001","name":"Test Amla Juice","brand":"Test","manufacturer":"",
            "composition":"Amla:as per label","dosage_form":"juice","pack_size":"500 ml",
            "price_paise":"19900","price_type":"verified","category":"Ayurvedic",
            "schedule":"ayurvedic","prescription_required":"false","blocked":"false",
            "blocked_reason":"","source_note":"Test","barcodes":""}
        conn=connect(self.db)
        self.assertEqual(add_one(conn,answers)["inserted"],1)
        with self.assertRaises(ValueError): add_one(conn,answers)
        conn.close()
        found=self.c.get("/api/products?q=Amla").get_json()["products"]
        self.assertEqual(found[0]["category"],"Ayurvedic")
        self.assertEqual(self.c.get(f"/api/products/{found[0]['id']}/alternatives").get_json()["alternatives"],[])

if __name__=="__main__": unittest.main()
