"use strict";
/* MediNearby PWA shell cache.
   ONLY public static shell files (CSS/shared JS/icons/manifest) are
   cached. Role JavaScript sits behind the login wall and is never cached. API calls,
   pages/navigations (tracking links are private), orders and prescription
   images are ALWAYS network-only and never stored on the device by us. */
const CACHE = "medinearby-shell-v11";
const SHELL = [
  "/static/css/styles.css",
  "/static/js/common.js",
  "/static/js/login.js",
  "/static/manifest.webmanifest",
  "/static/icons/icon-192.png",
  "/static/icons/icon-512.png",
  "/static/icons/logo-horizontal.png",
  "/static/icons/favicon.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys().then((keys) =>
    Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  const isShell = event.request.method === "GET" &&
    url.origin === self.location.origin && SHELL.includes(url.pathname);
  if (!isShell) return; // network-only: /api/*, pages, images, everything else
  event.respondWith(caches.match(event.request).then((hit) => hit || fetch(event.request)));
});
