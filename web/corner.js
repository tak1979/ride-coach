"use strict";
// コーナー画面（スマホ向けの縦組み）。解析結果のコーナーページ（A4 横の SVG）から地図とグラフを切り出して縦に並べ、
// 数字は文字の表にする。図の描き直しはしない。時刻のカーソルは scrub.js がページと同じように重ねる。
// データは webapi.analyze の scrub（時刻ごとの値と図の位置）と views（コーナーページの表・記号・切り出し幅）。
(function () {
  const $ = (id) => document.getElementById(id);
  const GRAPHS = ["cvG1", "cvG2", "cvG3"];   // speed, lateral G (+ throttle), path radius
  let res = null, sheets = null, at = null;  // the result, the SVG of each report page, the corner shown
  let hooked = false, seq = 0;

  const make = (tag, className, text) => {
    const e = document.createElement(tag);
    if (className) e.className = className;
    if (text != null) e.textContent = text;
    return e;
  };
  const clip = (v, lo, hi) => Math.min(Math.max(v, lo), hi);
  const lapName = (label) => String(label || "").split(" (")[0];

  /** Is there a corner screen for this page of this result? */
  const has = (result, i) => !!(result && result.scrub && result.views && result.views[i]
    && result.scrub.pages[i] && result.scrub.pages[i].some((b) => b.kind === "map"));

  // ids must stay unique when a page's SVG is in the document more than once (clip paths and marker shapes are found by id)
  function copyOf(svg, keep) {
    const c = svg.cloneNode(true), tail = `-cv${++seq}`;
    c.querySelectorAll(".scrub-layer, metadata").forEach((e) => e.remove());
    c.querySelectorAll('[id^="axes_"]').forEach((e) => { if (keep(e.id) === false) e.remove(); });
    const ids = new Set([...c.querySelectorAll("[id]")].map((e) => e.id));
    for (const e of [c, ...c.querySelectorAll("*")]) {
      if (ids.has(e.id)) e.id += tail;
      for (const a of [...e.attributes]) {
        let v = a.value.replace(/url\(#([^)]+)\)/g, (m, id) => (ids.has(id) ? `url(#${id}${tail})` : m));
        if (a.localName === "href" && v.startsWith("#") && ids.has(v.slice(1))) v += tail;
        if (v !== a.value) a.value = v;
      }
    }
    return c;
  }
  const crop = (svg, x, y, w, h) => {
    svg.setAttribute("viewBox", [x, y, w, h].map((v) => v.toFixed(2)).join(" "));
    svg.style.aspectRatio = `${w} / ${h}`;
  };

  /** The map follows the two laps: the map's frame cut to 3:2, around where they are now. */
  function follow(t) {
    const b = at.map, st = RideScrub.state(res.scrub, t);
    const X = (v) => b.bbox[0] + ((v - b.xlim[0]) / (b.xlim[1] - b.xlim[0])) * (b.bbox[2] - b.bbox[0]);
    const Y = (v) => b.bbox[3] - ((v - b.ylim[0]) / (b.ylim[1] - b.ylim[0])) * (b.bbox[3] - b.bbox[1]);
    const inside = [st.ref, st.cmp].filter((p) => p && p.x >= b.xlim[0] && p.x <= b.xlim[1] && p.y >= b.ylim[0] && p.y <= b.ylim[1]);
    const pts = inside.length ? inside : [st.ref];
    const cx = pts.reduce((s, p) => s + X(p.x), 0) / pts.length, cy = pts.reduce((s, p) => s + Y(p.y), 0) / pts.length;
    const bw = b.bbox[2] - b.bbox[0], bh = b.bbox[3] - b.bbox[1], wide = bw / bh > 1.5;
    const w = wide ? bh * 1.5 : bw, h = wide ? bh : bw / 1.5;
    crop(at.mapSvg, clip(cx - w / 2, b.bbox[0], b.bbox[2] - w), clip(cy - h / 2, b.bbox[1], b.bbox[3] - h), w, h);
  }
  function values(t) {
    const st = RideScrub.state(res.scrub, t), colors = res.scrub.colors;
    const fill = (id, pick) => {
      const spans = [["ref", st.ref], ["cmp", st.cmp]].filter(([, v]) => v).map(([who, v]) => {
        const e = make("i", "", pick(v));
        e.style.color = who === "ref" ? "var(--ref)" : "var(--cmp)";
        e.style.borderColor = colors[who];
        return e;
      });
      $(id).replaceChildren(...spans);
    };
    fill("cvV", (v) => (v.speed == null ? "-" : v.speed.toFixed(0)));
    fill("cvA", (v) => (v.ay == null ? "-" : Math.abs(v.ay).toFixed(2)));
  }
  function onTime(t) {
    if (!at) return;
    follow(t);
    values(t);
  }

  /** Drag (or tap) on a graph: the time at which the analysed lap is at that distance. A mostly vertical swipe scrolls. */
  function dragOn(host) {
    let from = null, dragging = false;
    const go = (e) => {
      if (!at) return;
      const r = host.getBoundingClientRect(), b = at.dist, [x0, x1] = res.views[at.page].crop_x;
      const x = x0 + ((e.clientX - r.left) / r.width) * (x1 - x0);
      const s = b.off + b.xlim[0] + ((x - b.bbox[0]) / (b.bbox[2] - b.bbox[0])) * (b.xlim[1] - b.xlim[0]);
      RideScrub.stop();
      RideScrub.setT(clip(RideScrub.timeAt(res.scrub.ref, s), at.win[0], at.win[1]));
    };
    host.addEventListener("pointerdown", (e) => { from = [e.clientX, e.clientY]; dragging = false; });
    host.addEventListener("pointermove", (e) => {
      if (!from || !e.buttons) { from = null; return; }   // a mouse released outside the graph
      if (!dragging && Math.abs(e.clientX - from[0]) > 8 && Math.abs(e.clientX - from[0]) > Math.abs(e.clientY - from[1])) {
        dragging = true;
        host.setPointerCapture(e.pointerId);
      }
      if (dragging) go(e);
    });
    host.addEventListener("pointerup", (e) => { if (from && !dragging && Math.hypot(e.clientX - from[0], e.clientY - from[1]) < 8) go(e); from = null; });
    host.addEventListener("pointercancel", () => { from = null; });
  }

  /** Fill the screen with the corner of report page `i`. */
  function show(i) {
    const view = res.views[i], boxes = res.scrub.pages[i], map = boxes.find((b) => b.kind === "map");
    const dists = boxes.filter((b) => b.kind === "dist");
    const dist = dists[0];
    RideScrub.stop();
    const lap = res.scrub.ref;
    const win = [RideScrub.timeAt(lap, dist.off + dist.xlim[0]), RideScrub.timeAt(lap, dist.off + dist.xlim[1])];
    at = { page: i, map, dist, win };
    RideScrub.setWindow(win);

    $("cvName").textContent = `コーナー ${view.label}`;
    for (const b of $("cvNav").children) {
      const on = Number(b.dataset.page) === i;
      b.setAttribute("aria-current", String(on));
      if (on) $("cvNav").scrollLeft = b.offsetLeft - ($("cvNav").clientWidth - b.offsetWidth) / 2;
    }
    $("cvTake").textContent = view.take || "";

    // the map, and the three graphs cut from the column they are in
    const sheet = sheets[i];
    at.mapSvg = copyOf(sheet, (id) => id === "axes_1");
    $("cvMap").replaceChildren(at.mapSvg);
    const [x0, x1] = view.crop_x;
    GRAPHS.forEach((id, k) => {
      const b = dists[k], svg = copyOf(sheet, (a) => a !== "axes_1");
      crop(svg, x0, b.bbox[1] - 5, x1 - x0, b.bbox[3] - b.bbox[1] + 10);
      $(id).replaceChildren(svg);
    });
    $("cvCredit").textContent = view.credit || "";

    // distance from the slowest point, under the graphs
    const span = dist.xlim[1] - dist.xlim[0], step = span > 200 ? 50 : 20;
    const ticks = [];
    for (let m = Math.ceil(dist.xlim[0] / step) * step; m <= dist.xlim[1]; m += step) {
      const t = make("span", "", String(m));
      const x = dist.bbox[0] + ((m - dist.xlim[0]) / span) * (dist.bbox[2] - dist.bbox[0]);
      t.style.left = `${(((x - x0) / (x1 - x0)) * 100).toFixed(1)}%`;
      ticks.push(t);
    }
    $("cvAx").replaceChildren(...ticks, make("em", "", "最低速の点からの距離 m"));

    // the numbers
    const two = !!res.scrub.cmp;
    const head = make("tr");
    ["項目", lapName(res.scrub.ref.label)].concat(two ? ["比較", "差"] : []).forEach((h) => head.append(make("th", "", h)));
    const rows = view.table.map((cells) => {
      const tr = make("tr");
      cells.forEach((c, k) => tr.append(make(k ? "td" : "th", "", c)));
      return tr;
    });
    $("cvTable").replaceChildren(head, ...rows);
    $("cvKey").replaceChildren(...view.marks.map(([mk, text]) => make("li", "", `${{ v: "▼", s: "■", o: "●", "*": "★", D: "◆", P: "✚" }[mk] || mk} ${text}`)),
      make("li", "", "走行ラインは、実線＝加速・点線＝減速"), make("li", "", "色は、オレンジ＝解析した周・青＝比較周。走っている丸は、塗り＝加速・白抜き＝減速"));

    for (const svg of [at.mapSvg, ...GRAPHS.map((id) => $(id).firstChild)]) RideScrub.attachPage(svg, i);
    $("cvBar").replaceChildren(RideScrub.makeBar({ range: win }));
    RideScrub.setT(RideScrub.timeAt(lap, dist.off));   // start at the slowest point
    onTime(RideScrub.time());
    $("cvScroll").scrollTop = 0;
  }

  /** Show the corner screen. o: {result, sheets: SVG of each report page, page, stale} */
  function open(o) {
    res = o.result;
    sheets = o.sheets;
    if (!hooked) {
      hooked = true;
      RideScrub.onTime(onTime);
      GRAPHS.forEach((id) => dragOn($(id)));
    }
    const nav = $("cvNav");
    const corners = res.corners || [], first = res.pages.length - corners.length;
    const overview = make("button", "", "概要");
    overview.type = "button";
    overview.onclick = () => o.toOverview();
    nav.replaceChildren(overview, ...corners.map((label, k) => {
      const b = make("button", "", label);
      b.type = "button";
      b.dataset.page = first + k;
      b.setAttribute("aria-label", `コーナー ${label}`);
      b.disabled = !has(res, first + k);
      b.onclick = () => show(first + k);
      return b;
    }));
    const laps = [make("i", "", `● ${lapName(res.scrub.ref.label)}`)];
    laps[0].style.color = "var(--ref)";
    if (res.scrub.cmp) {
      laps.push(make("i", "", `● ${lapName(res.scrub.cmp.label)}`));
      laps[1].style.color = "var(--cmp)";
    }
    $("cvLaps").replaceChildren(...laps);
    $("cvStale").hidden = !o.stale;
    $("corner").hidden = false;
    show(o.page);
  }

  function close() {
    if (!at) return;
    RideScrub.stop();
    RideScrub.setWindow(null);
    at = null;
    $("corner").hidden = true;
    for (const id of ["cvMap", "cvBar", ...GRAPHS]) $(id).replaceChildren();
  }

  /** Back on top after the enlarged page: its bar covers the whole lap, so bring the time into this corner again. */
  function resume() {
    if (at) RideScrub.setT(clip(RideScrub.time(), at.win[0], at.win[1]));
  }

  window.RideCorner = { has, open, close, resume, isOpen: () => !!at, page: () => (at ? at.page : null) };
})();
