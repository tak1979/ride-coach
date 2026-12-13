// Offline cache + Web Share Target receiver. Nothing is sent anywhere: files shared into the app are
// parked in a local cache until the page picks them up.
const VERSION = "__BUILD__"; // replaced by web/build_site.py on every deploy
const APP_CACHE = "ride-coach-app-" + VERSION;
const SHARE_CACHE = "ride-coach-shared";
const PYODIDE_HOST = "cdn.jsdelivr.net";

self.addEventListener("install", () => self.skipWaiting());

self.addEventListener("activate", (e) => {
  e.waitUntil((async () => {
    for (const k of await caches.keys()) {
      if (k.startsWith("ride-coach-app-") && k !== APP_CACHE) await caches.delete(k);
    }
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method === "POST" && url.pathname.endsWith("/share-target")) {
    e.respondWith(receiveShare(e.request));
    return;
  }
  if (e.request.method !== "GET") return;
  const sameOrigin = url.origin === self.location.origin;
  if (!sameOrigin && url.hostname !== PYODIDE_HOST) return;
  e.respondWith(cacheFirst(e.request));
});

async function cacheFirst(req) {
  const cache = await caches.open(APP_CACHE);
  const hit = await cache.match(req);
  if (hit) {
    // refresh same-origin files in the background so a new deploy shows up on the next visit
    if (new URL(req.url).origin === self.location.origin) fetch(req).then((r) => r.ok && cache.put(req, r)).catch(() => {});
    return hit;
  }
  const res = await fetch(req);
  if (res.ok) cache.put(req, res.clone());
  return res;
}

async function receiveShare(request) {
  try {
    const form = await request.formData();
    const file = form.get("csv");
    if (file && file.size) {
      const cache = await caches.open(SHARE_CACHE);
      await cache.put("incoming", new Response(file, { headers: { "X-File-Name": encodeURIComponent(file.name || "shared.csv") } }));
    }
  } catch (err) { /* the page shows the normal file picker if nothing arrived */ }
  return Response.redirect("./?shared=1", 303);
}
