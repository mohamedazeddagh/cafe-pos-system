/* Café POS service worker.
 *
 * Strategy: app shell cache-first (versioned), API/uploads network-only
 * (never cached, realtime untouched), navigations network-first with the
 * cached shell / offline page as fallback.
 *
 * IMPORTANT — after changing any static file, bump CACHE_VERSION below
 * (e.g. "cafe-pos-v3") so installed apps pick up the new shell instead of
 * serving stale JS. skipWaiting + clients.claim make the new version take
 * over immediately on next load.
 */
const CACHE_VERSION = "cafe-pos-v8";
const SHELL = [
  "/",
  "/serveur",
  "/menu",
  "/static/offline.html",
  "/static/style.css",
  "/static/common.js",
  "/static/pwa.js",
  "/static/caisse.js",
  "/static/serveur.js",
  "/static/menu.js",
  "/static/manifest-caisse.webmanifest",
  "/static/manifest-serveur.webmanifest",
  "/static/icons/icon-192.png",
  "/static/icons/icon-512.png",
  "/static/icons/icon-maskable-192.png",
  "/static/icons/icon-maskable-512.png",
  "/static/icons/apple-touch-icon.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_VERSION)
      .then((cache) => cache.addAll(SHELL))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys.filter((k) => k !== CACHE_VERSION).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // API, uploads (product photos) and health: network only, never cached.
  if (!url.pathname.startsWith("/static/") &&
      url.pathname !== "/" && url.pathname !== "/serveur" &&
      url.pathname !== "/caisse" && url.pathname !== "/menu") {
    return; // default network behaviour (WebSocket is not fetch anyway)
  }

  // Page navigations: network-first so a fresh shell wins when the PC is
  // reachable; fall back to the cached page, then the offline message.
  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request)
        .then((res) => {
          const copy = res.clone();
          caches.open(CACHE_VERSION).then((c) => c.put(request, copy));
          return res;
        })
        .catch(async () =>
          (await caches.match(request, { ignoreSearch: true })) ||
          caches.match("/static/offline.html"))
    );
    return;
  }

  // Static shell assets: network-first so updates apply immediately
  // (cache only as offline fallback; stale JS caused real bugs).
  event.respondWith(
    fetch(request).then((res) => {
      if (res.ok) {
        const copy = res.clone();
        caches.open(CACHE_VERSION).then((c) => c.put(request, copy));
      }
      return res;
    }).catch(() => caches.match(request))
  );
});
