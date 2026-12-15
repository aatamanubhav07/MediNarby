"use strict";
/* Customer ordering: medicine library search, item pages, cart,
   prescription upload + scheduled meds, delivery pin, place order.

   Medicine names and prices come from the app's catalog; no shop
   inventory is checked. The placed order is proposed to every linked
   pharmacy and the first owner who accepts confirms availability.

   Delivery charge (Rs. 20, FREE at Rs. 200+ of medicines, FREE on the
   first order) is always decided by the server. This page asks the
   server for the exact pricing whenever the cart changes (priced for
   the logged-in account), so the charge shown before ordering is the
   real one -- and the server recalculates it again on the order itself. */

(async function () {
  // App alarm tap lands here: go straight to the order needing the check.
  if (new URLSearchParams(location.search).has("push_open")) {
    try {
      const { orders } = await MN.api("/api/customer/orders");
      const live = orders.find((o) => o.verification?.state === "awaiting_customer")
        || orders.find((o) => ["SEARCHING", "VERIFYING_PRESCRIPTION", "ACCEPTED",
                               "RIDER_ASSIGNED", "PICKED_UP"].includes(o.status));
      if (live) { window.location.replace(`/orders/${live.id}`); return; }
    } catch {}
  }
  const cart = MN.cart.read(); // product id -> quantity, shared across pages
  const known = new Map(); // id -> product (cart survives searching/filtering)
  let products = [], config = null, pinLocation = null, map = null, marker = null;
  let pricingSeq = 0, productsSeq = 0, cartNote = "", categoriesBuilt = false;
  let checkoutInView = false; // the sticky cart bar steps aside at checkout
  const $ = (id) => document.getElementById(id);

  /* Browsing state: opening an item and coming back must land exactly
     where the customer left -- same search, category, prescription filter
     and scroll position. Session only, never anything personal. */
  const BROWSE_KEY = "medinearby.browse.v1";
  let browse = {};
  try { browse = JSON.parse(sessionStorage.getItem(BROWSE_KEY) || "{}") || {}; }
  catch { browse = {}; }
  let category = typeof browse.category === "string" ? browse.category : "";
  const pendingRestore = browse.pending === true;
  const restoreScroll = Number(browse.scrollY) || 0;
  if (typeof browse.q === "string") $("search").value = browse.q;
  if (["required", "not_required"].includes(browse.rx)) $("rx-filter").value = browse.rx;

  function saveBrowse(pending = false) {
    try {
      sessionStorage.setItem(BROWSE_KEY, JSON.stringify({
        q: $("search").value, category, rx: $("rx-filter").value,
        scrollY: Math.round(window.scrollY), pending,
      }));
    } catch { /* session storage unavailable: browsing still works */ }
  }

  function skeletons() {
    $("products").setAttribute("aria-busy", "true");
    $("products").innerHTML = Array.from({ length: 8 }, () => `
      <div class="product skeleton-card" aria-hidden="true">
        <div class="skeleton skeleton-media"></div>
        <div class="product-body">
          <div class="skeleton skeleton-line short"></div>
          <div class="skeleton skeleton-line"></div>
          <div class="skeleton skeleton-line"></div>
          <div class="skeleton skeleton-line short"></div>
        </div>
      </div>`).join("");
  }

  /* Simple line marks for the real categories the catalog returns --
     a calm default cross for anything new, never an invented category. */
  function categoryIcon(name) {
    const c = name.toLowerCase();
    const paths =
      /skin|cream|derma|sun/.test(c) ? '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2.4M12 19.1v2.4M2.5 12h2.4M19.1 12h2.4M5 5l1.7 1.7M17.3 17.3 19 19M19 5l-1.7 1.7M6.7 17.3 5 19"/>'
      : /baby|mother|child/.test(c) ? '<path d="M12 20.5S4 15.5 4 9.8A4.6 4.6 0 0 1 12 7a4.6 4.6 0 0 1 8 2.8c0 5.7-8 10.7-8 10.7Z"/>'
      : /personal|hygiene|menstrual|pad|care|cosmetic|beauty/.test(c) ? '<path d="M12 3c2.8 3.4 5 6.3 5 9.4a5 5 0 1 1-10 0C7 9.3 9.2 6.4 12 3Z"/>'
      : /ayur|herbal|natural/.test(c) ? '<path d="M5 19C5 10 10 5 20 4c-.6 10-5.5 15-13 15M5 19c2-6 6-10 11-12"/>'
      : /eye|ear/.test(c) ? '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12Z"/><circle cx="12" cy="12" r="3"/>'
      : /vitamin|supplement|nutrition|health/.test(c) ? '<path d="M12 3 5 6v5c0 4.6 3 8 7 10 4-2 7-5.4 7-10V6l-7-3Z"/><path d="m9 12 2 2 4-4"/>'
      : /daily|essential|home|first aid|device/.test(c) ? '<path d="M4 8h16v11a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 19V8Z"/><path d="M9 8V6a3 3 0 0 1 6 0v2M12 11.5v6M9 14.5h6"/>'
      : /heart|blood|diabet|pressure/.test(c) ? '<path d="M3 12h4l2.2-5 3.4 10 2.2-5H21"/>'
      : '<circle cx="12" cy="12" r="9"/><path d="M12 8v8M8 12h8"/>';
    return `<svg viewBox="0 0 24 24" aria-hidden="true">${paths}</svg>`;
  }

  function syncCategoryUI() {
    $("category").value = category;
    document.querySelectorAll("#category-chips .chip").forEach((x) =>
      x.classList.toggle("active", x.dataset.cat === category));
    document.querySelectorAll("#category-tiles .category-tile").forEach((x) => {
      x.classList.toggle("active", x.dataset.cat === category);
      x.setAttribute("aria-pressed", x.dataset.cat === category ? "true" : "false");
    });
  }

  function chooseCategory(value, scrollToCatalog = false) {
    category = category === value && scrollToCatalog ? "" : value;
    syncCategoryUI(); saveBrowse(); loadProducts();
    if (scrollToCatalog)
      $("catalog").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function buildCategories(categories) {
    categories.forEach((c) => $("category").add(new Option(c, c)));
    $("category-chips").innerHTML = ["", ...categories].map((c) =>
      `<button type="button" class="chip" data-cat="${MN.escape(c)}">${
        MN.escape(c || "All items")}</button>`).join("");
    $("category-chips").querySelectorAll("[data-cat]").forEach((b) =>
      b.addEventListener("click", () => chooseCategory(b.dataset.cat)));
    /* Featured tiles only (every real category stays in the chips below):
       a short, scannable row instead of a wall of two dozen boxes. */
    const featured = ["Pain & fever", "Cold & Cough", "Digestive & ORS",
      "Personal Care", "Skin Care", "Baby & Mother Care", "Daily Essentials",
      "Vitamins", "First Aid", "Diabetes"]
      .filter((c) => categories.includes(c)).slice(0, 8);
    $("category-tiles").innerHTML = (featured.length ? featured : categories.slice(0, 8)).map((c) => `
      <button type="button" class="category-tile" data-cat="${MN.escape(c)}"
              aria-pressed="false">
        <span class="category-tile-icon">${categoryIcon(c)}</span>
        <span class="category-tile-name">${MN.escape(c)}</span>
        <span class="category-tile-go">Browse <span aria-hidden="true">&rarr;</span></span>
      </button>`).join("");
    $("category-tiles").querySelectorAll("[data-cat]").forEach((b) =>
      b.addEventListener("click", () => chooseCategory(b.dataset.cat, true)));
    $("shop-categories").hidden = !categories.length;
    syncCategoryUI();
  }

  function renderProducts() {
    $("products").setAttribute("aria-busy", "false");
    $("products").innerHTML = products.length
      ? products.map((p) => MN.productCard(p, cart.get(p.id) || 0)).join("")
      : `<div class="empty-state">
           <span class="empty-icon">${categoryIcon("search")}</span>
           <h3>Nothing matches that yet</h3>
           <p>Try the salt name, a shorter search, or clear the filters to
              see the whole pilot library.</p>
           <button type="button" class="btn btn-ghost" id="clear-filters">Clear search &amp; filters</button>
         </div>`;
    /* Cards are plain links to each item's own page -- tapping one never
       adds anything to the cart. We only remember where to come back to. */
    $("products").querySelectorAll("[data-product-link]").forEach((a) =>
      a.addEventListener("click", () => saveBrowse(true)));
    $("clear-filters")?.addEventListener("click", () => {
      $("search").value = ""; $("rx-filter").value = ""; category = "";
      syncCategoryUI(); saveBrowse(); loadProducts();
    });
  }

  async function loadProducts() {
    const seq = ++productsSeq;
    skeletons();
    const params = new URLSearchParams({ limit: 500 });
    if ($("search").value.trim()) params.set("q", $("search").value.trim());
    if (category) params.set("category", category);
    if ($("rx-filter").value) params.set("prescription", $("rx-filter").value);
    let data;
    try { data = await MN.api(`/api/products?${params}`); }
    catch (err) {
      if (seq === productsSeq) {
        $("products").setAttribute("aria-busy", "false");
        $("products").innerHTML = `<p class="error">${MN.escape(err.message)}</p>`;
      }
      return;
    }
    if (seq !== productsSeq) return; // a newer search already won
    if (!categoriesBuilt) {
      categoriesBuilt = true;
      if (category && !data.categories.includes(category)) {
        category = ""; buildCategories(data.categories); return loadProducts();
      }
      buildCategories(data.categories);
    }
    products = data.products;
    products.forEach((p) => known.set(p.id, p));
    $("library-count").textContent =
      `${data.total} item${data.total === 1 ? "" : "s"}${data.total > products.length ? ` - showing ${products.length}, search to narrow` : ""}`;
    renderProducts();
  }

  /* Cart items may not be in the current search results (they were added
     from their own pages), so fetch any we do not know yet. An item that
     has left the catalog, or is not deliverable, leaves the cart quietly
     with a note -- it could never be ordered anyway. */
  async function ensureCartProducts() {
    const missing = [...cart.keys()].filter((id) => !known.has(id));
    const dropped = [];
    await Promise.all(missing.map(async (id) => {
      try {
        const { product } = await MN.api(`/api/products/${id}`);
        if (product.blocked) { cart.delete(id); dropped.push(product.name); }
        else known.set(id, product);
      } catch { cart.delete(id); dropped.push("An item"); }
    }));
    [...cart.keys()].forEach((id) => {
      if (known.get(id)?.blocked) { dropped.push(known.get(id).name); cart.delete(id); }
    });
    if (dropped.length) {
      cartNote = `${[...new Set(dropped)].join(", ")} ${
        dropped.length > 1 ? "are" : "is"} no longer available for delivery, ` +
        "so we removed it from your cart.";
      MN.cart.save(cart);
    }
  }

  function cartItems() {
    return [...cart].map(([product_id, quantity]) => ({ product_id, quantity }));
  }

  async function updatePricing() {
    const box = $("pricing");
    if (!box || !cart.size) return;
    const seq = ++pricingSeq;
    box.innerHTML = '<p class="muted small">Checking delivery charge...</p>';
    try {
      const p = await MN.api("/api/delivery-pricing", { method: "POST", body: {
        items: cartItems() } }); // the account decides the offers
      if (seq !== pricingSeq || !$("pricing")) return; // a newer cart/phone won
      const free = p.delivery_fee_paise === 0;
      const why = p.free_delivery_reasons
        .map((r) => MN.freeReasonLabel(r, config.free_delivery_threshold_paise))
        .filter(Boolean).join("<br>");
      let hint = "";
      if (!free && p.subtotal_paise < config.free_delivery_threshold_paise) {
        hint = `Add ${MN.rupees(config.free_delivery_threshold_paise - p.subtotal_paise)}` +
               " more for FREE delivery.";
      }
      $("pricing").innerHTML = `<table class="rows">
        <tr><td>Items</td><td>${MN.rupees(p.subtotal_paise)}</td></tr>
        <tr><td>Delivery${free && why ? `<br><span class="free-note">${why}</span>` : ""}</td>
            <td>${free ? "FREE" : MN.rupees(p.delivery_fee_paise)}</td></tr>
        <tr class="total"><td>Total</td><td>${MN.rupees(p.total_paise)}</td></tr>
        </table>${hint ? `<p class="muted small">${hint}</p>` : ""}`;
    } catch (err) {
      if (seq === pricingSeq && $("pricing"))
        $("pricing").innerHTML = `<p class="error small">${MN.escape(err.message)}</p>`;
    }
  }

  function renderCart() {
    const button = $("place-order");
    MN.cart.save(cart); // also refreshes the header cart badge
    const count = MN.cart.count(cart);
    $("cart-bar").hidden = !count || checkoutInView || !$("demo-payment").hidden;
    if (count) {
      $("cart-bar-count").textContent = `${count} item${count > 1 ? "s" : ""} in your cart`;
      $("cart-bar-total").textContent = "Items " + MN.rupees(
        [...cart].reduce((a, [id, q]) => a + (known.get(id)?.price_paise || 0) * q, 0)) +
        " - delivery shown at checkout";
    }
    const note = cartNote ? `<p class="cart-note" role="status">${MN.escape(cartNote)}</p>` : "";
    if (!cart.size) {
      $("cart").innerHTML = note + `<div class="cart-empty">
        <strong>Your cart is empty</strong>
        <p>Tap any item above to see its details, then add it to your cart
           from its own page.</p></div>`;
      button.disabled = true; updateRxSection(); return;
    }
    const rows = [...cart].map(([id, qty]) => {
      const p = known.get(id);
      if (!p) return "";
      return `<div class="cart-item">
        <a class="cart-thumb" href="/product/${p.id}" data-product-link="${p.id}"
           aria-label="View details: ${MN.escape(p.name)}">
          <img src="${MN.escape(MN.productImage(p))}" alt="${MN.escape(MN.productAlt(p))}"
               loading="lazy" decoding="async" width="160" height="120"
               onerror="this.onerror=null;this.src='/static/icons/logo-mark.png'"></a>
        <div class="cart-item-main">
          <a class="cart-item-name" href="/product/${p.id}" data-product-link="${p.id}">${MN.escape(p.name)}</a>
          <span class="cart-item-pack">${MN.escape(p.dosage_form)} &middot; ${MN.escape(p.pack_size)}</span>
          ${MN.rxBadge(p)}
        </div>
        <div class="cart-item-controls">
            <div class="stepper" role="group" aria-label="Quantity for ${MN.escape(p.name)}">
              <button type="button" data-cart-step="-1" data-id="${p.id}" aria-label="Remove one ${MN.escape(p.name)}">&minus;</button>
              <output aria-label="Quantity">${qty}</output>
              <button type="button" data-cart-step="1" data-id="${p.id}" aria-label="Add one ${MN.escape(p.name)}"
                      ${qty >= 20 ? "disabled" : ""}>+</button>
            </div>
          <button type="button" class="cart-remove" data-cart-remove="${p.id}">Remove</button>
        </div>
        <div class="cart-item-price">${MN.rupees(p.price_paise * qty)}
          <small>${MN.rupees(p.price_paise)} test price</small></div>
      </div>`;
    }).join("");
    $("cart").innerHTML = `${note}<div class="cart-items">${rows}</div><div id="pricing"></div>`;
    $("cart").querySelectorAll("[data-product-link]").forEach((a) =>
      a.addEventListener("click", () => saveBrowse(true)));
    $("cart").querySelectorAll("[data-cart-step]").forEach((b) =>
      b.addEventListener("click", () => {
        const id = Number(b.dataset.id);
        const qty = Math.min(20, Math.max(0, (cart.get(id) || 0) + Number(b.dataset.cartStep)));
        qty ? cart.set(id, qty) : cart.delete(id);
        cartNote = ""; renderCart(); renderProducts();
      }));
    $("cart").querySelectorAll("[data-cart-remove]").forEach((b) =>
      b.addEventListener("click", () => {
        cart.delete(Number(b.dataset.cartRemove));
        cartNote = ""; renderCart(); renderProducts();
      }));
    button.disabled = config.linked_pharmacies === 0;
    updateRxSection();
    updatePricing();
  }

  function cartNeedsRx() {
    return [...cart.keys()].some((id) => known.get(id)?.prescription_required);
  }

  function updateRxSection() {
    const needs = cartNeedsRx();
    $("rx-fields").hidden = !needs;
    $("rx-status").textContent = needs
      ? "Your cart has a prescription medicine. Upload a clear photo of the " +
        "paper prescription - it is checked before the order is sent, and " +
        "only the accepting pharmacist can see it."
      : "No prescription medicine in your cart - no upload needed.";
    $("scanner-note").textContent = config && config.ai_scanner_enabled
      ? "Automated checking is ON, then the pharmacist verifies personally. " +
        "No scanner is 100% - the pharmacist's check is final."
      : "AI extraction is OFF on this server: local image checks run, then " +
        "the pharmacist verifies the prescription manually.";
  }

  function setPin(lat, lng, message) {
    pinLocation = { lat, lng };
    if (marker) marker.setLatLng([lat, lng]);
    else marker = MN.pin(map, lat, lng, "Delivery location", "#b3261e");
    $("location-status").textContent = message;
  }

  try {
    config = await MN.api("/api/config");
    await loadProducts();
    await ensureCartProducts();
  } catch (err) {
    $("products").innerHTML = `<p class="error">${MN.escape(err.message)}</p>`;
    return;
  }
  $("pharmacy-line").textContent = config.linked_pharmacies
    ? `Sent to ${config.linked_pharmacies} linked ` +
      `${config.linked_pharmacies === 1 ? "pharmacy" : "pharmacies"} near you - ` +
      `the first one with your items accepts it. Delivery ` +
      `${MN.rupees(config.delivery_fee_paise)}, FREE on your first order and at ` +
      `${MN.rupees(config.free_delivery_threshold_paise)}+.`
    : "No pharmacy is linked to MediNearby yet, so orders cannot be placed right now.";
  renderCart();
  if ("IntersectionObserver" in window) {
    new IntersectionObserver(([entry]) => {
      checkoutInView = entry.isIntersecting;
      $("cart-bar").hidden = checkoutInView || !MN.cart.count(cart)
        || !$("demo-payment").hidden;
    }, { rootMargin: "-70px 0px -80px 0px" }).observe($("checkout"));
  }
  renderProducts(); // in-cart pills, now the cart items are known
  if (location.hash === "#checkout") {
    $("checkout").scrollIntoView({ block: "start" });
  } else if (pendingRestore && restoreScroll) {
    window.scrollTo(0, restoreScroll); // back exactly where they left
  }
  saveBrowse(); // the return trip is done; a fresh visit starts at the top
  let searchTimer = null;
  $("search").addEventListener("input", () => {
    saveBrowse();
    clearTimeout(searchTimer); searchTimer = setTimeout(loadProducts, 300);
  });
  $("category").addEventListener("change", (e) => chooseCategory(e.target.value));
  $("rx-filter").addEventListener("change", () => { saveBrowse(); loadProducts(); });
  $("scheduled-toggle").addEventListener("change", (e) => {
    $("scheduled-fields").hidden = !e.target.checked;
  });
  updateRxSection();

  map = MN.makeMap("map", config.map_center.lat, config.map_center.lng);
  if (map) {
    map.on("click", (e) => setPin(e.latlng.lat, e.latlng.lng,
      "Delivery pin placed. Tap the map again to move it."));
  } else {
    // No map library: checkout still works via the location button.
    $("location-status").textContent =
      "Map pin is optional - your complete address above is enough to order.";
  }

  $("use-location").addEventListener("click", () => {
    if (!navigator.geolocation) {
      $("location-status").textContent = "No location support here. No problem - the pin is optional, your address is enough.";
      return;
    }
    $("location-status").textContent = "Finding your location...";
    navigator.geolocation.getCurrentPosition(
      (pos) => { if (map) map.setView([pos.coords.latitude, pos.coords.longitude], 16);
                 setPin(pos.coords.latitude, pos.coords.longitude,
                        "Using your current location. Tap the map to adjust."); },
      () => { $("location-status").textContent =
                "Location was not allowed. No problem - the pin is optional, your address is enough."; },
      { enableHighAccuracy: true, timeout: 10000 });
  });

  /* Demo payment QR: a simulation only, built so the payment step can be
     shown end to end. There is no gateway and no real UPI - the QR cannot
     be paid, and no UPI ID, PIN or card is ever asked for. The server
     holds the order back: nothing reaches a pharmacy until a simulated
     success (or switching to Pay on Delivery) creates the real order.
     qr_svg is trusted, server-generated SVG, inserted exactly as provided
     (white background and quiet zone included); all other fields escape. */
  const DEMO_LABEL = "Demo payment - no real money will be charged";
  let demoPayment = null, demoState = "pending", demoTimer = null, demoBusy = false;

  function paymentMethod() {
    return document.querySelector('input[name="payment_method"]:checked')?.value
      || "pay_on_delivery";
  }

  function updatePlaceOrderButton() {
    $("place-order").textContent = paymentMethod() === "demo_upi_qr"
      ? "Continue to demo payment QR" : "Place order - Pay on Delivery";
  }
  document.querySelectorAll('input[name="payment_method"]').forEach((radio) =>
    radio.addEventListener("change", updatePlaceOrderButton));
  updatePlaceOrderButton();

  function demoSecondsLeft() {
    const at = Date.parse(demoPayment?.expires_at);
    return Number.isNaN(at) ? null : Math.ceil((at - Date.now()) / 1000);
  }

  function tickDemoTimer() {
    const el = $("demo-timer");
    if (!el) return;
    const left = demoSecondsLeft();
    if (left === null) { el.textContent = ""; return; }
    if (left <= 0) { // a request in flight decides first; its reply re-renders
      if (!demoBusy) showDemoPayment(demoPayment, "expired");
      return;
    }
    el.textContent = `This demo code expires in ${String(Math.floor(left / 60))
      .padStart(2, "0")}:${String(left % 60).padStart(2, "0")}`;
  }

  function showDemoPayment(payment, state, error = "") {
    demoPayment = { ...demoPayment, ...payment }; // keep the token if a reply omits it
    clearInterval(demoTimer);
    demoState = state || demoPayment.status || "pending";
    if (demoState === "pending" && demoSecondsLeft() !== null && demoSecondsLeft() <= 0)
      demoState = "expired";
    const p = demoPayment;
    const title = demoState === "failed" ? "Demo payment failed"
      : demoState === "expired" ? "This demo payment has expired" : "Demo payment";
    const summary = `
      <p class="demo-banner">${MN.escape(p.label || DEMO_LABEL)}</p>
      <p class="demo-amount">${MN.rupees(p.amount_paise)}</p>
      <p class="muted small">Demo reference: <strong>${MN.escape(p.reference)}</strong></p>`;
    $("demo-payment-body").innerHTML = `
      <p class="section-kicker">MediNearby &middot; Payment</p>
      <h2 id="demo-payment-title" tabindex="-1">${title}</h2>
      ${summary}
      ${error ? `<p class="error" role="alert">${MN.escape(error)}</p>` : ""}
      ${demoState === "pending" ? `
        <div class="demo-qr" role="img"
             aria-label="Demo QR code. It cannot be used for a real payment.">${p.qr_svg || ""}</div>
        <p id="demo-timer" class="demo-timer" role="timer"></p>
        <p>This is a <strong>demo QR code - it cannot be paid</strong>. Do not scan it
          with a UPI app, and no UPI ID, PIN or card is needed or asked for.
          Use the buttons below to simulate what would happen.</p>
        <p class="demo-not-sent"><strong>Your order has not been sent to any pharmacy
          yet.</strong> It is sent only after a simulated successful demo payment.</p>
        <div class="demo-actions">
          <button type="button" class="btn btn-primary btn-big" data-demo-action="success">
            Simulate successful demo payment</button>
          <button type="button" class="btn btn-danger btn-big" data-demo-action="fail">
            Simulate failed demo payment</button>
        </div>`
      : `
        <div class="scenario scenario-bad"><p>${demoState === "failed"
            ? "The simulated demo payment failed." : "The demo code ran out of time."}
          <strong>No order has been sent to any pharmacy, and no real money was
          charged.</strong></p></div>
        <div class="demo-actions">
          <button type="button" class="btn btn-primary btn-big" data-demo-action="retry">
            Try demo payment again</button>
          <button type="button" class="btn btn-ghost btn-big" data-demo-action="pay-on-delivery">
            Place order with Pay on Delivery instead</button>
        </div>`}`;
    $("demo-payment-body").querySelectorAll("[data-demo-action]").forEach((button) =>
      button.addEventListener("click", () => demoAction(button.dataset.demoAction, button)));
    // One dedicated screen: the shop and checkout step aside entirely.
    document.querySelectorAll(".hero, .care-strip, #shop-categories, #catalog, #checkout, #cart-bar")
      .forEach((el) => { el.hidden = true; });
    $("demo-payment").hidden = false;
    if (demoState === "pending") { tickDemoTimer(); demoTimer = setInterval(tickDemoTimer, 1000); }
    window.scrollTo(0, 0);
    $("demo-payment-title")?.focus({ preventScroll: true });
  }

  async function demoAction(action, button) {
    if (demoBusy || !demoPayment?.token) return; // double clicks do nothing
    demoBusy = true;
    $("demo-payment-body").querySelectorAll("button")
      .forEach((b) => { b.disabled = true; });
    if (button) button.textContent = "Please wait...";
    try {
      const data = await MN.api(
        `/api/demo-payments/${encodeURIComponent(demoPayment.token)}/${action}`,
        { method: "POST" });
      if (action === "success" || action === "pay-on-delivery") {
        if (!data.tracking_url) { // never offer a second submit of the same order
          $("demo-payment-body").insertAdjacentHTML("beforeend",
            '<p class="error" role="alert">The order reply was incomplete. ' +
            'Please check <a href="/orders">My orders</a> before ordering again.</p>');
          return;
        }
        clearInterval(demoTimer);
        MN.cart.clear(); // the order exists now -- never on pending/failed
        window.location.href = data.tracking_url; // stays busy: no second submit
        return;
      }
      demoBusy = false;
      showDemoPayment(data.demo_payment || {}, action === "fail" ? "failed" : "pending");
    } catch (err) {
      demoBusy = false;
      // 409 on success/fail: the server says this code is no longer valid
      // (expired, whatever this phone's clock thought) - offer a fresh one.
      if (err.status === 409 && (action === "success" || action === "fail"))
        showDemoPayment(demoPayment, "expired", err.message);
      else showDemoPayment(demoPayment, demoState, err.message);
    }
  }

  $("checkout-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = new FormData(event.target);
    // No pin needed: a complete address alone places the order.
    const button = $("place-order");
    const payload = {
      customer: { name: form.get("name"), phone: form.get("phone"),
                  address: form.get("address"), notes: form.get("notes"),
                  lat: pinLocation?.lat ?? null, lng: pinLocation?.lng ?? null },
      items: cartItems(),
      patient_name: form.get("patient_name") || form.get("name"),
      prescription_consent: $("rx-consent").checked,
      payment_method: paymentMethod(),
    };
    if ($("scheduled-toggle").checked) {
      payload.scheduled = {
        repeat_every_days: form.get("repeat_every_days")
          ? Number(form.get("repeat_every_days")) : null,
        next_date: form.get("next_date") || null,
      };
    }
    const file = $("prescription-file").files[0];
    if (cartNeedsRx() && !file) {
      return MN.showError($("form-error"), "Please add a prescription photo first.");
    }
    if (cartNeedsRx() && !$("rx-consent").checked) {
      return MN.showError($("form-error"), "Please tick the consent box for prescription checking.");
    }
    button.disabled = true;
    button.textContent = cartNeedsRx() ? "Checking prescription..."
      : payload.payment_method === "demo_upi_qr" ? "Preparing demo payment..."
      : "Sending to pharmacies...";
    try {
      let data;
      if (cartNeedsRx()) {  // multipart: order JSON + prescription photo
        const body = new FormData();
        body.append("order", JSON.stringify(payload));
        body.append("prescription", file);
        const response = await fetch("/api/orders", {
          method: "POST", headers: { "X-Requested-With": "MediNearby" }, body });
        data = await response.json().catch(() => ({}));
        if (!response.ok) { // e.g. 422 scanner refusal: shown here, no QR
          const error = new Error(data.error || "Prescription check failed.");
          error.status = response.status;
          throw error;
        }
      } else {
        data = await MN.api("/api/orders", { method: "POST", body: payload });
      }
      if (data.demo_payment) { showDemoPayment(data.demo_payment, "pending"); return; }
      if (!data.tracking_url) { // keep the button off: no duplicate order
        MN.showError($("form-error"),
          "The order reply was incomplete. Please check My orders before ordering again.");
        return;
      }
      MN.cart.clear(); // only once the order is really created
      window.location.href = data.tracking_url;
    } catch (err) {
      MN.showError($("form-error"), err.message);
      button.disabled = false; updatePlaceOrderButton();
    }
  });
})();
