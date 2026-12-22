// web/sw.js: pages come from the server (cache only offline); web/update.js: the 「更新」 button for a newer build
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";

const src = (name) => fs.readFileSync(new URL(`../${name}`, import.meta.url), "utf8");

function worker(server) {   // sw.js with a fake cache and network
  const store = new Map(), handlers = {}, asked = [];
  const key = (req) => req.url;
  const cache = {
    match: async (req, o) => store.get(key(req)) || (o && o.ignoreSearch
      ? [...store].find(([u]) => u.split("?")[0] === key(req).split("?")[0])?.[1] : undefined),
    put: async (req, res) => { store.set(key(req), res); },
  };
  const ctx = {
    URL, Response, Promise, clearTimeout, setTimeout,
    caches: { open: async () => cache, keys: async () => [], delete: async () => {} },
    self: { location: { origin: "https://x.test" }, addEventListener: (n, f) => { handlers[n] = f; }, skipWaiting() {}, clients: { claim() {} } },
    fetch: (req, init) => { asked.push([req.url, init && init.cache]); return server(req); },
  };
  vm.runInContext(src("sw.js"), vm.createContext(ctx));
  const get = (url, mode = "no-cors") => {
    let answer;
    handlers.fetch({ request: { url, mode, method: "GET" }, respondWith: (p) => { answer = p; } });
    return answer;
  };
  return { get, store, asked };
}
const page = (body) => ({ ok: true, body, clone() { return this; } });

test("a page comes from the server even when one is stored; offline the stored one is shown", async () => {
  let online = "new";
  const w = worker(async () => { if (!online) throw new TypeError("offline"); return page(online); });
  w.store.set("https://x.test/ride-coach/", page("old"));
  assert.equal((await w.get("https://x.test/ride-coach/", "navigate")).body, "new");
  assert.equal(w.asked[0][1], "no-cache");                                        // not the browser's 10-minute copy
  online = null;
  assert.equal((await w.get("https://x.test/ride-coach/", "navigate")).body, "new");
  assert.equal((await w.get("https://x.test/ride-coach/?shared=1", "navigate")).body, "new");
});

test("versioned files stay as stored; version.json is left to the network", async () => {
  const w = worker(async () => page("server"));
  w.store.set("https://x.test/ride-coach/app.js?v=1", page("build 1"));
  assert.equal((await w.get("https://x.test/ride-coach/app.js?v=1")).body, "build 1");
  assert.equal(w.asked.length, 0);
  assert.equal(w.get("https://x.test/ride-coach/version.json?t=5"), undefined);
});

async function openPage(serverBuild) {   // update.js in a page built as "A"
  const made = [], on = {};
  const node = () => ({ style: {}, setAttribute() {}, append(...c) { this.children = c; } });
  let build = serverBuild, reloaded = 0;
  const ctx = {
    Date, navigator: {}, location: { reload: () => reloaded++ },
    window: { addEventListener() {} },
    document: { visibilityState: "visible", createElement: node, body: { append: (e) => made.push(e) },
                addEventListener: (n, f) => { on[n] = f; } },
    fetch: async () => { if (!build) throw new TypeError("offline"); return { ok: true, json: async () => ({ build }) }; },
  };
  vm.runInContext(src("update.js").replace("__BUILD__", "A"), vm.createContext(ctx));
  const settle = () => new Promise((r) => setTimeout(r, 0));
  await settle();
  return { made, deploy: async (b) => { build = b; on.visibilitychange(); await settle(); }, reloads: () => reloaded };
}

test("the update button appears once, only for a different build, also on coming back to the app", async () => {
  const same = await openPage("A");
  assert.equal(same.made.length, 0);
  await same.deploy(null);                  // offline: nothing
  assert.equal(same.made.length, 0);
  await same.deploy("B");
  await same.deploy("C");
  assert.equal(same.made.length, 1);
  same.made[0].children[1].onclick();
  assert.equal(same.reloads(), 1);
});
