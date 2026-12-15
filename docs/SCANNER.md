# Prescription scanner — design, limits, privacy

**No scanner is 100%.** A print-then-photograph or metadata-stripped AI image
can defeat every automated check. MediNearby's scanner is therefore a strict
*gate that can reject*, plus a human: **only the accepting pharmacist approves
a prescription**, personally, before a rider is called.

## Flow

1. Any prescription-required item in the cart → prescription photo + consent
   are required (no-prescription carts stay fast, no upload).
2. Local checks (always, no key) → optional Gemini AI extraction (only if
   `GEMINI_API_KEY` is set) → plain-code rules. Failure = order not placed,
   with the reasons shown.
3. The order is broadcast: pharmacies see medicines + scanner verdict, **not**
   the image. First accept wins, as always.
4. The accepting pharmacy alone can view the image (authenticated,
   audit-logged) and must **Verify** before the order reaches riders.
   Pharmacist rejection ends the order as `PRESCRIPTION_REJECTED` — it is
   **never rebroadcast** to other shops. Riders never receive the image, a URL
   or the verdict.
5. Images live outside `static/` with random names and no public URL.

Without an API key: local checks + pharmacist manual verification, and the UI
says AI extraction is OFF. AI results are never faked. With a key configured
but the service unreachable, the order is refused with "try again" rather than
silently downgrading.

## Local checks and risk table

Hard rejects (any one): corrupt/undecodable, wrong type (JPEG/PNG/WebP only),
over 8 MB, too small, decompression bomb, blank/very blurred, exact SHA-256
reuse, dHash near-duplicate (≤4 of 64 bits) of an earlier order's prescription,
C2PA `trainedAlgorithmicMedia` / `compositeWithTrainedAlgorithmicMedia`
(JPEG APP11/JUMBF, PNG `caBX`, WebP C2PA — parsed containers, not byte search),
PNG generator chunks (Stable Diffusion `parameters`, ComfyUI `prompt`/`workflow`,
InvokeAI, Fooocus, NovelAI...), AI-generator metadata tags.

Weighted signals, rejected at **60+**:

| Signal | Points | Note |
|---|---:|---|
| Camera make/model EXIF | −10 | Good sign, still forgeable |
| No camera metadata | +15 | Also common after forwarding |
| Exact phone/monitor screen size, no camera | +25 | Screenshot heuristic |
| PNG without camera data | +10 | Cameras rarely produce PNG |
| Editing software (Photoshop/Gimp/Canva...) | +35 | Editing ≠ forgery, so not hard |
| C2PA present, no AI source type | +10 | Signature not validated; cameras sign too |
| Future photo date | +30 | |
| Very low image detail | +15 | |
| Soft focus | +20 | Edge-detail measure |
| ELA-style uneven JPEG re-compression | +10 | Weak lead only: text edges run hot, one-save AI images look uniform |

SynthID is **not** locally detectable in any supported way, so no fake
"SynthID detector" is shipped. dHash can be evaded by crops/rotation and
similar letterheads can look close — the threshold is deliberately tight (4/64).

## AI vision (Gemini REST)

`GEMINI_API_KEY` + `GEMINI_MODEL` (default `gemini-3.8-flash` — re-verify the
current model in AI Studio) from the environment only; key in a header, never
in code/JS/git/URL. The image is downscaled to 1600 px JPEG (EXIF stripped),
sent with a JSON schema, temperature 0, 35 s timeout (`requests` respects the
proxy environment PythonAnywhere needs; `.googleapis.com` was on its free
allowlist when researched, 2026-12-11). Image text is treated as data, never
instructions. On PythonAnywhere's **single free worker** this synchronous call
briefly blocks everyone else's polling — acceptable for a pilot, not scale.

Extracted: doctor, registration number, patient, date, medicines with
strength/dosage/quantity, signature-or-stamp, repeat instruction, serious
inconsistencies. Plain-code strict rejects: unreadable, missing doctor /
registration / patient / date / signature-or-stamp, future date, older than
`PRESCRIPTION_MAX_AGE_DAYS` (default 180 — **MediNearby policy, not law**: Rule
65 has no universal prescription expiry; dispensing is once unless the doctor
wrote repeats/intervals), patient mismatch, an ordered prescription medicine
not on the prescription (matched by brand, all salts, or an exact-composition
catalog equivalent), serious inconsistencies.

