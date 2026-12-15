"use strict";
/* My orders: this account's orders only, from the server. */

(async function () {
  const box = document.getElementById("my-orders");
  try {
    const { orders } = await MN.api("/api/customer/orders");
    box.innerHTML = orders.length ? orders.map((order) => `
      <article class="card">
        <div class="order-head">
          <strong>${MN.escape(order.code)}</strong>
          <span class="badge ${order.status}">${MN.statusLabel[order.status] || MN.escape(order.status)}</span>
          ${MN.delayBadge(order)}${MN.verificationBadge(order)}
        </div>
        ${MN.countdownHtml(order)}${MN.scenarioBanner(order)}
        <p class="muted small">Placed ${new Date(order.created_at).toLocaleString("en-IN",
          { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}${
          order.pharmacy ? " - " + MN.escape(order.pharmacy.name) : ""}</p>
        ${MN.itemsTable(order)}
        <div class="actions">
          <a class="btn btn-primary" href="/orders/${order.id}">Track this order</a>
        </div>
      </article>`).join("")
      : '<p class="muted">No orders yet. Your first order gets FREE delivery - ' +
        '<a href="/">order medicines</a>.</p>';
    mnTickCountdowns();
  } catch (err) {
    if (err.status === 401) { window.location.href = "/"; return; }
    MN.showError(document.getElementById("orders-error"), err.message);
    box.innerHTML = "";
  }
})();
