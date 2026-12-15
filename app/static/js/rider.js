"use strict";
/* Rider dashboard: accept a pharmacy-accepted order, pick it up from
   that shop, deliver it. Orders arrive here the moment a pharmacy accepts.
   While an order is active, the phone's real GPS position is sent to the
   server at most every 5 seconds (watchPosition, throttled). Location is
   never sent when there is no active order, and a denied permission only
   turns off the live pin - deliveries still work. */

let activeOrderId = null;
let watchId = null;
let lastSent = 0;

function setGpsStatus(message) {
  document.getElementById("gps-status").textContent = message;
}

function startGps() {
  if (watchId !== null) return;
  if (!navigator.geolocation) {
    setGpsStatus("This browser has no location support. You can still deliver; the customer will not see a live pin.");
    return;
  }
  watchId = navigator.geolocation.watchPosition(
    async (position) => {
      const now = Date.now();
      if (!activeOrderId || now - lastSent < 5000) return;
      lastSent = now;
      try {
        await MN.api(`/api/rider/orders/${activeOrderId}/location`, { method: "POST",
          body: { lat: position.coords.latitude, lng: position.coords.longitude } });
        setGpsStatus("Sharing your live location with the customer for the active order.");
      } catch { /* order may have just been delivered; next refresh sorts it out */ }
    },
    () => setGpsStatus("Location permission was denied. You can still deliver; the customer will not see a live pin. Allow location in the browser to enable it."),
    { enableHighAccuracy: true, maximumAge: 4000, timeout: 15000 });
}

function stopGps() {
  if (watchId !== null) navigator.geolocation.clearWatch(watchId);
  watchId = null;
  setGpsStatus("Your location is shared with the customer only while you have an accepted order, and only after you allow location access.");
}

/* MediNearby Verification (rider side). At the shop the rider scans or
   types the barcode of the exact pack and reads the expiry printed on it
   - a normal barcode does not contain the expiry, and we never pretend it
   does. A GS1 2D code may carry expiry and batch, and those are filled in
   automatically when present. The customer must accept the pack before
   pickup; the server blocks picked-up until then, this page only mirrors
   that. The rider never sees the prescription. */

/* GS1 element string -> {barcode (GTIN), batch, expiry "YYYY-MM"}, or null.
   Handles the printed form (01)...(17)...(10)... and the raw scanner form
   (fixed-length fields, FNC1 / \x1d after variable-length ones). */
