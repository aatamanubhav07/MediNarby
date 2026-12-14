# MediNearby ko PythonAnywhere par live karna — step by step

Bhai, bas is guide ko upar se neeche follow kar. Koi code change nahi karna hai.
Dashboard ke exact button names thode alag ho sakte hain, lekin matlab same rahega.

**Sabse important rule: apna koi bhi password chat mein, code mein ya
screenshot mein kabhi mat bhej.** Password sirf PythonAnywhere ki screen par
khud type karna hai.

---

## Step 1 — Free account banao

1. <https://www.pythonanywhere.com> kholo aur free / Beginner account banao.
2. **Username soch ke choose kar** — wahi tumhari website ka address banega:
   `https://USERNAME.pythonanywhere.com`
   Example: username `medinearby` mila to site hogi
   `https://medinearby.pythonanywhere.com`. Baad mein username badalna aasan
   nahi hota, isliye pehli baar mein sahi rakho.
3. Email verify karke login kar lo.

## Step 2 — Code upload karo (GitHub ke bina, sabse aasan)

1. PythonAnywhere mein **Files** tab kholo. Tum apne home folder mein hoge.
2. **Upload a file** se `MediNearby_All_Features_PythonAnywhere.zip` upload karo.
3. **Consoles** tab → **Bash** console kholo aur ye chalao:

```bash
cd ~
unzip -o MediNearby_All_Features_PythonAnywhere.zip
ls ~/medinearby-mvp
```

Last command mein `app`, `README.md`, `run.py`,
`pythonanywhere_wsgi.py` dikhne chahiye. Folder ka naam exactly
**`medinearby-mvp`** rehna chahiye — rename mat karna, WSGI file isi naam ko
dhoondhti hai.

> Git option (optional): agar code private GitHub repo mein hai to ZIP ki
> jagah Bash mein `git clone <repo-url> ~/medinearby-mvp` bhi chalega.
> Repo private hi rakhna, aur `.env` / database kabhi commit mat karna
> (`.gitignore` already rokta hai).

## Step 3 — Virtualenv banao aur Flask + Pillow + requests install karo

Usi Bash console mein:

```bash
mkvirtualenv --python=/usr/bin/python3.13 medinearby-venv
pip install -r ~/medinearby-mvp/requirements.txt
```

Prompt ke aage `(medinearby-venv)` aa jana chahiye.

Agar `python3.13` na mile to jo sabse naya Python 3.11 ya usse upar mile wo
use kar — bas **Step 5 mein Web tab par bhi wahi same version** choose karna.
Virtualenv aur web app ka Python version same hona zaroori hai.

Baad mein kabhi Bash dobara kholo to pehle ye chalana:

```bash
workon medinearby-venv
```

## Step 4 — `.env` settings (production)

```bash
cd ~/medinearby-mvp
cp .env.example .env
```

Phir **Files** tab mein `medinearby-mvp/.env` khol ke:

- Pharmacies yahan set NAHI hoti — har shop Step 7 mein
  `setup_users.py` se add hoti hai.
- Delivery rules pehle se set hain: `DELIVERY_FEE_PAISE=2000` (Rs. 20),
  `FREE_DELIVERY_THRESHOLD_PAISE=20000` (Rs. 200 ya usse zyada ki dawa par
  FREE), aur customer ke first order par bhi FREE. Badalna ho to yahi
  numbers badalna.
- `COOKIE_SECURE=true` kar do. (WSGI file PythonAnywhere par ye khud bhi
  true kar deti hai, ye sirf double safety hai.)
- `HOST` aur `PORT` PythonAnywhere par use nahi hote, chhod do.
- **`.env` mein koi password mat likhna.** Pharmacy/rider passwords Step 7
  mein alag se bante hain, sirf hash database mein jata hai.
- **Prescription scanner key (optional):** bina key ke bhi site chalegi —
  local image checks + pharmacist manual verification, aur site saaf likhegi
  AI off hai. AI extraction chahiye to Google AI Studio se apni key banao aur
  `.env` mein `GEMINI_API_KEY=` ke aage **khud** paste karo (chat/code/screenshot
  mein kabhi mat bhejna), `GEMINI_MODEL` wahi rakho jo AI Studio mein current
  dikhe. **Warning:** Gemini free/unpaid tier submitted content use/human-review
  kar sakta hai — free tier par sirf khud banayi TEST prescriptions. Real patient
  ke liye billing-enabled project + consent + DPDP review (docs/SCANNER.md).
  `PRESCRIPTION_MAX_AGE_DAYS=180` hamari policy hai, law nahi.
- Medicine library seed (102 items, test prices) pehle start par khud ban
  jayegi. Licensed library baad mein: `python import_catalog.py my.csv`
  (docs/MEDICINE_LIBRARY.md). Purani delivery-version database ho to migration
  khud ho jayega; purane 12 test items orderable nahi rahenge.

## Step 5 — Web app banao