Doctor verification: there is **no supported public doctor API**. The pharmacy
screen shows the registration number and links the official
[NMC Indian Medical Register](https://nmc.org.in/indian-medical-register) for a
manual check (number + state council; absence is not proof of forgery, and a
real number does not prove a prescription is genuine).

## Privacy and retention

Prescriptions are sensitive health data. **Gemini's unpaid tier may use
submitted content to improve Google products and may involve human review —
use synthetic/test prescriptions only on the free tier.** Real patients need a
billing-enabled (paid-terms) project or another suitable provider, explicit
consent (the checkout checkbox is a start, not legal advice), and a DPDP Act
2023 review. Define retention before launch: licensed pharmacies have Rule 65
record duties (prescription register; Schedule H1 separate register, 3 years),
while the app should keep images no longer than needed — deleting old files in
`private_uploads/prescriptions/` is currently a manual owner task, and hashes
should be kept for reuse detection. Confirm the exact workflow with a
pharmacist/lawyer and the Haryana drugs controller (H1/X delivery, in-app
upload vs "physically or by email", revenue-district limits — research below).

Scheduled meds are a reminder/request only. Nothing is auto-dispensed; each
repeat needs a valid prescription or the doctor's written repeat instruction
(Rule 65(11)) and a pharmacist check.

---

# Research appendix (2026-12-11, sources and unverified items)


**Accessed / researched: 2026-12-11.** Web research only; nothing was deployed, no account/key created, and no API was called. This is engineering research, **not legal advice**. Items marked **UNVERIFIED** must be re-checked in the actual account/region before relying on them.

## Executive verdict

- **PythonAnywhere free can call Gemini/OpenAI/Groq/Anthropic** — they are on the free-account allowlist — but only through its HTTP proxy, with 1 web worker and 512 MiB disk. Fine for a pilot/demo; painful for real concurrent orders + stored prescription images.
- **Recommended vision provider: Google Gemini API, `gemini-3.8-flash`, plain REST** (below). Critical caveat: its *unpaid* tier may use submitted content to improve Google products and Google says not to submit sensitive/personal information — so free tier = synthetic/test prescriptions only; real patient prescriptions need a billing-enabled (paid-terms) project or another contractually suitable provider.
- **India has no universal prescription expiry period** in Rule 65; dispensing is once unless the prescriber stated repeats/intervals. Any app "validity window" is a pharmacy policy, not a statute.
- **No supported public doctor-verification API for this use case.** Use the NMC Indian Medical Register manually; ABDM HPR M4 is an accredited registration integration, not anonymous lookup.
- Local AI-image checks can catch *unstripped originals* (C2PA, generator metadata) and re-use (hashes). They cannot prove a print-and-photograph or stripped image is genuine. Pharmacist approval remains the gate.

---

## 1. PythonAnywhere free account (2026)

### Outbound internet / allowlist / proxy

Official help: free accounts' internet access goes via a proxy "allowlist"; paid accounts don't have this limitation. The proxy is an HTTP proxy at `proxy.server:3128`; `requests` recognises the supplied setting with nothing special, other libraries may need explicit configuration, and some (e.g. httplib2-based on Python 3) don't work through it at all. A non-allowlisted site gives the **403 Forbidden** error that page is named for; a library ignoring the proxy typically gets `[Errno 111] Connection refused`.
- https://help.pythonanywhere.com/pages/403ForbiddenError/

Proxy env in practice: PythonAnywhere sets `http_proxy` / `https_proxy` in the environment (its Twilio help page reads `os.environ['http_proxy']` and `os.environ['https_proxy']`). **Do not hard-code `proxy.server:3128`**; let `requests` pick up env, or if using stdlib `urllib`, ensure `ProxyHandler` from env is used (default opener does read env proxies, but test it on the actual account — **UNVERIFIED for urllib on current PA image**). Simplest robust choice: `requests`.
- https://help.pythonanywhere.com/pages/TwilioBehindTheProxy/

Allowlist checked directly 2026-12-11 (EU list; re-check the list for the region the account is actually created in — US/EU lists may differ in detail):
- https://eu.pythonanywhere.com/whitelist/

Relevant entries found on that page:

| Provider host | Allowlisted? | Entry seen |
|---|---|---|
| `generativelanguage.googleapis.com` (Gemini) | Yes, via wildcard | `.googleapis.com` |
| `api.openai.com` | Yes | `api.openai.com` (also `.openai.azure.com`) |
| `api.groq.com` | Yes | `api.groq.com` |
| `api.anthropic.com` | Yes | `api.anthropic.com` |

A secondary 2026 summary of the US whitelist (read 2026-11-29 by that site) lists the same hosts: https://agentdeals.dev/vendor/pythonanywhere — treat the official list for your region as authoritative.

If a provider/host is **not** allowlisted: the proxy returns 403 and the call never reaches the provider (this also bites redirect/CDN hosts, e.g. an API returning a file URL on another domain). Options, in order: (1) request an allowlist addition for a public API — https://help.pythonanywhere.com/pages/RequestingWhitelistAdditions/ ; (2) switch to an allowlisted provider; (3) paid PythonAnywhere account (unrestricted outbound); (4) move the scanner/hosting elsewhere. Raw sockets / non-HTTP(S) ports are not a free-account route.

### Limits that matter for MediNearby

Consistent 2026 reporting from PythonAnywhere's pricing/help pages (checked by those sources Nov–Dec 2026): **Beginner $0 — 1 web app at `your-username.pythonanywhere.com`, 1 web worker, 512 MiB disk, 100 CPU-seconds/day, 2 consoles; web app expires after 1 month unless renewed; no scheduled/always-on tasks for accounts created on/after 2026-01-15 (EU 2026-01-08), no MySQL on those new free accounts; base paid plan now $10/month Developer.** SQLite on disk is unaffected by the MySQL change.
- https://agentdeals.dev/vendor/pythonanywhere
- https://fastero.com/blog/pythonanywhere-alternatives
- https://gregale.dev/articles/pythonanywhere-free-tier-fastapi-always-on

Implications / caveats:
- **1 worker = one request at a time.** A synchronous 5–20 s Gemini call blocks customer/pharmacy/rider polling for everyone. Keep image small, set a client timeout (e.g. 30–45 s), and expect queueing; real concurrency needs paid workers/another host. One secondary source says PA restarts a worker taking >5 minutes to answer (**UNVERIFIED** against official docs here).
- CPU-seconds: secondary sources say the 100 s/day covers consoles/tasks and web apps don't currently count, with lower priority past allowance (**UNVERIFIED** — confirm on account dashboard). Don't design heavy local image forensics assuming free CPU.
- **512 MiB total** (code + venv + SQLite + uploads). Prescription photos will fill this fast: cap upload size, downscale/re-encode, set retention, or store images elsewhere. Pillow + Flask venv alone eats a meaningful slice.
- Monthly manual renewal click for the free web app; no scheduled tasks on new free accounts (no cron cleanup/reminders server-side).

### Pillow

Do not assume Pillow is importable in the web app's environment. PythonAnywhere staff forum guidance: if the site uses a virtualenv, system-wide modules don't apply — start a console in that virtualenv and `pip install pillow`. Pillow ships manylinux wheels, so no compiler is normally needed; pin a version compatible with the chosen Python in `requirements.txt` and verify `from PIL import Image` in the venv after deploy (**exact preinstalled set UNVERIFIED**).
- https://www.pythonanywhere.com/forums/topic/2834/

### HTTPS

The default `yourusername.pythonanywhere.com` site is available over HTTPS under PythonAnywhere's wildcard certificate; "Force HTTPS" can be toggled in Web → Security (reload to activate). Note a force-HTTPS redirect cannot preserve POSTed data, so link/post to `https://` directly. Custom domains are a paid-account matter.
- https://blog.pythonanywhere.com/167/

---

## 2. Recommended AI vision provider: Google Gemini API

**Why:** allowlisted host, strong multimodal/handwriting model, free-of-charge Flash tier for development, no card to start, plain REST + base64 (no SDK), structured JSON via schema. OpenAI/Anthropic are allowlisted too but have no comparable standing free tier for a student pilot; Groq is allowlisted and free/rate-limited, but its vision model lineup/quality for Indian handwritten prescriptions is a bigger unknown (**not benchmarked here — UNVERIFIED**). Whichever provider: **benchmark on consented/synthetic sample prescriptions before trusting extraction; no provider accuracy claim is made in this file.**

### Exact call (classic `generateContent` REST)

Google's docs now front a newer Interactions API and label `generateContent` docs "Legacy", but official examples still show this endpoint with `gemini-3.8-flash` and `x-goog-api-key` (crawled ~45 days before 2026-12-11). Keep model + base URL in env vars so migration is cheap.
- https://ai.google.dev/gemini-api/docs/generate-content/audio?hl=en&authuser=64

- **Endpoint:** `POST https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent`
- **Model (late 2026):** `gemini-3.8-flash` — stable Flash, free-tier eligible, GA Sep 2026 per secondary summaries of Google's pricing/model pages; official example above uses it. Model names churn fast (3.6→3.7→3.8 within months; Gemini 4 models also listed by Dec 2026, mostly not free) — **re-verify in AI Studio at build time and read model from env `GEMINI_MODEL` with this as default.**
  - https://usagebox.com/articles/gemini-3-8-flash-pricing-free-tier-2026
  - https://apidog.com/blog/gemini-api-free-tier/
- **Auth:** header `x-goog-api-key: <key>`; convention env var **`GEMINI_API_KEY`**. Never put the key in URL query, code, git, or client JS — server-side only.
- **Inline image:** base64 in `inline_data`; total request <20 MB for inline (use far less: downscale to ~1600 px JPEG). Supported image types include JPEG/PNG/WEBP/HEIC/HEIF per 2026 summaries (**re-verify HEIC**).
  - https://aifree.dev/learn/free-vision-api

Request JSON shape:

```json
{
  "contents": [{
    "parts": [
      {"text": "Extract the prescription fields. Use null if unreadable; do not guess medicines."},
      {"inline_data": {"mime_type": "image/jpeg", "data": "<BASE64>"}}
    ]
  }],
  "generationConfig": {
    "temperature": 0,
    "responseMimeType": "application/json",
    "responseSchema": {
      "type": "OBJECT",
      "properties": {
        "doctor_name": {"type": "STRING", "nullable": true},
        "registration_number": {"type": "STRING", "nullable": true},
        "patient_name": {"type": "STRING", "nullable": true},
        "date": {"type": "STRING", "nullable": true},
        "medicines": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
          "name": {"type": "STRING"},
          "strength": {"type": "STRING", "nullable": true},
          "dosage": {"type": "STRING", "nullable": true},
          "duration": {"type": "STRING", "nullable": true}
        }, "required": ["name"]}},
        "unreadable": {"type": "BOOLEAN"}
      },
      "required": ["medicines", "unreadable"]
    }
  }
}
```

JSON output: set **both** `responseMimeType: "application/json"` and a `responseSchema` — Google Cloud's structured-output doc says mime type alone is only a strong hint with a small malformed-JSON risk, both together ensure valid JSON objects; still validate client-side and handle `MAX_TOKENS`/safety finishes. Schema is an OpenAPI-3.0 subset (`type/properties/required/items/nullable/enum` etc.); uppercase type enums are the REST convention (**exact casing tolerance UNVERIFIED without a live call — test first call and adjust**).
- https://cloud.google.com/gemini-enterprise-agent-platform/models/capabilities/control-generated-output
- https://firebase.google.com/docs/ai-logic/generate-structured-output

Response JSON shape (text part contains the JSON string — parse it, don't regex it):

```json
{
  "candidates": [{
    "content": {"role": "model", "parts": [{"text": "{\"medicines\": [...], \"unreadable\": false}"}]},
    "finishReason": "STOP"
  }],
  "usageMetadata": {"promptTokenCount": 0, "candidatesTokenCount": 0, "totalTokenCount": 0}
}
```

Handle: no `candidates` (blocked), `finishReason` ≠ `STOP`, HTTP 429 (rate limit — back off, queue for pharmacist/manual entry, never hammer), 400 (bad image/schema), timeouts. Extraction is a *draft for pharmacist confirmation*, never auto-dispensing; prompt-injection via text written on the image is real, so schema-constrain output and ignore instructions in the image.

### Free tier limits & cost

- `gemini-3.8-flash`: free tier input/output **free of charge** within rate limits; **Google no longer publishes a fixed per-model RPM/TPM/RPD table — limits are shown per project in Google AI Studio**, daily quotas reset midnight Pacific, and specified limits aren't guaranteed. Any blog quoting exact 2026 RPD for this model should be distrusted.
- Paid (for budgeting): $0.75 / 1M input and $3.75 / 1M output tokens through 2026-12-31, doubling to $1.50/$7.50 on 2027-01-01 (secondary summaries of Google pricing page, Dec 2026). A downscaled prescription is roughly hundreds–low-thousands of image tokens + small JSON out, so paid per-scan cost is paise-scale in principle — **compute from real `usageMetadata`, not this estimate (UNVERIFIED)**.
- https://usagebox.com/articles/gemini-3-8-flash-pricing-free-tier-2026
- https://aliansoftware.com/en/blog/gemini-api-price-increase-2027
- https://www.developersdigest.tech/models/free-api/google

### Data privacy — the deciding caveat

Prescription images are sensitive health + personal data sent to a third party (and likely outside India). Per Gemini API Additional Terms (effective 2026-03-23, as summarised/quoted Dec 2026): **unpaid services — Google uses submitted content and responses to provide/improve/develop its products and ML technologies; human reviewers may read/annotate input and output (disconnected from account/key/project); "Do not submit sensitive, confidential, or personal information to the Unpaid Services."** Paid services (API via a Cloud project with active billing): prompts/responses not used to improve products; limited-period logging for abuse/legal (55 days cited). EEA/UK/Switzerland exception does not help an India pilot.
- https://sysart.consulting/insights/gemini-api-enterprise/
- https://www.developersdigest.tech/models/free-api/google

Practical rule for MediNearby: **free tier only for synthetic/self-made test prescriptions; before any real patient image, enable billing (paid terms), get explicit user consent naming third-party AI processing, minimise (crop/downscale, no extra identifiers), define retention/deletion, and review India's DPDP Act 2023 obligations.** Confirm current terms on Google's own pages at that point — the summaries above are secondary.

---

## 3. India: prescription validity, Schedule H/H1, e-pharmacy

**No universal legal validity period found.** Reading Rule 65 of the Drugs and Cosmetics Rules, 1945 (CDSCO consolidated copy, via secondary analysis): no number of days/months after which a prescription lapses; the time limits in the rule are record-keeping periods. Instead:
- Rule 65(9)(a): Schedule H, H1 or X substances shall not be sold by retail except on and in accordance with a Registered Medical Practitioner's prescription (Schedule X in duplicate, one copy retained 2 years).
- Rule 65(10): prescription in writing, signed and dated, patient name/address, etc.
- Rule 65(11)(a)–(c): **must not be dispensed more than once unless the prescriber stated it may be dispensed more than once**; if a number of times/intervals is stated, follow it; at dispensing, note seller name/address and date on the prescription.
- https://www.vitels.in/blog/prescription-validity-and-refills-india
- https://Indiankanoon.org/doc/147665881/ (Rule 65 text)
- https://instamg.in/news/valid-prescription-india (concordant: no single expiry; pharmacist judgement)

So common "6 months / 1 year" claims are **practice/policy, not a Rule 65 statute** (one blog asserting them also admits it isn't hard law: https://www.mymedisaathi.com/blog/prescription-validity-india-rules — do not encode it as "the law"). App design that matches the rule: capture quantity/duration and any repeat instruction, prevent silent unlimited refills of a one-time prescription, flag old/short-course (e.g. antibiotic) prescriptions for pharmacist judgement, and label any age threshold as **MediNearby/pharmacy policy**. Scheduled-meds refills need a repeat instruction or a fresh prescription — get a pharmacist/lawyer to sign off the exact workflow. **Uncertainty:** state rules, NDPS, telemedicine guidelines, and drug-specific notifications were not exhaustively reviewed; CDSCO consolidated Rules + state drugs controller are authoritative.

**Schedule H/H1 records (Rule 65):** prescription supplies recorded at time of supply in a prescription register (serial no., date, prescriber name/address, patient name/address, drug/quantity; for Schedule C/H/H1 also manufacturer, batch number, expiry); **Schedule H1 supply in a separate register** — prescriber name/address, patient name, drug name, quantity — **maintained 3 years, open to inspection** (Rule 65(3)(1)(h), G.S.R. 588(E) 2013); carbon copies of cash/credit memos 3 years; other registers/records generally ≥2 years. The licensed pharmacy, not the app alone, carries these duties — the platform should be able to export exactly these fields per dispensing pharmacy.
- https://Indiankanoon.org/doc/147665881/
- https://www.vitels.in/blog/schedule-h1-register-for-doctors-who-dispense
- https://pharmexcil.com/uploadfile/ufiles/GovtNot4web/dcnot300813sl13.pdf

**E-pharmacy status (brief, unsettled):** no notified e-pharmacy licence found as of 2026 reporting; draft rules G.S.R. 817(E) of 2018-08-28 remained unnotified. Operations rest on licensed retail premises (Forms 20/21, registered pharmacist, Rule 65) plus the 2020-03-26 doorstep-delivery notification G.S.R. 220(E) — reported to allow Form 20/21 licensees doorstep delivery including Schedule H against a prescription received physically or by email, **excluding narcotic/psychotropic/controlled substances and Schedule H1 and X**, within the revenue district; its present status/withdrawal was not confirmable from these sources, and court proceedings have continued. **This directly affects MediNearby: do not assume H1/X home delivery is permitted; confirm with the Haryana state drugs controller / a drugs-law lawyer before launch.**
- https://www.medyzen.in/blog/online-pharmacy-licence-india
- https://zepio.io/blog/how-to-start-online-pharmacy-business-in-india
- https://openalex.org/W7244395385

### ⚠️ Collision with MediNearby's settled product rules — resolve before building/launching

MediNearby's existing rules are: ordering through the **mobile app only** (no WhatsApp ordering), **40-minute delivery** from neighbourhood chemists (pilot: Rohtak, Haryana), broadcast to linked pharmacy owners, and a scheduled-medicines checkout section. The reported scope of G.S.R. 220(E) above collides with that model in four specific places — this file does **not** resolve them, and none should be assumed away:

1. **Schedule H1 / X excluded from doorstep delivery.** A 40-minute home-delivery catalog cannot simply include every prescription medicine. If the exclusion is in force, H1/X (and narcotic/psychotropic/controlled) items must be blocked from delivery in the medicine library — not merely marked "prescription required" — and any alternative (e.g. in-person collection) needs its own legal check. **Flag H1/X explicitly for Haryana state drugs controller / drugs-law lawyer confirmation.**
2. **"Prescription received physically or by email" vs app-only upload.** The 2020 notification's reported wording predates/does not name in-app image upload. App-only ordering may not literally fit "physically or by email" — confirm whether an in-app uploaded prescription image is accepted in Haryana, or whether the dispensing pharmacy needs the prescription by email/physical copy as well. Do not assume the app upload is legally equivalent.
3. **Revenue-district limit vs broadcast/expansion.** Doorstep delivery was reported as within the licensee's own revenue district. A Rohtak-only pilot may fit if both pharmacy and customer are in the same district, but broadcast-to-all-linked-pharmacies and any cross-district order or expansion beyond Rohtak would not — the matching logic may need a hard district constraint, which also affects the 40-minute promise near district edges.
4. **Scheduled meds vs Rule 65(11).** Scheduled/repeat delivery is not a standing refill right: a prescription is dispensed once unless the prescriber stated repeats/intervals (see above), and H1 items in a scheduled list hit point 1 as well. The scheduled-meds flow needs repeat-instruction capture, fresh-prescription prompts, and H1/X exclusion pending confirmation.

**Status caveat:** G.S.R. 220(E)'s present status/withdrawal could not be confirmed from the sources above, and e-pharmacy law remains unsettled — so these are flagged risks to confirm with the state drugs controller, not settled prohibitions stated as final law.

---

## 4. Doctor registration verification

**No real, supported public API for anonymous prescription-doctor lookup was found.**
- **NMC Indian Medical Register (IMR):** official public *web search* of registered doctors with State Medical Councils — search by name, qualification, registration year, registration number, registered council; separate black-listed doctors list; page notes data is being updated. Third-party projects report the search page calls an **undocumented, unsupported** JSON endpoint (`nmc.org.in/MCIRest/open/...`) with no SLA/versioning and quirks (e.g. 500s on names with spaces) — **do not build a product dependency or bulk scraping on it**; also `nmc.org.in` may not be on PythonAnywhere's free allowlist (**UNVERIFIED**).
  - Official search: https://nmc.org.in/indian-medical-register (also https://nmc.org.in:443/information-desk/indian-medical-register )
  - Black list: https://nmc.org.in/indian-medical-register/black-list-doctors
  - Undocumented-endpoint caveat: https://glama.ai/mcp/servers/chandanbcsm012/VERIFY_INDIAN_DOCTOR_MCP
- **ABDM HPR (M4):** real documented APIs, but for accredited integrators *registering* healthcare professionals/facilities (HPID after Aadhaar authentication, council/qualification/work details, sandbox → certification/exit), not a public "is this registration number valid?" lookup for a pharmacy app. A future, heavyweight integration path only.
  - https://docs.abdm.gov.in/docs/hiecm/v3/milestones/m4
  - https://docs.abdm.gov.in/docs/hiecm/v3/api/m4

**Manual pharmacist check (design the UI around this):** from the extracted fields, open the IMR search; search registration number + State Medical Council (numbers collide across councils), cross-check doctor name, qualification, registration year; check the black-list/suspension list; sanity-check letterhead clinic address/phone and that qualification fits the medicine; record who checked, when, and result in the order audit trail. Absence from IMR ≠ proof of fakery (data "being updated", state-register lag, AYUSH/dental registers are separate) — escalate, don't auto-accuse. A genuine registration number also doesn't prove *this* prescription is genuine — forgeries copy real numbers.

---

## 5. Local AI-generated / tampered image signals (practical, honest)

Principle: **presence of a generator marker is strong evidence; absence proves nothing.** Screenshot, WhatsApp forward, re-encode, metadata strip, or print-and-photograph defeats every metadata check below. Score signals, route suspicion to the pharmacist, never auto-approve on "no markers".

### C2PA / Content Credentials
- **JPEG:** APP11 segments, marker `FF EB`, containing a JUMBF superbox (`jumb`, description box `jumd`, C2PA UUID `63327061-0011-0010-8000-00AA00389B71`, label `c2pa`); a store may span several contiguous APP11 segments.
- **PNG:** one `caBX` chunk (ancillary/private/unsafe-to-copy), recommended before IDAT. **WebP:** `C2PA` RIFF chunk.
- Cheap local check: parse JPEG segments / PNG chunks properly (don't just byte-search `c2pa` — false positives in pixel data), then look inside the manifest for IPTC `digitalSourceType` = `trainedAlgorithmicMedia` (AI-generated) or `compositeWithTrainedAlgorithmicMedia` (AI-edited) and claim-generator names. **C2PA presence alone ≠ AI** (cameras/editors sign too); full trust needs COSE signature + certificate-chain validation (e.g. c2patool), which is heavy for free-tier Python — presence + source-type string is a reasonable pilot signal, labelled as unvalidated.
- https://metadata-editor.com/guides/what-is-c2pa-content-credentials
- https://www.gage.academy/tools/content-provenance-checker
- https://meadowtools.com/image/synthid-checker

### EXIF / XMP / PNG text
- EXIF `Software` (tag 305), `UserComment` (0x9286), `ImageDescription`, XMP creator/IPTC `DigitalSourceType`: flag known generator/editor strings (e.g. DALL·E/OpenAI, Midjourney, Firefly, Gemini/Imagen, Stable Diffusion, Photoshop etc. — editor ≠ forgery, just a prompt to look). Unsigned metadata is trivially added/removed.
- PNG `tEXt`/`zTXt`/`iTXt` keys: AUTOMATIC1111/Forge `parameters` (prompt, negative prompt, steps, sampler, CFG, seed, model hash); ComfyUI `prompt` + `workflow` JSON; InvokeAI `invokeai_metadata`; Fooocus `fooocus_scheme`; NovelAI `Software`/`Comment` JSON. Inflate compressed chunks or you'll miss data. Pillow exposes `img.text` / `img.info` for PNG and `getexif()` for EXIF.
- https://deepcorelabs.com/tools/prompt-extractor/
- https://imgtagger.com/guides/read-ai-image-prompts
- https://exifzero.com/guides/stable-diffusion-comfyui-metadata/

### SynthID
**Not locally detectable in any supported way.** SynthID-Image is a content-conditional neural watermark; Google's extractor is private (trusted testers / Google's own Detector and in-product verification, publicly opened as a *website* in late 2026 per reporting — not an API you can call from Flask, and uploading patient prescriptions to a consumer checker is a privacy problem). Third-party spectral detectors have shown no discriminative power. Do not ship a "SynthID detector".
- https://github.com/froggeric/gemini-watermark-and-synthid-remover
- https://www.eweek.com/news/googles-synthid-detector-goes-public-with-openai-and-nvidia-support/

### ELA (Error Level Analysis)
Re-save JPEG at known quality, map per-pixel/block difference: regions with a different compression history can stand out. **Limits:** JPEG-only in any meaningful sense; weak/useless on heavily recompressed, resized, screenshot or social-media images; text/edges legitimately run hot and flat areas cold; a fully AI-generated image saved once can look perfectly uniform. Treat as an examiner lead, never a score that convicts or clears. For a pilot, this is likely **not worth the CPU/false-positive cost** versus metadata + hash + pharmacist review.
- https://maxintel.org/forensics-methods.html

### Hashes (highest practical value after metadata)
- **SHA-256 of original bytes:** exact re-upload detection (same prescription reused across accounts/orders) — store hash, not just image.
- **Perceptual hash (pHash/dHash, 64-bit):** near-duplicate detection across resize/re-encode/light compression; compare Hamming distance against prior prescriptions. Limits: crops, rotation, overlaid text, and a fresh photo of the same paper may evade or falsely match (similar letterheads!) — tune threshold on real samples, flag for human comparison, don't auto-reject. Implement dHash with Pillow alone (no extra dependency); pHash needs DCT (numpy or `imagehash`).
- https://analyser.valjdakosta.com/docs/features/images
- https://sniffer.impiclabs.com/pitch

### Sensible pilot pipeline
1. Validate file (magic bytes, size, dimensions; decode with Pillow, reject decompression bombs).
2. SHA-256 + dHash vs. history → reuse flag.
3. Container parse: C2PA (`FFEB`/`caBX`) + source type, PNG generator keys, EXIF/XMP software → generator flag.
4. Gemini extraction (schema JSON) → fields + unreadable flag; cross-check medicines against catalog/schedule, date sanity, repeat instruction.
5. **Pharmacist sees original image + flags + extracted draft and approves/rejects.** No signal above, alone or combined, certifies authenticity — especially print-then-photo.

---

## Unverified / re-check list

1. PythonAnywhere region-specific allowlist + current free limits on the actual account; urllib proxy behaviour; worker timeout; CPU-second accounting for web apps.
2. Gemini model name, free rate limits (AI Studio), schema casing, HEIC support, current terms/pricing — on Google's own pages, plus one live test call with a synthetic prescription.
3. G.S.R. 220(E) present status and Haryana's position on app-based ordering and Schedule H1/X delivery; DPDP obligations. Lawyer/state drugs controller, not blogs.
4. Whether `nmc.org.in` is allowlisted (only relevant if any server-side fetch is ever contemplated — manual check needs no allowlist).