function parseGS1(raw) {
  const text = String(raw || "").trim();
  const fields = {};
  if (text.includes("(")) {
    for (const m of text.matchAll(/\((\d{2,4})\)([^(]*)/g))
      fields[m[1]] = m[2].replace(/\x1d/g, "").trim();
  } else if (/^01\d{14}/.test(text) || text.includes("\x1d")) {
    const fixed = { "01": 14, "11": 6, "13": 6, "15": 6, "16": 6, "17": 6 };
    let i = 0;
    while (i < text.length) {
      if (text[i] === "\x1d") { i++; continue; }
      const ai = text.slice(i, i + 2);
      if (!/^\d{2}$/.test(ai)) break;
      i += 2;
      if (fixed[ai]) { fields[ai] = text.slice(i, i + fixed[ai]); i += fixed[ai]; }
      else { // variable length: runs to the next FNC1 or the end
        const end = text.indexOf("\x1d", i);
        fields[ai] = end === -1 ? text.slice(i) : text.slice(i, end);
        i = end === -1 ? text.length : end;
      }
    }
  }
  if (!fields["01"]) return null;
  let expiry = "";
  const e = /^(\d{2})(\d{2})/.exec(fields["17"] || ""); // (17) is YYMMDD, day may be 00
  if (e && Number(e[2]) >= 1 && Number(e[2]) <= 12) expiry = `20${e[1]}-${e[2]}`;
  return { barcode: fields["01"], batch: fields["10"] || "", expiry };
}

function setField(fieldset, name, value) {
  const field = fieldset.querySelector(`[data-field="${name}"]`);
  if (!field || !value) return;
  field.value = value;
  MN.drafts[field.dataset.draft] = value;
}

/* Fill a scanned / pasted / typed code into one medicine's fields.
   Returns the parsed GS1 data, or null for a plain barcode. */
function fillCode(fieldset, raw) {
  const parsed = parseGS1(raw);
  if (parsed && (parsed.expiry || parsed.batch || String(raw).includes("("))) {
    setField(fieldset, "barcode", parsed.barcode);
    setField(fieldset, "expiry", parsed.expiry);
    setField(fieldset, "batch", parsed.batch);
    return parsed;
  }
  setField(fieldset, "barcode", String(raw || "").trim());
  return null;
}

/* Camera scanning. Honest limits: BarcodeDetector exists mainly in Chrome
   on Android (not iPhone Safari or Firefox), and the camera needs HTTPS
   and the rider's permission. Manual entry always works, so every failure
   here is a message, never a dead end. One stream at a time, always
   stopped on success, cancel, re-render or after a minute. */
let scanner = null;

function stopScanner() {
  if (!scanner) return;
  clearInterval(scanner.timer);
  scanner.stream.getTracks().forEach((t) => t.stop());
  scanner.box.hidden = true;
  scanner.video.srcObject = null;
  scanner = null;
}

async function startScanner(fieldset) {
  stopScanner();
  const status = fieldset.querySelector(".scan-status");
  const manual = "Type the barcode number printed under the barcode instead - it works exactly the same.";
  if (!("BarcodeDetector" in window) || !navigator.mediaDevices?.getUserMedia) {
    status.textContent = `Camera scanning is not supported in this browser (it works in Chrome on Android). ${manual}`;
    return;
  }
  const wanted = ["ean_13", "ean_8", "code_128", "code_39", "qr_code", "data_matrix", "upc_a"];
  const supported = await window.BarcodeDetector.getSupportedFormats().catch(() => []);
  const formats = wanted.filter((f) => supported.includes(f));
  if (!formats.length) {
    status.textContent = `This browser cannot read medicine barcodes. ${manual}`;
    return;
  }
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia(
      { video: { facingMode: { ideal: "environment" } }, audio: false });
  } catch (err) {
    status.textContent = (err && err.name === "NotAllowedError"
      ? "Camera permission was denied. Allow the camera in the browser, or "
      : "The camera could not be opened. ") + manual[0].toLowerCase() + manual.slice(1);
    return;
  }
  const box = fieldset.querySelector(".scan-box");
  const video = box.querySelector("video");
  video.srcObject = stream;
  box.hidden = false;
  await video.play().catch(() => {});
  status.textContent = "Point the camera at the barcode on the pack...";
  const detector = new window.BarcodeDetector({ formats });
  const started = Date.now();
  let busy = false;
  scanner = { stream, box, video, timer: setInterval(async () => {
    if (busy || !scanner) return;
    if (Date.now() - started > 60000) {
      stopScanner();
      status.textContent = `No barcode read in a minute, so the camera was stopped. Try again in better light, or ${manual[0].toLowerCase() + manual.slice(1)}`;
      return;
    }
    busy = true;
    try {
      const codes = await detector.detect(video);
      if (codes.length && codes[0].rawValue) {
        const parsed = fillCode(fieldset, codes[0].rawValue);
        stopScanner();
        status.textContent = parsed && parsed.expiry
          ? "GS1 code read - barcode, expiry and batch filled in. Please check them against the pack."
          : "Barcode read. A normal barcode has no expiry in it, so please read the expiry printed on the pack and enter it below.";
        if (navigator.vibrate) navigator.vibrate(120);
      }
    } catch { /* a frame that cannot be read; keep looking */ }
    busy = false;
  }, 250) };
}

