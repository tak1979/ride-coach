"use strict";
// 新しい版が公開されていたら「更新」ボタンを出す。ホーム画面に登録したアプリは再読み込みの操作が無く、
// 開き直しても前の画面が復帰するだけのことがあるので、画面に戻ったときにも確かめる。
// 読むのはこのサイトの version.json（ビルドの版だけ）。圏外なら何もしない。
(function () {
  const BUILD = "__BUILD__"; // replaced by web/build_site.py
  let shown = false;

  async function latest() {
    try {   // a fresh query each time, so neither the HTTP cache nor an older service worker answers it
      const r = await fetch(`version.json?t=${Date.now()}`, { cache: "no-store" });
      return r.ok ? (await r.json()).build || null : null;
    } catch (e) { return null; }
  }

  function show() {
    shown = true;
    const bar = document.createElement("div");
    bar.id = "updateBar";
    bar.setAttribute("role", "status");
    bar.style.cssText = "position:fixed;left:8px;right:8px;bottom:calc(8px + var(--runbar,0px) + env(safe-area-inset-bottom,0px));z-index:20;display:flex;gap:10px;"
      + "align-items:center;justify-content:space-between;padding:10px 12px;border-radius:8px;background:#1a2530;color:#e8eef4;"
      + "border:1px solid #f0a030;box-shadow:0 4px 12px #000a;font-size:.9rem";
    const text = document.createElement("span");
    text.textContent = "新しい版があります（走行データは消えません）";
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = "更新";
    button.style.cssText = "min-height:40px;padding:6px 18px;white-space:nowrap";
    button.onclick = () => location.reload();
    bar.append(text, button);
    document.body.append(bar);
  }

  async function check() {
    if (shown) return;
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.getRegistration().then((reg) => reg && reg.update()).catch(() => {});
    }
    const build = await latest();
    if (!shown && build && build !== BUILD) show();
  }

  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") check(); });
  window.addEventListener("pageshow", (e) => { if (e.persisted) check(); });
  check();
})();
