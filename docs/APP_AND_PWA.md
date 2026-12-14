# PWA now, native app later — same backend

**Now (shipped):** an installable PWA. `manifest.webmanifest`, 192/512 icons,
and a service worker at `/service-worker.js` that caches **only the static
shell** (CSS/JS/icons/manifest). API calls, pages (tracking links are private),
orders and prescription images are always network-only — no private data is
cached on the device. On Android Chrome: menu → *Add to Home screen / Install*.
It still needs the internet for orders, and a closed phone still cannot be rung
by a website.

**Later (native):** Flutter or React Native against the same API
(docs/API.md, with examples). Nothing in the backend needs rewriting: bearer
tokens, JSON everywhere, multipart prescription upload, server-side pricing and
scanning. What a native app adds, and what must change then:

- **Push notifications** (FCM/APNs) for pharmacy order alerts and rider/customer
  updates — the one real gap today. Needs a device-token table + a server push
  sender; PythonAnywhere free outbound limits make this a paid-host step.
- Camera capture in-app (better prescription photos), background rider GPS,
  secure token storage, app-store accounts and review.
- Customer accounts/OTP if wanted (today: mobile number + private tracking
  link), online payment (business KYC), distance filtering and proposal
  timeouts as the pilot grows.

Do not put secrets in the app: no Gemini key, no passwords. The app only ever
holds the user's own expiring bearer token.
