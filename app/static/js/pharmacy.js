"use strict";
/* Pharmacy dashboard: order proposals + this shop's own orders.

   Every new customer order is proposed to all linked pharmacies at once.
   While this page is open a proposal takes over the full screen, rings
   and vibrates, and asks one question: is the medicine available?
   Accept (at the catalog price shown - the shop never enters a price)
   sends the order straight to the riders; Do Not Accept hides it for
   this shop only. The first shop to accept wins on the server, so a
   late tap gets a clean "no longer open" message, never a double order.

   Honest browser limits: sound needs one tap on "Enable order alerts"
   first (browsers block audio before any interaction), vibration works
   only where the browser supports it, and nothing can ring while this
   page is closed -- that needs a future app / web-push step. */

let audioCtx = null;
let ringTimer = null;
let alertingOrderId = null;
let alertHoldUntil = 0; // keep a 'no longer open' message readable briefly
let alertsEnabled = true;  // owner's server-side On/Off for this shop
function paintAlerts() {
  const b = document.getElementById("alerts-toggle");
  b.textContent = alertsEnabled ? "Alerts: On - tap to turn off" : "Alerts: Off - tap to turn on";
  b.className = alertsEnabled ? "btn btn-primary btn-small" : "btn btn-danger btn-small";
  document.getElementById("alerts-off-banner").hidden = alertsEnabled;
  document.getElementById("enable-alerts").hidden = !alertsEnabled;
}
document.getElementById("alerts-toggle").addEventListener("click", async (e) => {
  e.target.disabled = true;
  try {
    const d = await MN.api("/api/pharmacy/alerts", { method: "POST",
      body: { enabled: !alertsEnabled } });
    alertsEnabled = d.alerts_enabled;
    if (!alertsEnabled) stopAlert();
    lastMineSignature = ""; paintAlerts();
    document.getElementById("alert-status").textContent = alertsEnabled
      ? "Order alerts are ON. New orders ring full-screen here and on the app."
      : "Order alerts are OFF for your shop. Orders still appear below, quietly.";
    if (window.mnPharmacyRefresh) window.mnPharmacyRefresh();
  } catch (err) {
    document.getElementById("alert-status").textContent = err.message;
  }
  e.target.disabled = false;
});

function beep(startAt, frequency) {
  const osc = audioCtx.createOscillator();
  const gain = audioCtx.createGain();
  osc.type = "sine";
  osc.frequency.value = frequency;
  gain.gain.setValueAtTime(0.0001, startAt);
  gain.gain.exponentialRampToValueAtTime(0.35, startAt + 0.02);
  gain.gain.exponentialRampToValueAtTime(0.0001, startAt + 0.35);
  osc.connect(gain).connect(audioCtx.destination);
  osc.start(startAt);
  osc.stop(startAt + 0.4);
}

function ringOnce() {
  if (audioCtx && audioCtx.state === "running") {
    const now = audioCtx.currentTime;
    beep(now, 880);
    beep(now + 0.45, 1174);
    beep(now + 0.9, 880);
  }
  if (navigator.vibrate) navigator.vibrate([350, 150, 350, 150, 350]);
}

function startRinging() {
  if (ringTimer !== null) return;
  ringOnce();
  ringTimer = setInterval(ringOnce, 2200);
}

function stopAlert() {
  clearInterval(ringTimer);
  ringTimer = null;
  alertingOrderId = null;
  if (navigator.vibrate) navigator.vibrate(0);
  const overlay = document.getElementById("order-alert");
  if (overlay) { overlay.hidden = true; overlay.innerHTML = ""; }
  document.title = "Pharmacy - MediNearby";
}

document.getElementById("enable-alerts").addEventListener("click", async () => {
  const status = document.getElementById("alert-status");
  try {
    audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
    await audioCtx.resume();
    ringOnce(); // one short test ring so the owner knows it works
    status.textContent = "Order alerts are ON. New orders will ring and vibrate " +
      "full-screen while this page stays open. Keep the phone volume up.";
    document.getElementById("enable-alerts").textContent = "Order alerts ON - test ring";
  } catch {
    status.textContent = "This browser blocked sound. New orders will still " +
      "appear full-screen here while the page is open.";
  }
});

