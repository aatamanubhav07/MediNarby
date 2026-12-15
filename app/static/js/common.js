"use strict";
/* Shared helpers for all MediNearby pages. */

const MN = {
  async api(path, options = {}) {
    const response = await fetch(path, {
      headers: { "Content-Type": "application/json", "X-Requested-With": "MediNearby" },
      ...options,
      body: options.body ? JSON.stringify(options.body) : undefined,
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const error = new Error(data.error || "Something went wrong. Please try again.");
      error.status = response.status;
      error.code = data.code || "";
      throw error;
    }
    return data;
  },

  rupees(paise) {
    return "Rs. " + (paise / 100).toLocaleString("en-IN", {
      minimumFractionDigits: paise % 100 ? 2 : 0, maximumFractionDigits: 2,
    });
  },

  escape(value) {
    return String(value ?? "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  },

  time(isoString) {
    return new Date(isoString).toLocaleTimeString("en-IN",
      { hour: "numeric", minute: "2-digit" });
  },

  statusLabel: {
    SEARCHING: "Sent to linked pharmacies", ACCEPTED: "Accepted by pharmacy",
    VERIFYING_PRESCRIPTION: "Pharmacist verifying prescription",
    RIDER_ASSIGNED: "Rider assigned", PICKED_UP: "On the way",
    DELIVERED: "Delivered", UNAVAILABLE: "Not available nearby",
    PRESCRIPTION_REJECTED: "Prescription not accepted",
    TIMED_OUT: "No pharmacy accepted in time", CANCELLED: "Cancelled",
    PHARMACY_CHANGED: "Pharmacy changed", RIDER_CHANGED: "Rider changed",
    DELIVERY_FAILED: "Delivery failed",
  },

  /* Half-typed form values, kept across the 3-second polls. A re-render
     (delay flag, another order changing) restores them instead of wiping
     what the rider / shopkeeper / customer just typed. */
  drafts: {},
  draft(key, fallback = "") {
    return key in MN.drafts ? MN.drafts[key] : fallback;
  },
  bindDrafts(container) {
    container.querySelectorAll("[data-draft]").forEach((field) => {
      const save = () => { MN.drafts[field.dataset.draft] = field.value; };
      field.addEventListener("input", save);
      field.addEventListener("change", save);
    });
  },
  clearDrafts(prefix) {
    Object.keys(MN.drafts).forEach((k) => { if (k.startsWith(prefix)) delete MN.drafts[k]; });
  },

  /* "2027-03" (as printed on the pack, month precision) -> "March 2027". */
  expiryLabel(expiry) {
    const m = /^(\d{4})-(\d{2})/.exec(String(expiry || ""));
    if (!m) return expiry || "-";
    return new Date(Number(m[1]), Number(m[2]) - 1, 1)
      .toLocaleDateString("en-IN", { month: "long", year: "numeric" });
  },

  /* MediNearby Verification: the rider scans the pack barcode at the shop
     and reads the expiry printed on the pack; the customer accepts that
     exact pack before pickup. verification may be missing on old orders. */
  verificationBadge(order) {
    const v = order.verification;
    if (!v || v.state === "not_started") return "";
    const label = {
      awaiting_pharmacy: "Verification in progress",
      awaiting_customer: "Action needed: check your medicine",
      rejected: "Pack not accepted - checking another",
      accepted: "\u2713 Medicine verified",
      timed_out: "Verification time over - rider may leave",
    }[v.state];
    return label ? `<span class="badge verify-badge verify-${MN.escape(v.state)}">${label}</span>` : "";
  },

  /* 3-minute customer clock, from the server's seconds_left. */
  verifyTimerHtml(order) {
    const v = order.verification;
    if (!v || v.state !== "awaiting_customer" || v.seconds_left == null) return "";
    return `<p class="verify-timer" data-verify-timer data-left="${v.seconds_left}"
      data-received="${Date.now()}"></p>`;
  },

  verificationItemsHtml(order, { showShop = false, items = null } = {}) {
    const list = items || order.verification?.items || [];
    return list.map((i) => `<div class="verify-item">
      <p class="verify-name"><strong>${MN.escape(i.name)}</strong> &times; ${i.quantity}
        ${i.dosage_form ? `<span class="muted small">${MN.escape(i.dosage_form)}</span>` : ""}</p>
      ${i.salt ? `<p class="muted small">Salt: ${MN.escape(i.salt)}</p>` : ""}
      <p class="${i.barcode_matched || i.pharmacy_confirmed ? "verify-tick" : "small"}">${
        i.barcode_matched ? "\u2713 Barcode matched this medicine"
        : i.pharmacy_confirmed ? "\u2713 Barcode confirmed by the pharmacy"
        : "Barcode scanned at the shop"}${i.barcode
          ? ` <span class="muted small">(${MN.escape(i.barcode)})</span>` : ""}</p>
      <p>Expiry: <strong>${MN.escape(MN.expiryLabel(i.expiry))}</strong>${
        i.batch ? ` &middot; Batch: ${MN.escape(i.batch)}` : ""}</p>
      ${i.near_expiry ? `<p class="near-expiry" role="alert">Near expiry - this pack
        expires in ${MN.escape(MN.expiryLabel(i.expiry))}. Please check this date
        carefully.</p>` : ""}
      ${showShop && order.pharmacy ? `<p class="muted small">Pharmacy: ${
        MN.escape(order.pharmacy.name)}</p>` : ""}
      ${i.scanned_at ? `<p class="muted small">Verified by the rider at ${
        MN.time(i.scanned_at)}</p>` : ""}
    </div>`).join("");
  },

  /* Delay / cancelled / timed-out / delivered, exactly as the server
     computed it from real timestamps. The browser invents nothing. */
  scenarioBanner(order, staff = false) {
    if (order.outcome) {
      const o = order.outcome;
      /* Server outcome/activity text is worded for the customer ("Cancelled
         by you", "ready for your review"); staff consoles get the same
         facts in neutral words, never the customer's second person. */
      const message = !staff ? o.message
        : o.kind === "CANCELLED" && o.by === "customer"
          ? `Cancelled by the customer. ${MN.noChargeNote(order)}`
        : o.kind === "DELIVERY_FAILED"
          ? "The rider could not hand the medicine over, so it is returned to the pharmacy. Nothing is charged."
        : o.kind === "TIMED_OUT"
          ? "No linked pharmacy accepted in time, so this order is closed and nothing is charged."
        : o.message;
      return `<div class="scenario scenario-bad"><strong>${MN.escape(o.title)}</strong>
        <p>${MN.escape(message)}${o.reason ? `<br>Reason: ${MN.escape(o.reason)}` : ""}
        ${o.at ? `<br><span class="small">${new Date(o.at).toLocaleString("en-IN",
          { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}</span>` : ""}</p></div>`;
    }
    if (order.status === "DELIVERY_FAILED") {
      const f = order.delivery_failure || {};
      return `<div class="scenario scenario-bad"><strong>Delivery failed</strong>
        <p>The rider could not complete this delivery.${
          f.reason ? `<br>Reason: ${MN.escape(f.reason)}` : ""}
        ${f.at ? `<br><span class="small">${new Date(f.at).toLocaleString("en-IN",
          { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}</span>` : ""}
        <br>${MN.noChargeNote(order)}</p></div>`;
    }
    if (order.delivery)
      return `<div class="scenario ${order.delivery.on_time ? "scenario-good" : "scenario-delay"}">
        <strong>${MN.escape(order.delivery.message)}</strong>
        <p class="small">${MN.isDemoPaid(order)
          ? "Demo payment - no real money was charged." : "Paid on delivery."}</p></div>`;
    if (order.delay)
      return `<div class="scenario scenario-delay"><strong>${order.delay.past_promise
          ? `Delayed by ${order.delay.delayed_by_minutes} min` : "Taking longer than usual"}</strong>
        <p>${MN.escape(order.delay.message)}</p>
        ${order.estimate ? `<p><strong>${MN.escape(order.estimate.message)}</strong></p>` : ""}
        ${MN.activityLine(order, staff)}</div>`;
    /* A plain activity update still gets a full notice, not fine print:
       this is where an end-moment change lands (a pharmacy or rider
       dropping out and the order being sent out again). */
    return order.activity
      ? `<div class="scenario scenario-info">${MN.activityLine(order, staff)}</div>` : "";
  },

  /* Live countdown to the server's delivery promise (40 min from
     ordering). remaining_seconds comes from the server; this only ticks
     it down between polls, then counts UP as "Delayed by" once late. */
  countdownHtml(order, big) {
    if (order.remaining_seconds === null || order.remaining_seconds === undefined)
      return "";
    return `<div class="countdown ${big ? "countdown-big" : ""}" data-countdown
      data-remaining="${order.remaining_seconds}" data-received="${Date.now()}"
      data-promise="${order.promise_minutes}" data-late="${order.delay && !order.delay.past_promise ? 1 : 0}"></div>`;
  },

  activityLine(order, staff = false) {
    if (!order.activity) return "";
    const a = order.activity;
    const state = order.verification?.state;
    const message = !staff ? a.message
      : order.status === "SEARCHING" && order.last_moment_note
        ? "Last-moment shop change: the previous shop could not give this medicine, so this order is being offered to other nearby shops."
      : state === "awaiting_customer"
        ? "MediNearby Verification: the customer has 3 minutes to confirm the scanned medicine."
      : state === "timed_out"
        ? "MediNearby Verification: the customer did not respond within 3 minutes (not an acceptance), so the rider may leave for delivery."
      : state === "awaiting_pharmacy"
        ? "MediNearby Verification: waiting for the pharmacy to confirm the scanned barcode."
      : state === "rejected"
        ? "MediNearby Verification: the pack was not accepted - the rider must replace or re-scan the medicine."
      : a.message;
    return `<p class="activity"><strong>${MN.escape(message)}</strong><br>
      <span class="muted small">Last update ${a.last_update_at ? MN.time(a.last_update_at) : "-"}${a.last_update_minutes_ago
        ? ` (${a.last_update_minutes_ago} min ago)` : ""}.</span></p>`;
  },

  delayBadge(order) {
    return order.delay ? `<span class="badge DELAYED">${order.delay.past_promise
      ? `Delayed ${order.delay.delayed_by_minutes} min` : "Running late"}</span>` : "";
  },

  /* Why delivery is free, in the customer's words. */
  freeReasonLabel(reason, thresholdPaise) {
    if (reason === "FIRST_ORDER") return "FREE delivery - first order";
    if (reason === "ORDER_VALUE")
      return `FREE delivery - order of ${MN.rupees(thresholdPaise || 20000)} or more`;
    return "";
  },

  makeMap(elementId, lat, lng, zoom = 14) {
    // Leaflet comes from a CDN: if it is blocked or the connection drops,
    // the rest of the page (catalog, checkout, tracking) must still work.
    if (typeof L === "undefined") {
      const el = document.getElementById(elementId);
      if (el) {
        el.classList.add("map-unavailable");
        el.innerHTML = '<p class="muted small">Map could not load on this connection.</p>';
      }
      return null;
    }
    const map = L.map(elementId).setView([lat, lng], zoom);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(map);
    return map;
  },

  pin(map, lat, lng, label, color) {
    if (!map || typeof L === "undefined") return null;
    return L.circleMarker([lat, lng], {
      radius: 9, color: "#fff", weight: 2, fillColor: color, fillOpacity: 1,
    }).addTo(map).bindPopup(label);
  },

  /* Payment is either Pay on Delivery or the honest demo QR (no real
     money, no gateway, never a UPI ID/PIN/card). Older orders without
     the payment fields were all Pay on Delivery. */
  isDemoPaid(order) {
    return order.payment_status === "demo_paid"
      || (order.payment_method === "demo_upi_qr" && !order.payment_status);
  },

  noChargeNote(order) {
    return MN.isDemoPaid(order)
      ? "No real money was charged - this was a demo payment."
      : "Nothing is charged - payment is only on delivery.";
  },

  paymentStatusHtml(order) {
    return MN.isDemoPaid(order)
      ? `<p class="payment-status payment-demo"><strong>Demo payment completed</strong>
          - no real money was charged${order.demo_payment_reference
            ? `<br><span class="small">Demo reference: ${
                MN.escape(order.demo_payment_reference)}</span>` : ""}</p>`
      : '<p class="payment-status"><strong>Pay on Delivery</strong></p>';
  },

  itemsTable(order) {
    const rows = order.items.map((i) =>
      `<tr><td>${MN.escape(i.name)} &times; ${i.quantity}
        <span class="rx-badge ${i.prescription_required ? "rx" : "otc"}">${
          i.prescription_required ? "Prescription required" : "No prescription needed"}</span></td>
           <td>${MN.rupees(i.unit_price_paise * i.quantity)}</td></tr>`).join("");
    const free = order.delivery_fee_paise === 0;
    const why = MN.freeReasonLabel(order.delivery_free_reason);
    return `<table class="rows">${rows}
      <tr><td>Medicines</td><td>${MN.rupees(order.subtotal_paise)}</td></tr>
      <tr><td>Delivery${free && why ? `<br><span class="free-note">${why}</span>` : ""}</td>
          <td>${free ? "FREE" : MN.rupees(order.delivery_fee_paise)}</td></tr>
      <tr class="total"><td>${MN.isDemoPaid(order)
          ? "Total (demo payment - no real money charged)"
          : "Total (pay on delivery)"}</td><td>${MN.rupees(order.total_paise)}</td></tr>
    </table>${MN.paymentStatusHtml(order)}`;
  },

  showError(element, message) {
    element.textContent = message || "";
    element.hidden = !message;
  },

  /* Polling shell for a console. There is no login form here: the server
     only sends a console to its own role, so a lost session just reloads
     and the server answers with the login screen instead. */
  async dashboard(role, render, onHide) {
    const dashError = document.getElementById("dash-error");
    let timer = null;
    async function refresh() {
      try {
        const data = await MN.api(`/api/${role}/orders`);
        const { orders } = data;
        MN.showError(dashError, "");
        render(orders, refresh, data);
      } catch (err) {
        if (err.status === 401 || err.status === 403) {
          clearInterval(timer);
          if (onHide) onHide();
          return window.location.reload();
        }
        MN.showError(dashError, err.message);
      }
    }
    document.getElementById("logout").addEventListener("click", async () => {
      clearInterval(timer);
      if (onHide) onHide();
      await MN.api("/api/auth/logout", { method: "POST" }).catch(() => {});
      window.location.reload();
    });
    try {
      const { user } = await MN.api("/api/auth/me");
      document.getElementById("who").textContent =
        `${user.shop ? user.shop.name + " - " : ""}${user.display_name}` +
        " - updates automatically every few seconds";
    } catch { return window.location.reload(); }
    refresh();
    timer = setInterval(refresh, 3000);
    return { refresh };
  },

  orderCard(order, actionsHtml) {
    const c = order.customer;
    const mapLink = (lat, lng, label) => `<a target="_blank" rel="noopener"
        href="https://www.openstreetmap.org/?mlat=${lat}&mlon=${lng}#map=16/${lat}/${lng}">${label}</a>`;
    const pickup = order.pharmacy
      ? `<p class="pickup"><strong>Pickup: ${MN.escape(order.pharmacy.name)}</strong><br>
         ${MN.escape(order.pharmacy.address)}<br>
         <span class="small">${mapLink(order.pharmacy.lat, order.pharmacy.lng, "Open shop location on map")}</span></p>`
      : "";
    return `<article class="card">
      <div class="order-head">
        <strong>${MN.escape(order.code)}</strong>
        <span class="badge ${order.status}">${MN.statusLabel[order.status] || MN.escape(order.status)}</span>
        ${MN.delayBadge(order)}
      </div>
      ${MN.countdownHtml(order)}
      ${MN.scenarioBanner(order, true)}
      <p class="muted small">Placed ${MN.time(order.created_at)}${order.rider_name ? " - Rider: " + MN.escape(order.rider_name) : ""}</p>
      ${MN.itemsTable(order)}
      ${order.payment_note ? `<p class="payment-note">${MN.escape(order.payment_note)}</p>` : ""}
      ${pickup}
      <p><strong>Drop: ${MN.escape(c.name)}</strong>${c.phone ? ` - <a href="tel:${MN.escape(c.phone)}">${MN.escape(c.phone)}</a>` : ""}<br>
      ${MN.escape(c.address)}${c.notes ? `<br><span class="muted">Notes: ${MN.escape(c.notes)}</span>` : ""}</p>
      ${order.customer_location
        ? `<p class="small">${mapLink(order.customer_location.lat, order.customer_location.lng, "Open delivery location on map")}</p>`
        : '<p class="small muted">No map pin - deliver to the address above.</p>'}
      ${order.scheduled ? `<p class="pickup small"><strong>Scheduled meds:</strong>
        ${order.scheduled.repeat_every_days ? `every ${order.scheduled.repeat_every_days} days` : ""}
        ${order.scheduled.next_date ? ` - next ${MN.escape(order.scheduled.next_date)}` : ""}<br>
        <span class="muted">${MN.escape(order.scheduled.note)}</span></p>` : ""}
      <div class="actions">${actionsHtml}</div>
    </article>`;
  },

  bindActions(container, role, refresh) {
    container.querySelectorAll("[data-action]").forEach((button) => {
      button.addEventListener("click", async () => {
        button.disabled = true;
        try {
          await MN.api(`/api/${role}/orders/${button.dataset.order}/${button.dataset.action}`,
                       { method: "POST" });
        } catch (err) {
          MN.showError(document.getElementById("dash-error"), err.message);
          button.disabled = false; // a poll may skip an unchanged re-render
          return;
        }
        refresh();
      });
    });
  },
  /* ---- Customer cart, shared across pages -------------------------------
     Only product ids and quantities live in localStorage -- never prices
     (the server always prices the order), names, addresses or anything
     personal. Ids must be positive integers and quantities 1-20, so a
     hand-edited or stale value can never smuggle anything else in. */
  cart: {
    KEY: "medinearby.cart.v1",
    read() {
      let raw = [];
      try { raw = JSON.parse(localStorage.getItem(MN.cart.KEY) || "[]"); }
      catch { raw = []; }
      const cart = new Map();
      (Array.isArray(raw) ? raw : []).forEach((item) => {
        const id = Number(item?.id), qty = Number(item?.qty);
        if (Number.isInteger(id) && id > 0 && Number.isInteger(qty)
            && qty >= 1 && qty <= 20) cart.set(id, qty);
      });
      return cart;
    },
    save(cart) {
      const items = [...cart]
        .filter(([id, qty]) => Number.isInteger(id) && id > 0
          && Number.isInteger(qty) && qty >= 1 && qty <= 20)
        .map(([id, qty]) => ({ id, qty }));
      try {
        if (items.length) localStorage.setItem(MN.cart.KEY, JSON.stringify(items));
        else localStorage.removeItem(MN.cart.KEY);
      } catch { /* private mode / full storage: the in-page cart still works */ }
      MN.updateCartBadge(items.reduce((a, i) => a + i.qty, 0));
    },
    set(id, qty) {
      const cart = MN.cart.read();
      qty = Math.min(20, Math.max(0, Math.trunc(qty) || 0));
      if (Number.isInteger(id) && id > 0) qty ? cart.set(id, qty) : cart.delete(id);
      MN.cart.save(cart);
      return cart;
    },
    clear() {
      try { localStorage.removeItem(MN.cart.KEY); } catch {}
      MN.updateCartBadge(0);
    },
    count(cart) {
      return [...(cart || MN.cart.read()).values()].reduce((a, b) => a + b, 0);
    },
  },

  updateCartBadge(count) {
    const badge = document.getElementById("cart-count");
    if (!badge) return;
    const n = count === undefined ? MN.cart.count() : count;
    badge.textContent = n > 99 ? "99+" : String(n);
    badge.hidden = !n;
    document.getElementById("cart-link")?.setAttribute("aria-label",
      n ? `Cart, ${n} item${n > 1 ? "s" : ""}` : "Cart, empty");
  },

  /* Product images are our own static files only: a real shop photo
     (/static/product-photos/<SKU>.jpg?v=..., the version busts caches when
     a photo is replaced) when one exists, otherwise the pack illustration.
     The server decides (app/catalog.py) and every view -- cards, the
     product page, cart, same-salt options -- reads these same fields.
     Anything that is not a plain /static/ path with an optional ?v=
     version falls back to the MediNearby mark. */
  productImage(p) {
    return /^\/static\/[A-Za-z0-9._\/-]+(\?v=[A-Za-z0-9-]+)?$/.test(p.image_url || "")
      ? p.image_url : "/static/icons/logo-mark.png";
  },
  productAlt(p) {
    return p.image_alt || (p.image_kind === "real_photo"
      ? `Photo of the ${p.name} pack` : `${p.name} pack illustration`);
  },
  rxBadge(p) {
    return p.blocked
      ? '<span class="rx-badge blocked">Not available for delivery</span>'
      : `<span class="rx-badge ${p.prescription_required ? "rx" : "otc"}">${
          MN.escape(p.prescription_label)}</span>`;
  },

  /* One shopping card, used on the home grid and for same-salt options.
     The WHOLE card is a link to the item's own page -- there is deliberately
     no Add button, stepper or salt button here: Add to Cart lives only on
     the dedicated product page, after the customer has seen the details. */
  productCard(p, inCartQty = 0) {
    const salt = p.composition_text || "";
    return `<a class="product${p.blocked ? " is-blocked" : ""}"
        href="/product/${p.id}" data-product-link="${p.id}"
        aria-label="View details: ${MN.escape(p.name)}">
      <span class="product-media">
        <img src="${MN.escape(MN.productImage(p))}" alt="${MN.escape(MN.productAlt(p))}"
             loading="lazy" decoding="async" width="480" height="360"
             onerror="this.onerror=null;this.src='/static/icons/logo-mark.png'">
        ${inCartQty ? `<span class="in-cart-pill">&#10003; In cart &middot; ${inCartQty}</span>` : ""}
      </span>
      <span class="product-body">
        <span class="product-cat">${MN.escape(p.category)}</span>
        <span class="product-name">${MN.escape(p.name)}</span>
        ${salt ? `<span class="composition">${MN.escape(salt)}</span>` : ""}
        <span class="product-pack">${MN.escape(p.dosage_form)} &middot; ${MN.escape(p.pack_size)}</span>
        ${MN.rxBadge(p)}
        <span class="product-foot">
          ${p.blocked ? '<span class="product-unavailable">Not available</span>'
            : `<span class="price-wrap"><span class="price">${MN.rupees(p.price_paise)}</span>
                 <small>test price</small></span>`}
          <span class="view-details">View details <span aria-hidden="true">&rarr;</span></span>
        </span>
      </span>
    </a>`;
  },

};

MN.updateCartBadge();

/* Customer header logout (present only in the logged-in customer app). */
document.getElementById("header-logout")?.addEventListener("click", async () => {
  await MN.api("/api/auth/logout", { method: "POST" }).catch(() => {});
  window.location.href = "/";
});

/* PWA: installable shell only. The service worker never caches API, order
   or prescription data (see static/service-worker.js). */
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/service-worker.js").catch(() => {});
}

/* One ticker for every countdown on the page. */
function mnTickCountdowns() {
  document.querySelectorAll("[data-countdown]").forEach((el) => {
    const left = Number(el.dataset.remaining)
      - Math.floor((Date.now() - Number(el.dataset.received)) / 1000);
    const total = Math.abs(left);
    const clock = `${String(Math.floor(total / 60)).padStart(2, "0")}:${
      String(total % 60).padStart(2, "0")}`;
    el.classList.toggle("countdown-late", left <= 0);
    el.classList.toggle("countdown-soon",
      left > 0 && (left <= 600 || el.dataset.late === "1"));
    el.innerHTML = left > 0
      ? `<span class="countdown-label">Arriving in</span>
         <span class="countdown-clock">${clock}</span>
         <span class="countdown-note">of the ${el.dataset.promise}-minute delivery time</span>`
      : `<span class="countdown-label">Delayed by</span>
         <span class="countdown-clock">${clock}</span>
         <span class="countdown-note">past the ${el.dataset.promise}-minute delivery time - still active</span>`;
  });
}
setInterval(mnTickCountdowns, 1000);
document.addEventListener("DOMContentLoaded", mnTickCountdowns);

function mnTickVerifyTimers() {
  document.querySelectorAll("[data-verify-timer]").forEach((el) => {
    const left = Math.max(0, Number(el.dataset.left)
      - Math.floor((Date.now() - Number(el.dataset.received)) / 1000));
    el.innerHTML = left > 0
      ? `<strong>${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}</strong> left to confirm`
      : "<strong>Time over</strong> - updating...";
  });
}
setInterval(mnTickVerifyTimers, 500);
