/* WRONGWAY service worker: keeps the app shell usable offline and lets a
   citizen start a report on a dead stretch of road. Reports themselves are
   queued in IndexedDB by report.js and replayed when connectivity returns. */
const CACHE = "wrongway-shell-v32";
const SHELL = [
  "/",
  "/report",
  "/dashboard",
  "/history",
  "/brief",
  "/sensor",
  "/static/manifest.webmanifest",
  "/static/img/icon.svg",
  "/static/img/icon-192.png",
  "/static/img/icon-512.png",
  "/static/css/style.css",
  "/static/css/landing.css",
  "/static/css/report-experience.css",
  "/static/vendor/leaflet/leaflet.css",
  "/static/vendor/leaflet/leaflet.js",
  "/static/vendor/leaflet/images/marker-icon.png",
  "/static/vendor/leaflet/images/marker-icon-2x.png",
  "/static/vendor/leaflet/images/marker-shadow.png",
  "/static/js/basemap.js",
  "/static/js/common.js",
  "/static/js/home.js",
  "/static/js/voice.js",
  "/static/js/report.js",
  "/static/js/dashboard.js",
  "/static/js/history.js",
  "/static/js/brief.js",
  "/static/js/sensor.js",
  "/static/img/ring-road-dusk.jpg",
  "/static/img/junction-night.jpg",
  "/static/img/road-night.jpg",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key)))
    )
  );
  event.waitUntil(self.clients.claim());
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return; // never cache mutations
  const url = new URL(request.url);
  if (url.pathname.startsWith("/api/")) return; // API is live data
  if (url.origin !== self.location.origin) return;
  // Network-first for app shell pages and scripts so deploys appear immediately,
  // falling back to the cached PWA shell when offline.
  event.respondWith(
    fetch(request)
      .then((response) => {
        if (response && response.status === 200 && response.type === "basic") {
          const copy = response.clone();
          caches.open(CACHE).then((cache) => cache.put(request, copy));
        }
        return response;
      })
      .catch(() => caches.match(request, { ignoreSearch: true }).then((cached) => {
        if (cached) return cached;
        if (request.mode === "navigate") return caches.match("/");
        return Response.error();
      }))
  );
});