function showProposal(order, waitingCount, refresh) {
  const overlay = document.getElementById("order-alert");
  if (alertingOrderId === order.id && !overlay.hidden) return; // keep ringing, no flicker
  alertingOrderId = order.id;
  document.title = "NEW ORDER - MediNearby";
  overlay.innerHTML = `
    <div class="alert-card">
      <p class="alert-kicker">New order ${MN.escape(order.code)} - ${MN.time(order.created_at)}${
        waitingCount > 1 ? ` - ${waitingCount} orders waiting` : ""}</p>
      <h1>Medicine available?</h1>
      ${MN.countdownHtml(order)}${MN.scenarioBanner(order, true)}
      ${MN.itemsTable(order)}
      <p><strong>${MN.escape(order.customer.name)}</strong><br>
      ${MN.escape(order.customer.address)}${
        order.customer.notes ? `<br><span class="muted">Notes: ${MN.escape(order.customer.notes)}</span>` : ""}</p>
      ${order.requires_prescription ? `<p class="pickup"><strong>Prescription order.</strong>
        Scanner: ${MN.escape(order.prescription?.verdict || "")}
        ${order.prescription?.ai_enabled ? "(AI checks ran)" : "(AI off - manual verification)"}.
        You will see the prescription only if your shop accepts, and you must
        verify it before a rider is called.</p>` : ""}
      <p class="muted small">Accepting means the medicine is available at your shop
        at the catalog price above. A rider will come to your shop to pick it up.
        The first pharmacy to accept gets the order.</p>
      <p id="alert-error" class="error" role="alert" hidden></p>
      <div class="alert-actions">
        <button class="btn btn-primary btn-big" id="alert-accept" type="button">Accept</button>
        <button class="btn btn-danger btn-big" id="alert-decline" type="button">Do Not Accept</button>
      </div>
    </div>`;
  overlay.hidden = false;
  startRinging();

  async function act(action, button) {
    overlay.querySelectorAll("button").forEach((b) => { b.disabled = true; });
    button.textContent = action === "accept" ? "Accepting..." : "Closing...";
    try {
      await MN.api(`/api/pharmacy/orders/${order.id}/${action}`, { method: "POST" });
      stopAlert();
    } catch (err) {
      // e.g. another pharmacy accepted first: say so, then move on.
      MN.showError(document.getElementById("alert-error"), err.message);
      clearInterval(ringTimer); ringTimer = null;
      if (navigator.vibrate) navigator.vibrate(0);
      alertHoldUntil = Date.now() + 1800;
      setTimeout(() => { stopAlert(); refresh(); }, 1800);
      return;
    }
    refresh();
  }
  document.getElementById("alert-accept").addEventListener("click", (e) => act("accept", e.target));
  document.getElementById("alert-decline").addEventListener("click", (e) => act("decline", e.target));
}