function verificationForm(order, rejectedReason) {
  const fields = order.items.map((i) => {
    const key = `verify:${order.id}:${i.product_id}`;
    const val = (name) => MN.escape(MN.draft(`${key}:${name}`));
    return `<fieldset class="verify-field" data-verify-item="${i.product_id}">
      <legend>${MN.escape(i.name)} &times; ${i.quantity}</legend>
      ${i.salt || i.composition ? `<p class="muted small">Salt: ${MN.escape(i.salt || i.composition)}</p>` : ""}
      <label>Barcode on the pack
        <input data-field="barcode" data-draft="${key}:barcode" value="${val("barcode")}"
          autocomplete="off" autocapitalize="off" spellcheck="false"
          placeholder="Scan it, or type the number under the barcode"></label>
      <div class="actions"><button class="btn btn-ghost btn-small" type="button"
        data-scan>Scan barcode with camera</button></div>
      <div class="scan-box" hidden>
        <video playsinline muted aria-label="Camera preview for barcode scanning"></video>
        <div class="actions"><button class="btn btn-danger btn-small" type="button"
          data-scan-stop>Cancel scan</button></div>
      </div>
      <p class="scan-status muted small" role="status"></p>
      <label>Expiry printed on the pack (required)
        <input type="month" data-field="expiry" data-draft="${key}:expiry" value="${val("expiry")}"></label>
      <label>Batch number printed on the pack (required)
        <input data-field="batch" data-draft="${key}:batch" value="${val("batch")}"
          autocomplete="off" autocapitalize="off" spellcheck="false"></label>
    </fieldset>`;
  }).join("");
  return `<div class="verification" data-verify-order="${order.id}">
    <h3>MediNearby Verification</h3>
    ${rejectedReason !== null ? `<div class="scenario scenario-bad">
      <strong>This pack was not accepted</strong>
      <p>${rejectedReason ? `Reason: ${MN.escape(rejectedReason)}<br>` : ""}
      Please ask the pharmacy for another pack, then verify that pack here.</p></div>` : ""}
    <p class="small">At the shop, scan or type the barcode of the exact pack you are
      taking. A normal barcode does not contain the expiry, so read the expiry
      printed on the pack and enter it. If the pack has a GS1 2D code, expiry and
      batch may fill in automatically - still check them against the pack. The
      customer then has 3 minutes to confirm it.</p>
    ${fields}
    <p class="error" data-verify-error role="alert" hidden></p>
    <div class="actions"><button class="btn btn-primary" type="button"
      data-verify-submit="${order.id}">Send for customer check</button></div>
    <p class="muted small">Pickup unlocks when the customer confirms, or if they do not respond within 3 minutes.</p>
  </div>`;
}

function verificationPanel(order) {
  const v = order.verification;
  const state = v?.state || "not_started";
  const summary = `<div class="verification"><h3>MediNearby Verification</h3>`;
  if (state === "accepted")
    return `${summary}<p class="verify-tick">&#10003; Customer accepted this exact pack${
      v.accepted_at ? ` at ${MN.time(v.accepted_at)}` : ""}.</p>
      ${MN.verificationItemsHtml(order)}</div>`;
  if (state === "awaiting_pharmacy")
    return `${summary}<div class="scenario scenario-info"><strong>Waiting for the
      shopkeeper</strong><p>This barcode is new to MediNearby for this medicine, so
      the shopkeeper is confirming it is the right medicine. This page updates by
      itself - please stay at the shop.</p></div>
      ${MN.verificationItemsHtml(order)}</div>`;
  if (state === "awaiting_customer")
    return `${summary}<div class="scenario scenario-info"><strong>Waiting for the
      customer</strong><p>The customer is checking the medicine, barcode and expiry
      you sent.</p>${MN.verifyTimerHtml(order)}<p class="small">Pickup unlocks
      when they confirm, or when this time is over if they do not respond.</p>
      </div>${MN.verificationItemsHtml(order)}</div>`;
  if (state === "timed_out")
    return `${summary}<div class="scenario scenario-info"><strong>Customer did
      not respond within 3 minutes</strong><p>This is not recorded as their
      acceptance. You may pick up the medicine and leave for delivery now.</p>
      </div>${MN.verificationItemsHtml(order)}</div>`;
  if (state === "rejected") return verificationForm(order, v.rejection_reason || "");
  if (state === "not_started") return verificationForm(order, null);
  return `${summary}<p class="muted">Verification is in progress. This page
    updates by itself - please stay at the shop.</p>
    ${MN.verificationItemsHtml(order)}</div>`;
}

const FAILURE_REASONS = ["Customer refused the delivery", "Customer did not answer",
  "Wrong or incomplete address", "Customer not available", "Other"];

