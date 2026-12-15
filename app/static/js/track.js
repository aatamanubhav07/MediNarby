"use strict";
/* Customer live tracking: status timeline + home, shop and rider pins.
   Polls the server every 3 seconds. While the order is SEARCHING no shop
   is shown (none has accepted yet); the green shop pin appears only when
   a pharmacy accepts, and the rider pin moves with real GPS updates. */

(async function () {
  // /track/<private token> or /orders/<id> from My orders. Either way the
  // server requires this customer's login and checks the order is theirs.
  const parts = window.location.pathname.split("/").filter(Boolean);
  const endpoint = parts[0] === "orders"
    ? `/api/customer/orders/${encodeURIComponent(parts[1])}`
    : `/api/track/${encodeURIComponent(parts[1] || "")}`;
  const $ = (id) => document.getElementById(id);
  const STEPS = ["SEARCHING", "ACCEPTED", "RIDER_ASSIGNED", "PICKED_UP", "DELIVERED"];
  const RX_STEPS = ["SEARCHING", "VERIFYING_PRESCRIPTION", "ACCEPTED",
                    "RIDER_ASSIGNED", "PICKED_UP", "DELIVERED"];
  let map = null, shopMarker = null, riderMarker = null, timer = null;
  let fittedFor = "";

  const config = await MN.api("/api/config").catch(() => null);

  function subtitle(order) {
    if (order.outcome) return order.outcome.message;
    if (order.status === "DELIVERY_FAILED")
      return "The rider could not complete this delivery" +
        (order.delivery_failure?.reason ? ` - ${order.delivery_failure.reason}` : "") +
        ". Nothing has been charged.";
    if (order.delivery) return order.delivery.message;
    if (order.status === "VERIFYING_PRESCRIPTION")
      return `${order.pharmacy ? order.pharmacy.name : "The pharmacy"} accepted your ` +
             "order and the pharmacist is verifying your prescription. A rider " +
             "is called only after that check.";
    if (order.status === "SEARCHING")
      return "Your order has been sent to the linked pharmacies near you. " +
             "The first one with your medicine will accept it - this page " +
             "updates by itself.";
    const shop = order.pharmacy ? ` - ${order.pharmacy.name}` : "";
    const rider = order.rider_name ? ` - Rider: ${order.rider_name}` : "";
    return `${MN.statusLabel[order.status] || order.status}${shop}${rider}`;
  }

  function render(order) {
    $("track-title").textContent = `Order ${order.code}`;
    $("track-subtitle").textContent = subtitle(order);
    /* An end-moment change (the pharmacy or rider dropping out and the
       order being sent out again) is a headline, never fine print: the
       server's activity notice is already a full card, and a recorded
       pharmacy/rider change gets its own banner with the server's detail. */
    const changed = [...order.events].reverse().find((e) =>
      (e.status === "PHARMACY_CHANGED" && order.status === "SEARCHING") ||
      (e.status === "RIDER_CHANGED" && order.status === "ACCEPTED"));
    const rebroadcast = changed ? `<div class="scenario scenario-delay rebroadcast">
      <strong>${changed.status === "PHARMACY_CHANGED"
        ? "We are asking another pharmacy" : "We are finding another rider"}</strong>
      <p>${MN.escape(changed.detail || (changed.status === "PHARMACY_CHANGED"
        ? "The first pharmacy could not complete your order, so it has been sent to the other linked pharmacies. You do not need to order again."
        : "The first rider could not do this delivery, so another rider is being found. You do not need to order again."))}
      <br><span class="small">Changed at ${MN.time(changed.at)} - this page updates by itself.</span></p></div>` : "";
    $("scenario").innerHTML = MN.countdownHtml(order, true)
      + (rebroadcast && !order.delay && !order.outcome
          ? rebroadcast : MN.scenarioBanner(order) + rebroadcast);
    mnTickCountdowns();
    renderVerification(order);
    renderCancel(order);

    const eventTime = Object.fromEntries(order.events.map((e) => [e.status, e.at]));
    const steps = order.requires_prescription ? RX_STEPS : STEPS;
    const current = steps.indexOf(order.status);
    $("timeline").innerHTML = ((order.outcome || order.status === "DELIVERY_FAILED")
      ? `<li class="done"><span class="dot"></span>Sent to linked pharmacies${
           eventTime.SEARCHING ? `<time>${MN.time(eventTime.SEARCHING)}</time>` : ""}</li>
         <li class="done"><span class="dot"></span>${MN.statusLabel[order.status]}${
           eventTime[order.status] ? `<time>${MN.time(eventTime[order.status])}</time>` : ""}</li>`
      : steps.map((step, i) => `
        <li class="${i <= current ? "done" : ""} ${i === current ? "current" : ""}">
          <span class="dot"></span>${step === "ACCEPTED" && order.pharmacy
            ? `Accepted by ${MN.escape(order.pharmacy.name)}` : MN.statusLabel[step]}
          ${eventTime[step] ? `<time>${MN.time(eventTime[step])}</time>` : ""}
        </li>`).join(""));

    $("order-summary").innerHTML = `<h2>Order summary</h2>${MN.itemsTable(order)}
      ${order.pharmacy ? `<p class="muted small">Pharmacy: ${MN.escape(order.pharmacy.name)}<br>
        ${MN.escape(order.pharmacy.address)}</p>` : ""}
      ${order.scheduled ? `<p class="pickup small"><strong>Scheduled meds:</strong>
        ${order.scheduled.repeat_every_days ? `every ${order.scheduled.repeat_every_days} days` : ""}
        ${order.scheduled.next_date ? ` - next ${MN.escape(order.scheduled.next_date)}` : ""}<br>
        <span class="muted">${MN.escape(order.scheduled.note)}</span></p>` : ""}
      <p class="muted small">${MN.escape(order.payment_note)}<br>
      Deliver to: ${MN.escape(order.customer.address)}<br>
      This order is also in <a href="/orders">My orders</a>.</p>
      <h3>Order history</h3>
      <ol class="history">${order.events.map((e) => `<li>
        <strong>${MN.escape(MN.statusLabel[e.status] || e.status)}</strong>
        <time>${MN.time(e.at)}</time>
        ${e.detail ? `<br><span class="muted small">${MN.escape(e.detail)}</span>` : ""}
      </li>`).join("")}</ol>`;

    if (typeof L === "undefined") { // map library blocked: status still works
      $("map-note").textContent = "Map could not load on this connection - live status above is up to date.";
      if (["DELIVERED", "DELIVERY_FAILED"].includes(order.status) || order.outcome) clearInterval(timer);
      return;
    }
    if (!map) {
      const c = order.customer_location || order.pharmacy || order.rider_location
        || config?.map_center || { lat: 28.8955, lng: 76.6066 };
      map = MN.makeMap("map", c.lat, c.lng);
      if (order.customer_location)  // pin is optional; address may be all we have
        MN.pin(map, order.customer_location.lat, order.customer_location.lng,
               "Delivery location", "#b3261e");
    }
    if (order.pharmacy && !shopMarker) {
      shopMarker = MN.pin(map, order.pharmacy.lat, order.pharmacy.lng,
                          MN.escape(order.pharmacy.name), "#0b6e4f");
    }
    if (order.rider_location) {
      const { lat, lng } = order.rider_location;
      if (riderMarker) riderMarker.setLatLng([lat, lng]);
      else riderMarker = MN.pin(map, lat, lng, "Your rider", "#1558b0");
    }
    $("map-note").textContent = order.gps_stale
      ? `Rider location not updated for ${order.gps_age_minutes} min - the blue pin is the last known position, not live.`
      : order.rider_location
      ? "Blue pin: rider (live). Green: pharmacy." + (order.customer_location ? " Red: you." : " No delivery pin - the rider has your address.")
      : ["RIDER_ASSIGNED", "PICKED_UP"].includes(order.status)
        ? "Waiting for the rider's phone to share its location..."
        : order.pharmacy
          ? "Green pin: your pharmacy. The rider appears here after accepting."
          : "The pharmacy appears here as soon as one accepts your order.";

    // Re-frame the map when a new pin (shop, then rider) first appears.
    const points = order.customer_location
      ? [[order.customer_location.lat, order.customer_location.lng]] : [];
    if (order.pharmacy) points.push([order.pharmacy.lat, order.pharmacy.lng]);
    if (order.rider_location) points.push([order.rider_location.lat, order.rider_location.lng]);
    const key = String(points.length);
    if (key !== fittedFor) {
      fittedFor = key;
      if (points.length > 1) map.fitBounds(points, { padding: [40, 40], maxZoom: 15 });
    }
    if (["DELIVERED", "DELIVERY_FAILED"].includes(order.status) || order.outcome) clearInterval(timer);
  }

  /* MediNearby Verification (customer side): the rider scans the exact
     pack at the shop and reads the expiry printed on it; nothing is picked
     up until the customer accepts that pack here. Rendered only when the
     verification actually changes, so a poll never wipes a typed reason. */

  /* Pharmacy-style full-screen ringing alert for the 3-minute check.
     Sound needs a prior tap in most browsers (we unlock on any tap);
     the visual alert and vibration work regardless. Sound stops after
     a minute, on an answer, on timeout, or on "Check below". */
  let verifyCtx = null, verifyRing = null, verifyAlarmFor = "", verifyDismissed = "";
  document.addEventListener("pointerdown", () => {
    try { verifyCtx = verifyCtx || new (window.AudioContext || window.webkitAudioContext)();
          verifyCtx.resume(); } catch {}
  }, { once: true });
  function stopVerifyRing() {
    clearInterval(verifyRing); verifyRing = null;
    if (navigator.vibrate) navigator.vibrate(0);
  }
  function hideVerifyAlarm() {
    stopVerifyRing(); verifyAlarmFor = "";
    const o = $("verify-alert"); if (o) { o.hidden = true; o.innerHTML = ""; }
  }
  function verifyAlarm(order) {
    const v = order.verification;
    const key = `${order.id}:${v?.round}:${v?.ready_at}`;
    if (v?.state !== "awaiting_customer" || order.status !== "RIDER_ASSIGNED"
        || verifyDismissed === key) { if (v?.state !== "awaiting_customer") hideVerifyAlarm(); return; }
    if (verifyAlarmFor === key) return;
    verifyAlarmFor = key;
    const o = $("verify-alert");
    o.innerHTML = `<div class="alert-card">
      <p class="alert-kicker">MediNearby Verification - order ${MN.escape(order.code)}</p>
      <h1>Is this your medicine?</h1>
      ${MN.verifyTimerHtml(order)}
      <p>Your rider scanned this exact pack at ${order.pharmacy ? MN.escape(order.pharmacy.name) : "the pharmacy"}.
        Please confirm within 3 minutes. If you do not respond, the rider may
        leave for delivery - silence is never recorded as your acceptance.</p>
      ${MN.verificationItemsHtml(order, { showShop: true })}
      <label>If it is not correct, tell us why
        <input id="verify-alert-reason" maxlength="300"
          placeholder="For example: expiry is too near"></label>
      <p id="verify-alert-error" class="error" role="alert" hidden></p>
      <div class="alert-actions">
        <button class="btn btn-primary btn-big" id="verify-alert-accept" type="button">Confirm - this is correct</button>
        <button class="btn btn-danger btn-big" id="verify-alert-reject" type="button">Not correct</button>
        <button class="btn btn-ghost" id="verify-alert-later" type="button">Stop sound - check below</button>
      </div></div>`;
    o.hidden = false;
    const ring = () => {
      if (verifyCtx && verifyCtx.state === "running") [880, 1174, 880].forEach((hz, i) => {
        const osc = verifyCtx.createOscillator(), g = verifyCtx.createGain();
        const t = verifyCtx.currentTime + i * 0.45;
        osc.frequency.value = hz;
        g.gain.setValueAtTime(0.0001, t);
        g.gain.exponentialRampToValueAtTime(0.35, t + 0.02);
        g.gain.exponentialRampToValueAtTime(0.0001, t + 0.35);
        osc.connect(g).connect(verifyCtx.destination); osc.start(t); osc.stop(t + 0.4);
      });
      if (navigator.vibrate) navigator.vibrate([350, 150, 350, 150, 350]);
    };
    ring(); verifyRing = setInterval(ring, 2200);
    setTimeout(stopVerifyRing, 60000);  // never ring forever
    async function decide(accept) {
      const reason = $("verify-alert-reason").value.trim();
      if (!accept && reason.length < 3)
        return MN.showError($("verify-alert-error"), "Please write a short reason first.");
      try {
        await MN.api(`/api/customer/orders/${order.id}/verification`, { method: "POST",
          body: accept ? { accept: true } : { accept: false, reason } });
      } catch (err) { return MN.showError($("verify-alert-error"), err.message); }
      hideVerifyAlarm(); verificationFor = ""; refresh();
    }
    $("verify-alert-accept").addEventListener("click", () => decide(true));
    $("verify-alert-reject").addEventListener("click", () => decide(false));
    $("verify-alert-later").addEventListener("click", () => {
      verifyDismissed = key; hideVerifyAlarm();
      $("verification-box").scrollIntoView({ block: "start" });
    });
  }
  let verificationFor = "";
  function renderVerification(order) {
    const v = order.verification;
    const state = v?.state || "not_started";
    verifyAlarm(order);
    const key = [order.id, order.status, state, v?.round, v?.submitted_at,
                 v?.rejection_reason, v?.accepted_at, order.pharmacy?.name].join(":");
    if (key === verificationFor) return;
    verificationFor = key;
    const box = $("verification-box");
    const head = `<p class="section-kicker">MediNearby Verification</p>`;
    const items = MN.verificationItemsHtml(order, { showShop: true });
    if (state === "not_started") {
      box.innerHTML = order.status === "RIDER_ASSIGNED" ? `<section class="card verification-card">
        ${head}<h2>Your rider will verify the exact pack</h2>
        <p class="muted">At the pharmacy, the rider scans the barcode of your pack
          and reads the expiry printed on it. You will check those details here,
          and you will have 3 minutes to confirm it.</p></section>` : "";
      return;
    }
    if (state === "awaiting_pharmacy") {
      box.innerHTML = `<section class="card verification-card">${head}
        <h2>The pharmacy is confirming the barcode</h2>
        <p class="muted">Your rider has scanned the pack. This barcode is new to
          MediNearby for this medicine, so the shopkeeper is confirming it is the
          right medicine first. You will be asked to check it next.</p>
        ${items}</section>`;
      return;
    }
    if (state === "rejected") {
      box.innerHTML = `<section class="card verification-card">${head}
        <h2>That pack was not accepted</h2>
        <div class="scenario scenario-bad"><p>${v.rejection_reason
          ? `Reason: ${MN.escape(v.rejection_reason)}<br>` : ""}
          ${order.status === "RIDER_ASSIGNED"
            ? "Your rider is asking the pharmacy for another pack and will verify it here. You do not need to order again."
            : "This order is no longer being verified."}</p></div>
        ${items}</section>`;
      return;
    }
    if (state === "accepted") {
      box.innerHTML = `<section class="card verification-card verify-accepted">${head}
        <h2>&#10003; Medicine verified</h2>
        <p class="muted">You accepted this exact pack${v.accepted_at
          ? ` at ${MN.time(v.accepted_at)}` : ""}. The barcode was scanned at the
          pharmacy and the expiry below is the one printed on the pack.</p>
        ${items}</section>`;
      return;
    }
    if (state === "timed_out" && order.status !== "RIDER_ASSIGNED") {
      box.innerHTML = `<section class="card verification-card">${head}
        <h2>Verification time was over</h2>
        <p class="muted">You did not respond within 3 minutes, so the rider
          could leave for delivery. This was not recorded as your
          acceptance. The scanned details are below.</p>
        ${items}</section>`;
      return;
    }
    if (state !== "awaiting_customer" && state !== "timed_out") {
      // A verification state this page does not know: show the details we
      // have and wait for the next poll, never an accept button.
      box.innerHTML = `<section class="card verification-card">${head}
        <h2>Verification in progress</h2>
        <p class="muted">Your medicine is being verified at the pharmacy.
          This page updates by itself.</p>
        ${items}</section>`;
      return;
    }
    // awaiting_customer (or a late answer before pickup).
    const late = state === "timed_out";
    box.innerHTML = `<section class="card verification-card verify-action">${head}
      <h2>${late ? "Verification time is over" : "Check your medicine before pickup"}</h2>
      ${MN.verifyTimerHtml(order)}
      <p>${late
        ? "You did not respond within 3 minutes, so your rider may leave the pharmacy for delivery. This is not recorded as your acceptance. Until pickup you can still confirm, or say it is not correct."
        : `Your rider is at ${order.pharmacy ? MN.escape(order.pharmacy.name) : "the pharmacy"} and has scanned the exact pack below. Please check the medicine, salt and expiry within 3 minutes. If you do not respond in time, the rider may leave for delivery.`}</p>
      ${items}
      <label>If it is not acceptable, tell us why
        <input id="verify-reason" maxlength="300" data-draft="cust-verify:${order.id}:reason"
          value="${MN.escape(MN.draft(`cust-verify:${order.id}:reason`))}"
          placeholder="For example: expiry is too near, or wrong medicine"></label>
      <p id="verify-error" class="error" role="alert" hidden></p>
      <div class="actions">
        <button class="btn btn-primary" id="verify-accept" type="button">Confirm - this is correct</button>
        <button class="btn btn-danger" id="verify-reject" type="button">Not correct</button>
      </div>
      <p class="muted small">Not acceptable sends the rider back to the counter for
        another pack. ${MN.noChargeNote(order)}</p>
    </section>`;
    MN.bindDrafts(box);
    async function decide(accept, button) {
      const reason = $("verify-reason").value.trim();
      if (!accept && reason.length < 3) {
        MN.showError($("verify-error"),
          "Please write a short reason, so the rider and pharmacy know what to change.");
        $("verify-reason").focus();
        return;
      }
      if (!accept && !window.confirm("Send the rider back for another pack?")) return;
      box.querySelectorAll("button").forEach((b) => { b.disabled = true; });
      button.textContent = accept ? "Accepting..." : "Sending...";
      try {
        await MN.api(`/api/customer/orders/${order.id}/verification`, { method: "POST",
          body: accept ? { accept: true } : { accept: false, reason } });
      } catch (err) {
        MN.showError($("verify-error"), err.message); // form and reason stay as typed
        box.querySelectorAll("button").forEach((b) => { b.disabled = false; });
        button.textContent = accept ? "Confirm - this is correct" : "Not correct";
        return;
      }
      MN.clearDrafts(`cust-verify:${order.id}:`);
      verificationFor = "";
      refresh();
    }
    $("verify-accept").addEventListener("click", (e) => decide(true, e.target));
    $("verify-reject").addEventListener("click", (e) => decide(false, e.target));
  }

  let cancelFor = "";
  function renderCancel(order) {
    const key = `${order.id}:${order.status}`;
    if (key === cancelFor) return; // never wipe a half-typed reason on a poll
    cancelFor = key;
    const box = $("cancel-box");
    if (order.customer_can_cancel) {
      box.innerHTML = `<section class="card"><h2>Cancel this order</h2>
        <p class="muted small">You can cancel any time before the rider picks up
          the medicine. ${MN.noChargeNote(order)}</p>
        <label>Reason (optional)<input id="cancel-reason" maxlength="300"></label>
        <div class="actions"><button class="btn btn-danger" id="cancel-order"
          type="button">Cancel order</button></div></section>`;
      $("cancel-order").addEventListener("click", async (event) => {
        if (!window.confirm("Cancel this order?")) return;
        event.target.disabled = true;
        try {
          await MN.api(`/api/customer/orders/${order.id}/cancel`, { method: "POST",
            body: { reason: $("cancel-reason").value } });
          cancelFor = "";
        } catch (err) { MN.showError($("track-error"), err.message); }
        refresh();
      });
    } else if (order.status === "PICKED_UP") {
      box.innerHTML = `<section class="card"><p class="muted">The rider has already
        picked up your medicine, so this order can no longer be cancelled here.</p></section>`;
    } else box.innerHTML = "";
  }

  async function refresh() {
    try {
      const { order } = await MN.api(endpoint);
      MN.showError($("track-error"), "");
      render(order);
    } catch (err) {
      MN.showError($("track-error"), err.message);
      if (err.status === 404) clearInterval(timer);
    }
  }
  await refresh();
  timer = setInterval(refresh, 3000);
})();