function prescriptionPanel(order) {
  const rx = order.prescription;
  if (!rx || !rx.image_url) return "";
  const x = rx.extraction;
  const fields = x ? `<table class="rows">
      <tr><td>Doctor</td><td>${MN.escape(x.doctor_name || "-")}</td></tr>
      <tr><td>Registration no.</td><td>${MN.escape(x.registration_number || "-")}</td></tr>
      <tr><td>Patient</td><td>${MN.escape(x.patient_name || "-")}</td></tr>
      <tr><td>Date</td><td>${MN.escape(x.date || "-")}</td></tr>
      <tr><td>Signature/stamp</td><td>${x.signature_or_stamp ? "Visible" : "Not visible"}</td></tr>
      ${x.repeat_instruction ? `<tr><td>Repeat instruction</td><td>${MN.escape(x.repeat_instruction)}</td></tr>` : ""}
      </table>
      <p class="small">Written medicines: ${(x.medicines || []).map((m) =>
        MN.escape([m.name, m.strength, m.dosage, m.quantity_or_duration].filter(Boolean).join(" "))).join("; ")}</p>`
    : '<p class="muted small">AI extraction is OFF - read the prescription yourself.</p>';
  return `<div class="prescription">
    <strong>Prescription - only your shop can see this</strong>
    <p class="muted small">Scanner: ${MN.escape(rx.verdict)} - risk score ${rx.risk_score}/60.
      No scanner is 100%; your verification is the real gate.</p>
    <img src="${MN.escape(rx.image_url)}" alt="Prescription photo">
    ${fields}
    <p class="small">Check the doctor in the official
      <a target="_blank" rel="noopener" href="${MN.escape(rx.nmc_register_url)}">NMC Indian Medical Register</a>
      (registration number + state council). There is no official doctor API.</p>
    ${(rx.signals || []).length ? `<p class="muted small">Image signals: ${
      rx.signals.map((v) => MN.escape(v.detail)).join("; ")}</p>` : ""}
    ${order.status === "VERIFYING_PRESCRIPTION" ? `
      <label>Rejection reason (only if rejecting)
        <input id="rx-reason-${order.id}" maxlength="300" data-draft="rx:${order.id}:reason"
          value="${MN.escape(MN.draft(`rx:${order.id}:reason`))}"></label>
      <div class="actions">
        <button class="btn btn-primary" data-rx="verify-prescription" data-order="${order.id}">Verify prescription - call rider</button>
        <button class="btn btn-danger" data-rx="reject-prescription" data-order="${order.id}">Reject prescription</button>
      </div>` : rx.verified ? '<p class="free-note">Prescription verified by your shop.</p>' : ""}
  </div>`;
}

/* MediNearby Verification (pharmacy side). The rider scans the exact pack
   at the counter and reads the expiry printed on it. A barcode MediNearby
   already knows goes straight to the customer; a new one stops here first,
   because only the shopkeeper holding the pack can say it is that
   medicine. The customer must still accept before pickup. */
function verificationPanel(order) {
  const v = order.verification;
  const state = v?.state || "not_started";
  if (state === "not_started")
    return order.status === "RIDER_ASSIGNED" ? `<div class="verification">
      <h3>MediNearby Verification</h3>
      <p class="muted small">When the rider arrives, they will scan the barcode of
        the exact pack and read the expiry printed on it. The customer checks those
        details and has 3 minutes to confirm.</p></div>` : "";
  if (state === "awaiting_pharmacy") {
    const all = v.items || [];
    const unknown = all.filter((i) => !i.barcode_matched && !i.pharmacy_confirmed);
    return `<div class="verification verify-action" data-pharm-verify="${order.id}">
      <h3>MediNearby Verification - please confirm this barcode</h3>
      <p>The rider scanned this pack at your counter, but this barcode is not in
        MediNearby's records for this medicine yet. Please look at the pack in your
        hand: is this barcode really this medicine?</p>
      ${MN.verificationItemsHtml(order, { items: unknown.length ? unknown : all })}
      ${unknown.length && unknown.length < all.length
        ? '<p class="muted small">The other medicines in this order matched their barcodes already.</p>' : ""}
      <label>If it is not, tell us why
        <input data-pharm-reason maxlength="300" data-draft="pharm-verify:${order.id}:reason"
          value="${MN.escape(MN.draft(`pharm-verify:${order.id}:reason`))}"
          placeholder="For example: that barcode is a different strength"></label>
      <p class="error" data-pharm-error role="alert" hidden></p>
      <div class="actions">
        <button class="btn btn-primary" type="button" data-verify-confirm="${order.id}">Yes, this barcode is this medicine</button>
        <button class="btn btn-danger" type="button" data-verify-refuse="${order.id}">No, do not use this pack</button>
      </div>
      <p class="muted small">Confirming sends the medicine, barcode and expiry to the
        customer, who then has 3 minutes to confirm it.</p>
    </div>`;
  }
  const note = {
    awaiting_customer: "The customer is checking the medicine, barcode and expiry the rider scanned (3 minutes).",
    timed_out: "The customer did not respond within 3 minutes. This is not an acceptance; the rider may leave for delivery.",
    accepted: `&#10003; The customer accepted this exact pack${v.accepted_at ? ` at ${MN.time(v.accepted_at)}` : ""}.`,
    rejected: `That pack was not accepted${v.rejection_reason ? ` - reason: ${MN.escape(v.rejection_reason)}` : ""}. Please give the rider another pack to verify.`,
  }[state] || "";
  return `<div class="verification"><h3>MediNearby Verification</h3>
    <p class="${state === "accepted" ? "verify-tick" : "small"}">${note}</p>
    ${MN.verifyTimerHtml(order)}${MN.verificationItemsHtml(order)}</div>`;
}

