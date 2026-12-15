"use strict";
/* Login screens only. The server decides what exists behind them: this
   file holds no catalog, no console and no data, and after a successful
   login the page simply reloads so the server can send the real app. */

(function () {
  const $ = (id) => document.getElementById(id);

  async function submit(form, errorBox, path, body, done, onError) {
    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    try {
      await MN.api(path, { method: "POST", body });
      done();
    } catch (err) {
      if (onError && onError(err)) { button.disabled = false; return; }
      MN.showError(errorBox, err.message);
      button.disabled = false;
    }
  }

  const customer = $("customer-auth");
  if (customer) {
    // Where to go after login (e.g. back to a tracking link). Only a
    // same-site path the server itself put here is ever used.
    const next = /^\/(?!\/)/.test(customer.dataset.next || "")
      ? customer.dataset.next : "/";
    const loginForm = $("customer-login-form");
    const signupForm = $("customer-signup-form");
    function tab(signup) {
      loginForm.hidden = signup;
      signupForm.hidden = !signup;
      $("tab-login").classList.toggle("active", !signup);
      $("tab-signup").classList.toggle("active", signup);
    }
    $("tab-login").addEventListener("click", () => tab(false));
    $("tab-signup").addEventListener("click", () => tab(true));
    loginForm.addEventListener("submit", (event) => {
      event.preventDefault();
      const form = new FormData(event.target);
      submit(event.target, $("login-error"), "/api/auth/customer/login",
        { mobile: form.get("mobile"), password: form.get("password") },
        () => { window.location.href = next; });
    });
    signupForm.addEventListener("submit", (event) => {
      event.preventDefault();
      const form = new FormData(event.target);
      submit(event.target, $("signup-error"), "/api/auth/customer/signup",
        { name: form.get("name"), mobile: form.get("mobile"),
          password: form.get("password") },
        () => { window.location.href = next; },
        (err) => {
          if (err.code !== "account_exists") return false;
          tab(false); // same mobile: straight to login, number filled in
          loginForm.elements.mobile.value = form.get("mobile") || "";
          MN.showError($("login-error"), err.message);
          loginForm.elements.password.focus();
          return true;
        });
    });
  }

  const portal = $("portal-auth");
  if (portal) {
    $("portal-login-form").addEventListener("submit", (event) => {
      event.preventDefault();
      const form = new FormData(event.target);
      submit(event.target, $("login-error"), "/api/auth/login",
        { username: form.get("username"), password: form.get("password"),
          role: portal.dataset.role },
        () => window.location.reload());
    });
  }
})();
