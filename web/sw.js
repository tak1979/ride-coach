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
  if (sameOrigin && url.pathname.endsWith("/version.json")) return;   // "is there a newer build?" always asks the server
  // the pages themselves come from the server, so a reload shows the latest deploy; the cache is for being offline.
  // Everything they load carries ?v=<build>, so it can be served from the cache.
  e.respondWith(e.request.mode === "navigate" ? networkFirst(e.request) : cacheFirst(e.request));
});

const NAV_TIMEOUT_MS = 4000;   // a weak signal at the track: after this, show the stored page

async function networkFirst(req) {
  const cache = await caches.open(APP_CACHE);
  // no-cache: ask the server even within the 10 minutes GitHub Pages lets a browser reuse a page
  const fresh = fetch(req, { cache: "no-cache" }).then((res) => {
    if (res.ok) cache.put(req, res.clone());
    return res;
  });
  let timer;
  const slow = new Promise((resolve) => { timer = setTimeout(resolve, NAV_TIMEOUT_MS, null); });
  try {
    const res = await Promise.race([fresh, slow]);
    if (res && res.ok) return res;
    return (await cache.match(req, { ignoreSearch: true })) || res || fresh;
  } catch (err) {   // offline
    const hit = await cache.match(req, { ignoreSearch: true });
    if (hit) return hit;
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

async function cacheFirst(req) {
  const cache = await caches.open(APP_CACHE);
  const hit = await cache.match(req);
  if (hit) {
    // refresh unversioned same-origin files in the background. A ?v=<build> file is left as it is: the server only
    // has the latest content, which must not be stored under an older build's address.
    const url = new URL(req.url);
    if (url.origin === self.location.origin && !url.searchParams.has("v")) fetch(req).then((r) => r.ok && cache.put(req, r)).catch(() => {});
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