function deliveryFailedBox(order) {
  const chosen = MN.draft(`failed:${order.id}:reason`, FAILURE_REASONS[0]);
  return `<details class="delivery-failed" data-failed-order="${order.id}">
    <summary>Delivery failed</summary>
    <label>What happened?
      <select data-failed-reason data-draft="failed:${order.id}:reason">${
        FAILURE_REASONS.map((r) =>
          `<option${r === chosen ? " selected" : ""}>${MN.escape(r)}</option>`).join("")}
      </select></label>
    <label>Note (optional, required for "Other")
      <input data-failed-note data-draft="failed:${order.id}:note" maxlength="300"
        value="${MN.escape(MN.draft(`failed:${order.id}:note`))}"></label>
    <p class="error" data-failed-error role="alert" hidden></p>
    <div class="actions"><button class="btn btn-danger" type="button"
      data-failed-submit="${order.id}">Mark delivery failed</button></div>
    <p class="muted small">The customer is shown this reason. ${MN.noChargeNote(order)}
      Please return the medicine to the pharmacy.</p>
  </details>`;
}

let lastCore = "", lastFull = "";
MN.dashboard("rider", (orders, refresh) => {
  const container = document.getElementById("orders");
  const active = orders.find((o) => ["RIDER_ASSIGNED", "PICKED_UP"].includes(o.status));
  activeOrderId = active ? active.id : null;
  activeOrderId ? startGps() : stopGps();

  /* Never wipe a half-typed verification form or a live camera scan on a
     poll: skip identical renders, and defer cosmetic ones (delay flag,
     activity line) while the rider is typing or scanning. A real change -
     status, verification state, pharmacy - always renders, with drafts
     restored into the fields. */
  const core = orders.map((o) => `${o.id}:${o.status}:${o.verification?.state}:${
    o.verification?.round}:${o.verification?.submitted_at}:${
    o.verification?.rejection_reason}:${o.pharmacy?.name}:${
    o.delivery_failure?.reason}`).join("|");
  const full = core + orders.map((o) =>
    `:${o.delay ? (o.delay.past_promise ? "D" : "L") : ""}:${o.activity?.message}`).join("|");
  const busy = scanner || (container.contains(document.activeElement)
    && /INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName));
  if (full === lastFull) return;
  if (core === lastCore && busy) return; // signatures not updated: renders after blur
  lastCore = core; lastFull = full;
  stopScanner();

  if (!orders.length) {
    container.innerHTML = '<p class="muted">No orders right now. An order appears here as soon as a pharmacy accepts it.</p>';
    return;
  }
  container.innerHTML = orders.map((order) => {
    const state = order.verification?.state || "not_started";
    const drop = `<button class="btn btn-danger" data-drop="${order.id}">Cannot do this delivery</button>`;
    let actions = "";
    if (order.status === "ACCEPTED") {
      actions = `<button class="btn btn-primary" data-action="accept" data-order="${order.id}">Accept delivery</button>`;
    } else if (order.status === "RIDER_ASSIGNED") {
      // Legacy order without product ids: nothing to verify against.
      actions = order.items.some((i) => i.product_id === null || i.product_id === undefined)
        ? `<button class="btn btn-primary" data-action="picked-up" data-order="${order.id}">Picked up from pharmacy</button>${drop}`
        : verificationPanel(order) + (["accepted", "timed_out"].includes(state)
            ? `<button class="btn btn-primary" data-action="picked-up" data-order="${order.id}">Picked up from pharmacy</button>`
            : `<button class="btn btn-primary" type="button" disabled
                 title="Scan the pack first">Picked up from pharmacy (locked for now)</button>`)
          + drop;
    } else if (order.status === "PICKED_UP") {
      actions = (["accepted", "timed_out"].includes(state) ? verificationPanel(order) : "")
        + `<button class="btn btn-primary" data-action="delivered" data-order="${order.id}">Mark delivered</button>`
        + deliveryFailedBox(order);
    } else if (order.status === "DELIVERY_FAILED") {
      actions = '<span class="muted">Delivery marked failed. Please return the medicine to the pharmacy.</span>';
    } else if (order.status === "CANCELLED") {
      actions = '<span class="muted">Order cancelled - do not go to the shop.</span>';
    }
    return MN.orderCard(order, actions);
  }).join("");
  MN.bindActions(container, "rider", refresh);
  MN.bindDrafts(container);
  mnTickCountdowns();

  container.querySelectorAll("[data-verify-item]").forEach((fieldset) => {
    const barcode = fieldset.querySelector('[data-field="barcode"]');
    // A typed or pasted GS1 string fills expiry/batch too. On change/paste,
    // not every keystroke, so it never rewrites the field mid-typing.
    barcode.addEventListener("change", () => fillCode(fieldset, barcode.value));
    barcode.addEventListener("paste", () =>
      setTimeout(() => fillCode(fieldset, barcode.value), 0));
    fieldset.querySelector("[data-scan]").addEventListener("click", () => startScanner(fieldset));
    fieldset.querySelector("[data-scan-stop]").addEventListener("click", () => {
      stopScanner();
      fieldset.querySelector(".scan-status").textContent =
        "Scan cancelled. You can scan again, or type the barcode number instead.";
    });
  });

  container.querySelectorAll("[data-verify-submit]").forEach((button) =>
    button.addEventListener("click", async () => {
      const box = button.closest("[data-verify-order]");
      const error = box.querySelector("[data-verify-error]");
      const items = [], missing = [];
      box.querySelectorAll("[data-verify-item]").forEach((fieldset) => {
        const get = (n) => fieldset.querySelector(`[data-field="${n}"]`).value.trim();
        const pid = fieldset.dataset.verifyItem;
        const item = { product_id: /^\d+$/.test(pid) ? Number(pid) : pid,
                       barcode: get("barcode"), batch: get("batch"), expiry: get("expiry") };
        if (!item.barcode || !item.batch || !/^\d{4}-\d{2}$/.test(item.expiry))
          missing.push(fieldset.querySelector("legend").textContent);
        items.push(item);
      });
      if (missing.length) {
        MN.showError(error, `Please enter the barcode, batch number and expiry printed on the pack for: ${missing.join(", ")}.`);
        return;
      }
      button.disabled = true;
      button.textContent = "Sending...";
      try {
        await MN.api(`/api/rider/orders/${button.dataset.verifySubmit}/verification`,
                     { method: "POST", body: { items } });
      } catch (err) {
        // The server's exact reason (wrong barcode, expired pack, ...),
        // shown here with the form left exactly as typed.
        MN.showError(error, err.message);
        button.disabled = false;
        button.textContent = "Send for customer check";
        return;
      }
      MN.clearDrafts(`verify:${button.dataset.verifySubmit}:`);
      lastCore = ""; lastFull = "";
      refresh();
    }));

  container.querySelectorAll("[data-failed-submit]").forEach((button) =>
    button.addEventListener("click", async () => {
      const box = button.closest("[data-failed-order]");
      const chosen = box.querySelector("[data-failed-reason]").value;
      const note = box.querySelector("[data-failed-note]").value.trim();
      if (chosen === "Other" && note.length < 3) {
        MN.showError(box.querySelector("[data-failed-error]"),
          'Please write a short note saying what happened.');
        return;
      }
      const reason = chosen === "Other" ? note : note ? `${chosen} - ${note}` : chosen;
      if (!window.confirm(`Mark this delivery failed?\n\nReason: ${reason}\n\nThe customer will see this reason.`)) return;
      button.disabled = true;
      try {
        await MN.api(`/api/rider/orders/${button.dataset.failedSubmit}/delivery-failed`,
                     { method: "POST", body: { reason } });
        MN.clearDrafts(`failed:${button.dataset.failedSubmit}:`);
        lastCore = ""; lastFull = "";
      } catch (err) {
        MN.showError(box.querySelector("[data-failed-error]"), err.message);
        button.disabled = false;
        return;
      }
      refresh();
    }));

  container.querySelectorAll("[data-drop]").forEach((button) =>
    button.addEventListener("click", async () => {
      const reason = window.prompt("Why can you not do this delivery? (optional)") || "";
      if (!window.confirm("Give this order back? Another rider will be found.")) return;
      button.disabled = true;
      try {
        await MN.api(`/api/rider/orders/${button.dataset.drop}/drop`,
                     { method: "POST", body: { reason } });
        lastCore = ""; lastFull = "";
      } catch (err) { MN.showError(document.getElementById("dash-error"), err.message); }
      refresh();
    }));
});
