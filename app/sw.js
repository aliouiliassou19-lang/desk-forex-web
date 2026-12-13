/* Desk Forex V2 : service worker. Garde le squelette de l'app pour l'ouvrir sans reseau ;
 * les donnees (scanner, annonces) viennent toujours du reseau. */
const CACHE = "desk-forex-v2-7";
const SHELL = ["./", "index.html", "style.css?v=7", "core.js?v=7", "app.js?v=7", "chart.js?v=7", "scanner.js?v=7", "aujourdhui.js?v=7", "fondamental.js?v=7", "journal.js?v=7",
  "vendor/lightweight-charts-4.2.0.js", "icon.svg", "manifest.webmanifest"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== self.location.origin) return;     // donnees externes : reseau seulement
  e.respondWith(caches.match(e.request).then((hit) => hit || fetch(e.request)));
});