1. **Web** tab → **Add a new web app**.
2. **Manual configuration** choose karo (Flask quickstart NAHI — hamara code
   ready-made hai).
3. Python version wahi choose karo jo virtualenv mein use kiya tha
   (Step 3 mein 3.13).
4. Web tab par ye fields bharo (`USERNAME` ki jagah apna username):
   - **Virtualenv:** `medinearby-venv`
     (Enter dabane par ye khud `/home/USERNAME/.virtualenvs/medinearby-venv`
     ban jayega)
   - **Source code:** `/home/USERNAME/medinearby-mvp`
   - **Working directory:** `/home/USERNAME/medinearby-mvp`
5. **Static files mein kuch add mat karna.** Flask khud CSS/JS serve karta
   hai, is app ke liye wahi kaafi hai.

## Step 6 — WSGI file (sabse important step)

1. Web tab ke upar **WSGI configuration file** ka link hoga, us par click karo.
2. Us file ka **poora purana content delete** kar do.
3. **Files** tab se `medinearby-mvp/pythonanywhere_wsgi.py` kholo, uska
   **poora content copy** karke WSGI file mein paste kar do.
4. **Kuch edit mat karna** — username aur path file khud dhoondh leti hai.
5. Save kar do.

## Step 7 — Pharmacies aur riders add karo

Bash console mein:

```bash
workon medinearby-venv
cd ~/medinearby-mvp
python setup_users.py
```

Ek chhota menu khulega: **1) Add a pharmacy, 2) Add a rider,
3) List accounts, 4) Reset a customer password, 5) Done.** Jitni pharmacies aur riders chahiye, ek-ek
karke add kar do.

- **Pharmacy** ke liye: shop ka naam, address, shop coordinates, owner ka
  naam, login username aur password. Coordinates ke liye Google Maps mein
  shop par long-press (phone) ya right-click (computer) karo, jo numbers
  dikhein wahi copy kar do — jaise `28.8955, 76.6066`.
- **Rider** ke liye: naam, username, password.
- Password type karte time screen par dikhega nahi — ye normal hai. Har
  account ka **alag, strong password** rakho (kam se kam 8 characters), aur
  kahin safe jagah note kar lo. Password bhool jao ya shop ki details
  badalni hon to yahi command dobara chala ke wahi username de do.
- **Kam se kam ek pharmacy zaroor add karna** — bina pharmacy ke customer
  order hi nahi kar payega (site saaf message dikhayegi).

Stock/inventory kahin nahi dalna hai — app mein medicine library (naam, salt,
prescription rule, test price) hai. Order aane par har pharmacy owner khud
batata hai dawa available hai ya nahi.

## Step 8 — HTTPS on karo aur Reload

1. **Web** tab par **Force HTTPS** wala slider/option **on** karo.
   `USERNAME.pythonanywhere.com` par HTTPS certificate PythonAnywhere khud
   deta hai. GPS location browser sirf HTTPS par deta hai, isliye ye zaroori hai.
2. Upar **Reload** button dabao.
3. `https://USERNAME.pythonanywhere.com` kholo — pehle **customer login
   screen** aayegi (login ke bina app nahi khulta); account banao, phir customer page
   aana chahiye.
4. `https://USERNAME.pythonanywhere.com/api/health` bhi check kar lo.

## Step 9 — Real test (2 pharmacies ke saath best rahega)

1. **Pharmacy A aur B** (alag phones ya alag browser windows): `/pharmacy`
   par login karo aur dono par **Enable order alerts** dabao. Browser sound
   tab tak block karta hai jab tak ek baar tap na karo, isliye ye step
   zaroori hai. **Page khula rakhna** — website band phone ko nahi baja
   sakti, uske liye baad mein app / web-push lagega.
2. **Customer phone:** site kholo — pehle account banao (naam + mobile +
   password; login ke bina app nahi khulega, aur customer ko pharmacy/rider
   ka koi link ya hint nahi dikhega — wo private links sirf tum dete ho).
   Phir items add karo, address bharo.
   Delivery charge dekho — first order par **FREE** likha aana chahiye.
   Map par pin lagao, order place karo. Tracking page khula rakho.
3. **Dono pharmacy screens full-screen bajni chahiye** — "Medicine
   available?" A par **Do Not Accept** dabao (sirf wahan se hatega),
   B par **Accept** dabao.
4. **Rider phone:** `/rider` par login karo. Order pehle se wahan hoga —
   pickup shop B, drop customer. Koi alag "ready" step nahi hai.
   **Accept delivery**, **location permission Allow** karo, thoda chalo —
   customer ke map par rider pin move hona chahiye. Phir **Picked up** →
   **Mark delivered**.
5. Customer page par har status bina refresh kiye badalna chahiye. Usi account
   se dusra chhota order karo to delivery **Rs. 20** dikhegi; Rs. 200 ya
   usse zyada ki dawa par phir **FREE**.