let lastMineSignature = "";
MN.dashboard("pharmacy", (orders, refresh, data) => {
  window.mnPharmacyRefresh = refresh;
  if (data && typeof data.alerts_enabled === "boolean") alertsEnabled = data.alerts_enabled;
  paintAlerts();
  if (Date.now() < alertHoldUntil) return;
  const proposals = orders.filter((o) => o.status === "SEARCHING");
  const mine = orders.filter((o) => o.status !== "SEARCHING");

  if (alertsEnabled && proposals.length) showProposal(proposals[0], proposals.length, refresh);
  else stopAlert();
  const quiet = alertsEnabled ? [] : proposals;  // off: visible, never ringing
  const quietHtml = quiet.map((order) => MN.orderCard(order, `
    <p class="alerts-off"><strong>Alerts are off</strong> - new order, shown quietly.</p>
    <div class="actions">
      <button class="btn btn-primary" data-proposal="accept" data-order="${order.id}">Accept</button>
      <button class="btn btn-danger" data-proposal="decline" data-order="${order.id}">Do Not Accept</button>
    </div>`)).join("");

  const container = document.getElementById("orders");
  // Do not re-render (and reload the prescription image / wipe a typed
  // reason) every poll when nothing changed.
  const signature = `${alertsEnabled}:${quiet.map((o) => o.id).join(",")}|` + mine.map((o) =>
    `${o.id}:${o.status}:${o.rider_name}:${o.delay ? (o.delay.past_promise ? "D" : "L") : ""}:${o.cancel_reason}:${o.verification?.state}:${o.verification?.round}:${o.verification?.submitted_at}:${o.verification?.rejection_reason}:${o.delivery_failure?.reason}`).join("|");
  if (signature === lastMineSignature && (mine.length || quiet.length)) return;
  lastMineSignature = signature;
  if (!mine.length && !quiet.length) {
    container.innerHTML = '<p class="muted">No accepted orders yet. New customer ' +
      (alertsEnabled ? "orders will ring full-screen here automatically.</p>"
                     : "orders will appear here quietly - alerts are off.</p>");
    return;
  }
  container.innerHTML = quietHtml + mine.map((order) => {
    let actions = "";
    if (order.status === "VERIFYING_PRESCRIPTION") {
      actions = '<span class="muted">Verify the prescription below before a rider is called.</span>';
    } else if (order.status === "PRESCRIPTION_REJECTED") {
      actions = '<span class="muted">Prescription rejected by your shop. Order closed.</span>';
    } else if (order.status === "ACCEPTED") {
      actions = '<span class="muted">Accepted by your shop - sent to the riders. ' +
        "Please keep the medicine ready for pickup.</span>";
    } else if (order.status === "RIDER_ASSIGNED") {
      actions = '<span class="muted">Rider is coming to your shop.</span>';
    } else if (order.status === "PICKED_UP") {
      actions = '<span class="muted">Rider has picked it up - it can no longer be cancelled.</span>';
    } else if (order.status === "DELIVERY_FAILED") {
      actions = '<span class="muted">The rider could not complete this delivery and should return the medicine to your shop.</span>';
    } else if (order.status === "CANCELLED") {
      actions = '<span class="muted">Order closed. Nothing to prepare.</span>';
    }
    if (order.pharmacy_can_cancel) {
      actions += `<div class="actions"><button class="btn btn-danger"
        data-cancel="${order.id}">Cancel - cannot complete this order</button></div>
        <p class="muted small">Another linked pharmacy is asked instead if one is
        left; the customer is shown your reason.</p>`;
    }
    return MN.orderCard(order, prescriptionPanel(order) + verificationPanel(order) + actions);
  }).join("");
  mnTickCountdowns();
  MN.bindDrafts(container); // typed reasons survive a poll re-render
  container.querySelectorAll("[data-verify-confirm], [data-verify-refuse]").forEach((button) =>
    button.addEventListener("click", async () => {
      const confirm = button.hasAttribute("data-verify-confirm");
      const id = confirm ? button.dataset.verifyConfirm : button.dataset.verifyRefuse;
      const box = button.closest("[data-pharm-verify]");
      const reason = box.querySelector("[data-pharm-reason]").value.trim();
      const error = box.querySelector("[data-pharm-error]");
      if (!confirm && reason.length < 3) {
        MN.showError(error, "Please write a short reason, so the rider knows which pack to take instead.");
        return;
      }
      if (!window.confirm(confirm
        ? "Confirm this barcode is this medicine? The customer will then be asked to accept the pack."
        : "Refuse this pack? The rider will be asked to verify another pack.")) return;
      box.querySelectorAll("button").forEach((b) => { b.disabled = true; });
      try {
        await MN.api(`/api/pharmacy/orders/${id}/verification/confirm`, { method: "POST",
          body: confirm ? { confirm: true } : { confirm: false, reason } });
        MN.clearDrafts(`pharm-verify:${id}:`);
        lastMineSignature = "";
      } catch (err) {
        MN.showError(error, err.message); // form and reason stay as typed
        box.querySelectorAll("button").forEach((b) => { b.disabled = false; });
        return;
      }
      refresh();
    }));
  container.querySelectorAll("[data-proposal]").forEach((button) =>
    button.addEventListener("click", async () => {
      button.disabled = true;
      try { await MN.api(`/api/pharmacy/orders/${button.dataset.order}/${button.dataset.proposal}`,
                         { method: "POST" }); lastMineSignature = ""; }
      catch (err) { MN.showError(document.getElementById("dash-error"), err.message); }
      refresh();
    }));
  container.querySelectorAll("[data-cancel]").forEach((button) =>
    button.addEventListener("click", async () => {
      const reason = window.prompt(
        "Reason for cancelling (the customer sees this), e.g. medicine just went out of stock:");
      if (!reason || reason.trim().length < 3) return;
      button.disabled = true;
      try {
        await MN.api(`/api/pharmacy/orders/${button.dataset.cancel}/cancel`,
                     { method: "POST", body: { reason } });
        lastMineSignature = "";
      } catch (err) {
        MN.showError(document.getElementById("dash-error"), err.message);
        button.disabled = false; return;
      }
      refresh();
    }));
  container.querySelectorAll("[data-rx]").forEach((button) =>
    button.addEventListener("click", async () => {
      button.disabled = true;
      const reason = document.getElementById(`rx-reason-${button.dataset.order}`)?.value || "";
      try {
        await MN.api(`/api/pharmacy/orders/${button.dataset.order}/${button.dataset.rx}`,
                     { method: "POST", body: { reason } });
        lastMineSignature = "";
      } catch (err) {
        MN.showError(document.getElementById("dash-error"), err.message);
        button.disabled = false; return;
      }
      refresh();
    }));
}, stopAlert);
