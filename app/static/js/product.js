"use strict";
/* One item, its own page -- the only place Add to Cart lives.

   The customer sees the pack (our real shop photo when one exists,
   otherwise a labelled illustration), composition, form, pack size,
   prescription rule and test price before anything can be added. Same-salt
   options are exact matches (composition + strengths + form) and each one
   opens its own page: nothing is ever substituted automatically, and the
   pharmacist confirms before dispensing. There is no stock anywhere in
   MediNearby, so this page never claims any -- an order goes to all linked
   pharmacies and the first one with the item accepts it. */

(async function () {
  const $ = (id) => document.getElementById(id);
  const productId = Number($("product-page").dataset.productId);
  const box = $("product-detail");

  let data, config;
  try {
    [data, config] = await Promise.all([
      MN.api(`/api/products/${productId}`),
      MN.api("/api/config"),
    ]);
  } catch (err) {
    box.setAttribute("aria-busy", "false");
    box.innerHTML = err.status === 404
      ? `<div class="empty-state"><h3>This item is not in the library</h3>
           <p>It may have been removed from the pilot catalog.</p>
           <a class="btn btn-primary empty-action" href="/">Browse all items</a></div>`
      : `<p class="error">${MN.escape(err.message)}</p>`;
    return;
  }

  const p = data.product;
  const nonDrug = ["non-drug", "ayurvedic"].includes(p.schedule);
  document.title = `${p.name} - MediNearby`;
  let cart = MN.cart.read();
  let quantity = cart.get(p.id) || 1;

  const nextStep = p.blocked ? ""
    : p.prescription_required
      ? `<div class="detail-next detail-next-rx">
           <strong>A prescription is needed for this medicine</strong>
           <p>At checkout you will upload a clear photo of the paper
              prescription. It is checked before the order is sent, and the
              accepting pharmacist verifies it personally before a rider is
              called. Only that pharmacist can see it.</p></div>`
      : `<div class="detail-next">
           <strong>No prescription needed</strong>
           <p>${nonDrug ? "Add this item to your cart and check out - no upload, no extra steps."
                        : "Add it to your cart and check out - no prescription upload for this medicine."}</p></div>`;

  const alternatives = data.alternatives || [];
  box.setAttribute("aria-busy", "false");
  box.innerHTML = `
    <article class="detail-card">
      <figure class="detail-media">
        <img src="${MN.escape(MN.productImage(p))}" alt="${MN.escape(MN.productAlt(p))}"
             width="600" height="600" decoding="async"
             onerror="this.onerror=null;this.src='/static/icons/logo-mark.png'">
        ${p.image_kind === "real_photo" ? ""
          : "<figcaption>Pack illustration - actual pack may look different</figcaption>"}
      </figure>
      <div class="detail-body">
        <p class="product-cat">${MN.escape(p.category)}</p>
        <h1>${MN.escape(p.name)}</h1>
        ${p.composition_text ? `<p class="detail-salt">${
          nonDrug ? "" : "<span>Composition</span> "}${MN.escape(p.composition_text)}</p>` : ""}
        <p class="detail-pack">${MN.escape(p.dosage_form)} &middot; ${MN.escape(p.pack_size)}</p>
        <p class="detail-badges">${MN.rxBadge(p)}
          <span class="in-cart-note" id="in-cart-note"></span></p>
        ${p.blocked
          ? `<div class="detail-blocked" role="status">
               <strong>Not available for delivery</strong>
               <p>${MN.escape(p.blocked_reason || "This item cannot be ordered for delivery on MediNearby.")}</p>
               <a class="btn btn-ghost empty-action" href="/">Browse other items</a>
             </div>`
          : `<p class="detail-price"><span>${MN.rupees(p.price_paise)}</span>
               <small>test price &middot; pilot library</small></p>
             ${nextStep}
             <div class="detail-actions" id="detail-actions">
               <div class="detail-qty">
                 <span id="qty-label">Quantity</span>
                 <div class="stepper stepper-large" role="group" aria-labelledby="qty-label">
                   <button type="button" id="qty-minus" aria-label="One less">&minus;</button>
                   <output id="qty-value" aria-label="Quantity">${quantity}</output>
                   <button type="button" id="qty-plus" aria-label="One more">+</button>
                 </div>
               </div>
               <button type="button" class="btn btn-primary add-cart-btn" id="add-cart"></button>
             </div>
             <button type="button" class="cart-remove detail-remove" id="remove-cart" hidden>
               Remove from cart</button>
             <div id="cart-feedback" aria-live="polite"></div>`}
      </div>
    </article>

    <section class="detail-info" aria-label="Delivery and safety">
      <h2>Delivery in Rohtak</h2>
      <ul class="detail-points">
        <li><strong>About ${config.delivery_estimate_minutes} minutes</strong>
            from your neighbourhood chemist.</li>
        <li>Delivery <strong>${MN.rupees(config.delivery_fee_paise)}</strong> -
            <strong>FREE</strong> on your first order and on orders of
            ${MN.rupees(config.free_delivery_threshold_paise)} or more.
            The exact charge is always shown at checkout before you order.</li>
        <li>Your order is sent to all linked pharmacies; the first one with
            your ${nonDrug ? "item" : "medicine"} accepts it at the price shown.
            We never show stock we have not confirmed.</li>
        <li>Pay on Delivery, or see the demo payment QR at checkout -
            no real online payment in this pilot.</li>
      </ul>
      <h2>Checked before it reaches you</h2>
      <p>The pharmacist confirms ${nonDrug ? "the item" : "the medicine"} before
         it is handed over, and MediNearby Verification lets you check the
         exact pack and its expiry date, scanned at the shop, before the
         rider picks it up. If anything looks wrong, you can refuse that pack.</p>
    </section>

    ${alternatives.length ? `
    <section class="detail-alternatives">
      <p class="section-kicker">Same salt</p>
      <h2>Same composition options</h2>
      <p class="library-note">${MN.escape(data.note)} Tap an option to see its
         own details first - your cart only changes when you add something
         yourself.</p>
      <div class="product-grid alternatives-grid">
        ${alternatives.map((a) => MN.productCard(a, cart.get(a.id) || 0)).join("")}
      </div>
    </section>` : ""}`;

  if (p.blocked) return;

  function refresh(feedback = "") {
    cart = MN.cart.read();
    const inCart = cart.get(p.id) || 0;
    $("qty-value").textContent = quantity;
    $("qty-minus").disabled = quantity <= 1;
    $("qty-plus").disabled = quantity >= 20;
    $("in-cart-note").textContent = inCart ? `In your cart: ${inCart}` : "";
    $("add-cart").textContent = inCart
      ? (quantity === inCart ? "In your cart" : `Update cart to ${quantity}`)
      : `Add to Cart - ${MN.rupees(p.price_paise * quantity)}`;
    $("add-cart").disabled = Boolean(inCart && quantity === inCart && !feedback);
    $("remove-cart").hidden = !inCart;
    if (feedback) {
      $("cart-feedback").innerHTML = `<div class="cart-added">
        <strong>&#10003; ${MN.escape(feedback)}</strong>
        <div class="cart-added-actions">
          <a class="btn btn-primary" href="/#checkout">View cart</a>
          <a class="btn btn-ghost" href="/">Continue shopping</a>
        </div></div>`;
    }
  }

  $("qty-minus").addEventListener("click", () => {
    quantity = Math.max(1, quantity - 1); refresh();
  });
  $("qty-plus").addEventListener("click", () => {
    quantity = Math.min(20, quantity + 1); refresh();
  });
  $("add-cart").addEventListener("click", () => {
    const was = MN.cart.read().get(p.id) || 0;
    MN.cart.set(p.id, quantity);
    refresh(was ? `Cart updated - ${quantity} x ${p.name}`
                : `Added to cart - ${quantity} x ${p.name}`);
    $("cart-feedback").scrollIntoView({ behavior: "smooth", block: "center" });
  });
  $("remove-cart").addEventListener("click", () => {
    MN.cart.set(p.id, 0);
    quantity = 1;
    $("cart-feedback").innerHTML =
      '<p class="cart-note" role="status">Removed from your cart.</p>';
    refresh();
  });
  refresh();
})();