6. **Prescription test:** customer par **Cetzine** search karke add karo —
   **📋 Prescription Option ( Scheduled Meds)** mein prescription photo +
   consent maanga jayega. Khud banayi saaf TEST photo use karo (real patient ki
   nahi, khaaskar free AI tier par). Order dono pharmacies ko jayega lekin image
   kisi ko nahi dikhegi; jo shop **Accept** karegi sirf usi ko image dikhegi, aur
   **Verify prescription** dabane ke baad hi rider ko order milega. Reject karke
   bhi dekho — order band ho jayega, doosri shop ko dobara nahi jayega.
   **Same salt options** (Combiflam / Telma-AM) aur phone par
   *Add to Home screen* (PWA) bhi try karo.

Ye ho gaya to MVP sach mein live hai.

---

## Common errors

- **`ModuleNotFoundError: No module named 'flask'`** — Virtualenv set nahi
  hua ya galat hai. Step 3 dobara karo, phir Web tab par Virtualenv
  `medinearby-venv` check karke Reload karo.
- **`ModuleNotFoundError: No module named 'app'` / project folder not found**
  — Folder ka naam ya jagah galat hai. Bash mein `ls ~/medinearby-mvp/app`
  chalao; folder exactly `~/medinearby-mvp` hona chahiye, uske andar ek aur
  `medinearby-mvp` nahi.
- **502 / 504 error** — Aksar WSGI file galat paste hui hoti hai. Web tab ke
  **error log** link se last error padho, WSGI file Step 6 se dobara poori
  paste karo, Reload karo. `app.run()` kahin add mat karna.
- **Database permission / `unable to open database file`** — Database project
  folder mein banti hai. Bash mein `cd ~/medinearby-mvp && python setup_users.py`
  chala ke dekho; folder tumhare home mein hi hona chahiye.
- **Login ho raha hai lekin turant logout** — Site `https://` se kholo aur
  Force HTTPS on rakho; secure cookie HTTP par kaam nahi karti.
- **GPS / rider pin nahi aa raha** — Site HTTPS par honi chahiye, rider phone
  mein location permission **Allow** honi chahiye, aur rider page khula
  rehna chahiye. Permission deny ho jaye to browser settings se site ki
  location permission reset karo. Status phir bhi live update hote rahenge.
- **Pharmacy par order ki ghanti nahi baji** — Pharmacy page khula hona
  chahiye, ek baar **Enable order alerts** tap kiya hona chahiye, aur phone
  ka volume on hona chahiye. Vibration browser par depend karta hai.
  Order full-screen phir bhi dikhega. Band phone par alert website se nahi
  ja sakta — wo future app / web-push ka kaam hai.
- **Customer order nahi kar pa raha / "No pharmacy is linked"** — Abhi ek bhi
  pharmacy add nahi hui. Step 7 se `python setup_users.py` chala ke kam se
  kam ek shop add karo.
- **Code change ke baad purani site dikh rahi hai** — Har code change ke baad
  Web tab par **Reload** dabana padta hai.

## Free account ki sach baat (limits)

PythonAnywhere ki official list ke hisab se free account mein 1 web app,
1 web worker, 512 MiB disk, limited CPU seconds aur **1 month expiry** hoti
hai. Matlab:

- Har mahine Web tab par ja kar site ko **extend/renew** karna padega
  (expiry date wahi dikhti hai; button ka naam thoda alag ho sakta hai),
  warna site band ho jayegi. Calendar reminder laga lo.
- Ye testing aur pehle pilot ke liye theek hai, heavy traffic ke liye nahi.
  Dashboards har 3 second mein update hote hain, isliye bina kaam ke bahut
  saari tabs khuli mat chhodo.
- **512 MiB disk** mein code + venv + database + prescription photos sab aata
  hai — photos jaldi bhar dengi (8 MB max per photo rakha hai), purani test
  photos `private_uploads/` se saaf karte rehna. **1 worker** matlab ek time par
  ek request: Gemini AI call (kuch seconds) ke dauraan sabki polling rukegi.
  CPU seconds bhi limited hain. Free outbound sirf allowlist proxy se hai —
  research (2026-12-11) mein `.googleapis.com` allowlist par tha, apne region ki
  list account mein confirm kar lena; allowlist se bahar ki site 403 degi.
- Custom domain (jaise `medinearby.in`) free par nahi milega.
- Real pharmacy, real orders aur paise aane par paid hosting + Postgres par
  shift karenge. Tab tak seed library aur test prices hi hain — real dawa
  bechne se pehle pharmacist se classification/prices verify, pharmacy licence,
  aur Haryana drugs controller se H1 delivery + app prescription upload confirm
  karna hoga (docs/SCANNER.md), aur shops ko catalog price par accept karna
  agree bhi karna hoga.

Official help: <https://help.pythonanywhere.com/pages/Flask> aur
<https://help.pythonanywhere.com/pages/FreeAccountsFeatures>
