"""Demo payment QR: honest demo only, no real money, order broadcast
only after simulated success. QR encodes harmless demo text, never a
payment URI or personal data."""

from __future__ import annotations

import io, json, re, shutil, sqlite3, sys, tempfile, unittest
from pathlib import Path
from PIL import Image
from app import create_app
from app.auth import create_or_update_pharmacy, create_or_update_user
from app.db import connect
from app.qrcodegen import QrCode
from tests.test_flow import HEADERS, SHOP_A, SHOP_B, SHOP_PW, RIDER_PW, signup_customer
from tests.test_all_features import prescription_image

class Demo(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.db=Path(self.tmp.name)/"t.db"
        self.app=create_app({"database_path":self.db})
        c=connect(self.db)
        create_or_update_pharmacy(c,"alpha",SHOP_PW,"Alpha Owner",**SHOP_A)
        create_or_update_pharmacy(c,"beta",SHOP_PW,"Beta Owner",**SHOP_B)
        create_or_update_user(c,"rider",RIDER_PW,"rider","Test Rider"); c.close()
        self.cust=self.app.test_client(); self.alpha=self.app.test_client()
        assert signup_customer(self.cust).status_code==201
        assert self.alpha.post("/api/auth/login",headers=HEADERS,json={"username":"alpha","password":SHOP_PW,"role":"pharmacy"}).status_code==200
        self.p={p["sku"]:p for p in self.cust.get("/api/products?limit=500").get_json()["products"]}
    def tearDown(self): self.tmp.cleanup()
    def payload(self, sku="MED-001", qty=2, **x):
        d={"customer":{"name":"Test Customer","phone":"9876543210","address":"House 1, Model Town, Rohtak","notes":"","lat":28.90,"lng":76.61},
           "items":[{"product_id":self.p[sku]["id"],"quantity":qty}]}; d.update(x); return d
    def demo(self, **x):
        r=self.cust.post("/api/orders",headers=HEADERS,json=self.payload(payment_method="demo_upi_qr",**x))
        self.assertEqual(r.status_code,200,r.get_json()); return r.get_json()["demo_payment"]
    def sql(self,q,*a):
        c=connect(self.db); r=c.execute(q,a).fetchall(); c.commit(); c.close(); return r
    def act(self,tok,action,client=None):
        return (client or self.cust).post(f"/api/demo-payments/{tok}/{action}",headers=HEADERS)

    def test_main_flow(self):
        self.assertEqual(self.cust.post("/api/orders",headers=HEADERS,json=self.payload(payment_method="upi")).status_code,400)
        d=self.demo(total_paise=1, amount_paise=1, delivery_fee_paise=999999)
        self.assertEqual(set(d),{"token","reference","amount_paise","qr_text","qr_svg","expires_at","status","label"})
        self.assertRegex(d["reference"],r"^DEMO-[A-Z0-9]{6}$"); self.assertEqual(d["status"],"pending")
        self.assertEqual(d["label"],"Demo payment - no real money will be charged")
        self.assertEqual(d["amount_paise"],4000)  # 2xRs20, first-order free delivery
        for bad in ("upi://","Test Customer","9876543210","Model Town","@"):
            self.assertNotIn(bad,d["qr_text"])
        self.assertIn("Rs. 40.00",d["qr_text"]); self.assertIn(d["reference"],d["qr_text"])
        # SVG modules exactly match the Nayuki encoder grid for qr_text
        qr=QrCode.encode_text(d["qr_text"],QrCode.Ecc.MEDIUM)
        cells={(int(x)-4,int(y)-4) for x,y in re.findall(r"M(\d+),(\d+)h1v1h-1z",d["qr_svg"])}
        self.assertEqual(cells,{(x,y) for y in range(qr.get_size()) for x in range(qr.get_size()) if qr.get_module(x,y)})
        self.assertEqual(self.sql("SELECT COUNT(*) n FROM orders")[0]["n"],0)
        self.assertEqual(self.alpha.get("/api/pharmacy/orders").get_json()["orders"],[])
        self.assertNotEqual(self.sql("SELECT token_hash FROM demo_payment_attempts")[0]["token_hash"],d["token"])
        # walls
        other=self.app.test_client(); assert signup_customer(other,mobile="9876543211").status_code==201
        self.assertEqual(self.act(d["token"],"success",other).status_code,404)
        self.assertEqual(self.act(d["token"],"success",self.alpha).status_code,403)
        self.assertEqual(self.act(d["token"],"success",self.app.test_client()).status_code,401)
        # fail -> no order, first-order not burned; success refused; retry fresh
        f=self.act(d["token"],"fail"); self.assertEqual(f.get_json()["demo_payment"]["status"],"failed")
        self.assertEqual(self.sql("SELECT COUNT(*) n FROM orders")[0]["n"],0)
        self.assertEqual(self.act(d["token"],"success").status_code,409)
        r=self.act(d["token"],"retry").get_json()["demo_payment"]
        self.assertEqual((r["status"],r["amount_paise"],r["token"]),("pending",4000,d["token"]))
        self.assertNotEqual(r["reference"],d["reference"])
        s=self.act(d["token"],"success"); self.assertEqual(s.status_code,201,s.get_json())
        o=s.get_json()["order"]
        self.assertEqual((o["payment_method"],o["payment_status"],o["demo_payment_reference"],o["total_paise"],o["delivery_fee_paise"]),
                         ("demo_upi_qr","demo_paid",r["reference"],4000,0))
        self.assertIn("Demo payment completed (no real money)",o["payment_note"])
        self.assertIn("Demo payment - no real money will be charged",o["payment_note"])
        self.assertTrue(s.get_json()["tracking_url"].startswith("/track/"))
        self.assertEqual(len(self.alpha.get("/api/pharmacy/orders").get_json()["orders"]),1)
        dup=self.act(d["token"],"success"); self.assertEqual(dup.status_code,200)
        self.assertEqual(dup.get_json()["order"]["id"],o["id"])
        self.assertEqual(dup.get_json()["tracking_url"],f"/orders/{o['id']}")
        self.assertEqual(self.sql("SELECT COUNT(*) n FROM orders")[0]["n"],1)
        self.assertEqual(self.act(d["token"],"retry").status_code,409)
        # every closed outcome wording
        for st in ("CANCELLED","TIMED_OUT","UNAVAILABLE","DELIVERY_FAILED","PRESCRIPTION_REJECTED"):
            self.sql("UPDATE orders SET status=?,cancelled_by='customer' WHERE id=?",st,o["id"])
            msg=self.cust.get(f"/api/customer/orders/{o['id']}").get_json()["order"]["outcome"]["message"]
            self.assertIn("demo payment",msg.lower(),st); self.assertIn("no real refund is needed",msg,st)
            self.assertNotIn("pay on delivery",msg.lower(),st); self.assertNotIn("payment is only",msg.lower(),st)

    def test_expiry_cod_amount_change(self):
        d=self.demo()
        self.sql("UPDATE demo_payment_attempts SET expires_at='2000-01-01T00:00:00+00:00'")
        e=self.act(d["token"],"success"); self.assertEqual(e.status_code,409)
        self.assertEqual(e.get_json()["code"],"demo_payment_expired")
        r=self.act(d["token"],"retry").get_json()["demo_payment"]; self.assertEqual(r["status"],"pending")
        # burn first-order with a COD order -> amount changes by Rs20
        cod=self.cust.post("/api/orders",headers=HEADERS,json=self.payload())
        self.assertEqual(cod.status_code,201); co=cod.get_json()["order"]
        self.assertEqual((co["payment_method"],co["payment_status"],co["demo_payment_reference"]),("pay_on_delivery","pay_on_delivery",None))
        self.assertEqual(co["payment_note"],"Pay on delivery - nothing is charged online.")
        m=self.act(d["token"],"success"); self.assertEqual(m.status_code,409)
        self.assertEqual(m.get_json()["code"],"demo_payment_amount_changed")
        r2=self.act(d["token"],"retry").get_json()["demo_payment"]; self.assertEqual(r2["amount_paise"],6000)
        # fail then COD from attempt, idempotent
        self.act(d["token"],"fail")
        c=self.act(d["token"],"pay-on-delivery"); self.assertEqual(c.status_code,201,c.get_json())
        self.assertEqual(c.get_json()["order"]["payment_method"],"pay_on_delivery")
        self.assertEqual(c.get_json()["order"]["total_paise"],6000)
        dup=self.act(d["token"],"pay-on-delivery"); self.assertEqual(dup.status_code,200)
        self.assertEqual(dup.get_json()["order"]["id"],c.get_json()["order"]["id"])
        self.assertEqual(self.sql("SELECT COUNT(*) n FROM orders")[0]["n"],2)

    def test_rx_gate_and_success(self):
        blank=io.BytesIO(); Image.new("RGB",(1000,800),"white").save(blank,"JPEG")
        pay=self.payload(sku="MED-024",qty=1,payment_method="demo_upi_qr",patient_name="Test Customer",prescription_consent=True)
        r=self.cust.post("/api/orders",headers=HEADERS,data={"order":json.dumps(pay),
            "prescription":(io.BytesIO(blank.getvalue()),"rx.jpg")},content_type="multipart/form-data")
        self.assertEqual(r.status_code,422,r.get_json())
        self.assertEqual(self.sql("SELECT COUNT(*) n FROM demo_payment_attempts")[0]["n"],0)
        self.assertEqual(self.sql("SELECT COUNT(*) n FROM orders")[0]["n"],0)
        r=self.cust.post("/api/orders",headers=HEADERS,data={"order":json.dumps(pay),
            "prescription":(io.BytesIO(prescription_image(7)),"rx.jpg")},content_type="multipart/form-data")
        self.assertEqual(r.status_code,200,r.get_json()); d=r.get_json()["demo_payment"]
        self.assertEqual(self.alpha.get("/api/pharmacy/orders").get_json()["orders"],[])
        s=self.act(d["token"],"success"); self.assertEqual(s.status_code,201,s.get_json())
        self.assertTrue(s.get_json()["order"]["requires_prescription"])
        self.assertEqual(self.sql("SELECT COUNT(*) n FROM prescriptions")[0]["n"],1)

    def test_bad_address_no_attempt(self):
        p=self.payload(payment_method="demo_upi_qr"); p["customer"]["address"]="x"
        self.assertEqual(self.cust.post("/api/orders",headers=HEADERS,json=p).status_code,400)
        self.assertEqual(self.sql("SELECT COUNT(*) n FROM demo_payment_attempts")[0]["n"],0)

if __name__=="__main__": unittest.main(verbosity=2)
