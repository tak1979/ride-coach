"use strict";
// シークバー（周内の時間）。解析結果のページ（SVG）の上に時刻カーソルを重ね、その時刻の値を出す。
// 時間軸は「その周のスタートからの時間」。比較周（教師データ・同じ走行の別の周）も同じ周内時間で読む。
// データは analysis/ride_report/webapi.py の scrub_data（時刻ごとの速度・位置など＋各ページの図の位置）。
// 外へは何も送らない（計測にも載せない）。
(function () {
  let NS = null;   // the SVG namespace, taken from the page's own <svg> (so no address is written here)
  const KEYS = ["s", "x", "y", "speed", "rpm", "throttle", "ay", "ax"];
  const S = { data: null, t: 0, layers: [], bars: [], raf: 0, align: false, bike: false, win: null };
  const listeners = [];   // told the time on every change (the corner screen's numbers and map)

  /** The lap's values at lap time t (linear between rows). Past the lap's end the last row is kept (ended = true). */
  function at(ch, t) {
    const T = ch.t, n = T.length;
    const tt = Math.min(Math.max(t, T[0]), T[n - 1]);
    let lo = 0, hi = n - 1;
    while (hi - lo > 1) { const m = (lo + hi) >> 1; if (T[m] <= tt) lo = m; else hi = m; }
    const f = hi === lo ? 0 : (tt - T[lo]) / (T[hi] - T[lo]);
    const out = { ended: t > T[n - 1] };
    for (const k of KEYS) {
      const a = ch[k];
      const p = a ? a[lo] : null, q = a ? a[hi] : null;
      out[k] = p == null || q == null ? null : p + (q - p) * f;
    }
    return out;
  }

  /** Sector ends as lap times: [0, ...gate crossings, lap end]. */
  const edges = (m, T) => [0].concat(m, [T]);
  /** The comparison lap's own time for the analysed lap's time t. With 「揃える」 on (and sector marks present) the
   *  comparison lap starts each sector together with the analysed lap and then runs at its own pace (no stretching);
   *  if it gets to the end of its sector first, it waits there for the analysed lap's next sector start.
   *  Off: both run on the same lap time. */
  function cmpTime(data, t) {
    if (!S.align || !data.marks || !data.cmp) return t;
    const r = edges(data.marks.ref, data.ref.t[data.ref.t.length - 1]);
    const c = edges(data.marks.cmp, data.cmp.t[data.cmp.t.length - 1]);
    let k = 0;
    while (k < r.length - 2 && t >= r[k + 1]) k++;
    return Math.min(c[k] + (t - r[k]), c[k + 1]);
  }
  /** Which sector (1..) the analysed lap is in at time t, or null without marks. */
  function sectorNo(data, t) {
    if (!data.marks) return null;
    const r = edges(data.marks.ref, data.ref.t[data.ref.t.length - 1]);
    let k = 0;
    while (k < r.length - 2 && t >= r[k + 1]) k++;
    return k + 1;
  }

  /** Is the lap speeding up at lap time t (speed 0.3 s later >= 0.3 s earlier)? Constant speed counts as speeding up. */
  const accelerating = (ch, t) => {
    const a = at(ch, t - 0.15).speed, b = at(ch, t + 0.15).speed;
    return a == null || b == null ? true : b >= a;
  };

  /** Both laps at lap time t. The comparison lap's distance is scaled to the analysed lap's length, as the graphs draw it. */
  function state(data, t) {
    const ref = at(data.ref, t);
    ref.acc = accelerating(data.ref, t);
    let cmp = null;
    if (data.cmp) {
      cmp = at(data.cmp, cmpTime(data, t));
      cmp.sScaled = cmp.s * (data.ref.len / data.cmp.len);
      cmp.acc = accelerating(data.cmp, cmpTime(data, t));
    }
    return { ref, cmp, t };
  }

  const px = (b, v) => b.bbox[0] + ((v - b.xlim[0]) / (b.xlim[1] - b.xlim[0])) * (b.bbox[2] - b.bbox[0]);
  const py = (b, v) => b.bbox[3] - ((v - b.ylim[0]) / (b.ylim[1] - b.ylim[0])) * (b.bbox[3] - b.bbox[1]);
  const within = (b, x, y) => x >= b.xlim[0] && x <= b.xlim[1] && (y === undefined || (y >= b.ylim[0] && y <= b.ylim[1]));

  /** Where each marked graph shows the lap at this moment: [{kind, ref: {x, y}|null, cmp: ..., ended}], x/y in SVG units. */
  function positions(boxes, st) {
    return boxes.map((b) => {
      const one = (v, who) => {
        if (!v) return null;
        if (b.kind === "dist") {
          const d = (who === "cmp" ? v.sScaled : v.s) - b.off;
          return v.s != null && within(b, d) ? { x: px(b, d) } : null;
        }
        const [dx, dy] = b.kind === "map" ? [v.x, v.y] : [v.ay, v.ax];
        return dx != null && dy != null && within(b, dx, dy) ? { x: px(b, dx), y: py(b, dy) } : null;
      };
      return { kind: b.kind, ref: one(st.ref, "ref"), cmp: one(st.cmp, "cmp"), cmpEnded: !!(st.cmp && st.cmp.ended) };
    });
  }

  const fmtT = (t) => t.toFixed(2);
  /** The lap time at which the lap has covered `dist` metres (clamped to the lap). */
  function timeAt(ch, dist) {
    const d = ch.s, n = d.length;
    if (dist <= d[0]) return ch.t[0];
    if (dist >= d[n - 1]) return ch.t[n - 1];
    let lo = 0, hi = n - 1;
    while (hi - lo > 1) { const m = (lo + hi) >> 1; if (d[m] <= dist) lo = m; else hi = m; }
    return ch.t[lo] + ((dist - d[lo]) / (d[hi] - d[lo] || 1)) * (ch.t[hi] - ch.t[lo]);
  }
  const shortLabel = (s) => String(s || "").split(" (")[0];
  const num = (v, d) => (v == null ? "-" : v.toFixed(d));

  /** The readout under the bar: one row per lap. */
  function readout(data, t) {
    const st = state(data, t);
    const row = (v, label, color) => {
      const parts = [`速度 ${num(v.speed, 0)} km/h`];
      if (v.rpm != null) parts.push(`回転 ${num(v.rpm, 0)} rpm`);
      if (v.throttle != null) parts.push(`アクセル ${num(v.throttle, 0)}%`);
      if (v.ay != null) parts.push(`横G ${num(Math.abs(v.ay), 2)}`);
      if (v.ax != null) parts.push(`前後G ${v.ax >= 0 ? "+" : "−"}${num(Math.abs(v.ax), 2)}`);
      return { color, label: shortLabel(label), text: parts.join("　"), dist: `${num(v.s, 0)} m`, ended: v.ended };
    };
    const rows = [row(st.ref, data.ref.label, data.colors.ref)];
    if (st.cmp) {
      const r = row(st.cmp, data.cmp.label, data.colors.cmp);
      const gap = st.cmp.s - st.ref.s;   // metres actually ridden; + = the comparison lap is further along at this lap time
      r.dist = st.cmp.ended ? "周回済み" : `${num(st.cmp.s, 0)} m（走行距離の差 ${gap >= 0 ? "+" : "−"}${Math.abs(gap).toFixed(0)} m）`;
      rows.push(r);
    }
    return rows;
  }

  /** The gauges under the bar: rpm and throttle only, the same parameter for both laps one above the other.
   *  Each gauge: {key, label, max, vals:[ref fraction, cmp fraction|null]} (fractions 0..1, null = no value). */
  function gaugeSpec(data) {
    const top = (a) => (a ? a.reduce((m, v) => (v != null && v > m ? v : m), 0) : 0);
    const out = [];
    const rpmMax = Math.max(top(data.ref.rpm), top(data.cmp && data.cmp.rpm));
    if (data.ref.rpm && rpmMax > 0) out.push({ key: "rpm", label: "回転数", max: Math.ceil(rpmMax / 1000) * 1000 });
    if (data.ref.throttle) out.push({ key: "throttle", label: "アクセル開度", max: 100 });
    return out;
  }
  function gaugeValues(data, t, spec) {
    const st = state(data, t);
    const frac = (v, g) => (v == null || v[g.key] == null ? null : Math.min(Math.max(v[g.key] / g.max, 0), 1));
    return spec.map((g) => [frac(st.ref, g), st.cmp ? frac(st.cmp, g) : null]);
  }

  // ---------------------------------------------------------------- the bike icon (corner pages, instead of the dot)
  // A simple supermoto seen from straight above: wheels, engine, bodywork and bars as 3-D points (metres; X forward
  // from the middle of the 1475 mm wheelbase of a YZ250F, Y left, Z up), leaned by atan(lateral G). About 2.08 m
  // long. The GPS sits at the handlebar, so the bar's middle is put on the riding line.
  const BIKE_SCALE = 2.5;   // drawn 2.5 times the real size: at real size the lean cannot be read on a phone
  const WB = 0.7375, BAR = [0.4, 0, 1.08];
  const ring = (x0, y, r, z0, n) => Array.from({ length: n }, (_, i) => [x0 + r * Math.cos((2 * Math.PI * i) / n), y, z0 + r * Math.sin((2 * Math.PI * i) / n)]);
  const wheel = (x0, R, w) => [[-w / 2, 0.86], [-w * 0.3, 0.97], [0, 1], [w * 0.3, 0.97], [w / 2, 0.86]].flatMap(([y, f]) => ring(x0, y, R * f, R, 32));
  const slab = (pts, z0, z1 = z0) => pts.flatMap(([x, y]) => [1, -1].flatMap((side) => [[x, side * y, z0], [x, side * y, z1]]));
  const PARTS = [
    ["wheel", wheel(-WB, 0.31, 0.16)], ["wheel", wheel(WB, 0.3, 0.12)],
    ["engine", slab([[-0.24, 0.13], [0.2, 0.17]], 0.3).concat(slab([[-0.3, 0.11], [0.36, 0.12]], 0.62))],
    ["body", slab([[0.3, 0.07], [0.98, 0.045], [0.9, 0.07], [0.55, 0.075]], 0.66)],                                    // front fender
    ["body", slab([[-1.0, 0.05], [-0.92, 0.085], [-0.6, 0.1]], 0.93).concat(slab([[-0.2, 0.115]], 0.93))],            // tail and seat
    ["body", slab([[-0.25, 0.11], [0, 0.13]], 0.93).concat(slab([[0.22, 0.24], [0.42, 0.21]], 0.8), slab([[0.44, 0.08]], 0.98))],   // tank and shrouds
    ["body", slab([[0.52, 0.1], [0.6, 0.09]], 0.8, 1.0)],                                                             // number plate
  ];
  function hull(points) {
    const P = points.slice().sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    const half = (Q) => {
      const h = [];
      for (const p of Q) {
        while (h.length > 1) {
          const a = h[h.length - 2], b = h[h.length - 1];
          if ((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) > 0) break;
          h.pop();
        }
        h.push(p);
      }
      h.pop();
      return h;
    };
    return half(P).concat(half(P.slice().reverse()));
  }
  /** The shapes of one bike as [tag, attributes]. (cx, cy) = the handlebar in page units, hdg = heading in radians
   *  (east 0, counter-clockwise), ay = lateral G (+ left), k = page units per metre of the bike as drawn.
   *  Speeding up = filled with the lap's colour, braking = white with a coloured rim (as the dots). */
  function bikeShapes(cx, cy, hdg, ay, color, acc, k, teacher) {
    const lean = Math.atan(ay || 0), cl = Math.cos(lean), sl = Math.sin(lean), c = Math.cos(hdg), sn = Math.sin(hdg);
    const T = (P) => P.map(([X, Y, Z]) => {
      const a = X - BAR[0], b = Y * cl + Z * sl - BAR[2] * sl;
      return [cx + (a * c - b * sn) * k, cy - (a * sn + b * c) * k];
    });
    const pt = (Q) => Q.map((q) => `${q[0].toFixed(2)},${q[1].toFixed(2)}`).join(" ");
    const H = PARTS.map(([name, P]) => [name, hull(T(P))]);
    const lw = Math.max((0.1 * k) / 2.2, 0.6), halo = Math.min(lw * 2, 1.6);
    const bars = pt(T([[0.3, 0.41, 1.06], [0.38, 0.2, 1.08], [0.4, 0, 1.08], [0.38, -0.2, 1.08], [0.3, -0.41, 1.06]]));
    const out = [];
    const poly = (q, attrs) => out.push(["polygon", { points: pt(q), "stroke-linejoin": "round", ...attrs }]);
    const line = (stroke, width) => out.push(["polyline", { points: bars, fill: "none", stroke, "stroke-width": width, "stroke-linecap": "round", "stroke-linejoin": "round" }]);
    for (const [, q] of H) poly(q, { fill: "#fff", stroke: "#fff", "stroke-width": lw + 2 * halo });   // white edge around it all
    line("#fff", lw * 1.7 + 2 * halo);
    for (const [name, q] of H) if (name === "wheel") poly(q, { fill: "#22262b" });
    if (Math.abs(lean) > 0.12) {   // the rim, on the side of the wheel that faces up
      for (const [x0, R, w] of [[-WB, 0.31, 0.16], [WB, 0.3, 0.12]]) {
        for (const [r, fill] of [[0.215, "#c3c9d1"], [0.165, "#22262b"], [0.05, "#c3c9d1"]]) poly(T(ring(x0, (-Math.sign(lean) * w) / 2, r, R, 24)), { fill });
      }
    }
    for (const [name, q] of H) if (name === "engine") poly(q, { fill: "#7d8691", stroke: "#22262b", "stroke-width": lw * 0.45 });
    for (const [name, q] of H) if (name === "body") poly(q, acc ? { fill: color, stroke: "#fff", "stroke-width": lw * 0.35 } : { fill: "#fff", stroke: color, "stroke-width": lw });
    line(color, lw * 1.5);
    if (teacher) {   // 「教」 on a tag beside the bike (a letter on the body could not be read), on the outer side
      const side = (ay || 0) >= 0 ? 1 : -1, far = 0.45 * k + 11;
      const tx = cx - sn * side * far, ty = cy - c * side * far;
      out.unshift(["line", { x1: cx, y1: cy, x2: tx, y2: ty, stroke: color, "stroke-width": 1 }]);
      out.push(["circle", { cx: tx, cy: ty, r: 6.5, fill: color, stroke: "#fff", "stroke-width": 1.2 }]);
      out.push(["text", { x: tx, y: ty, fill: "#fff", "font-size": 8.5, "font-weight": "bold", "text-anchor": "middle", "dominant-baseline": "central", text: "教" }]);
    }
    return out;
  }
  /** Which way the lap is heading at lap time t (radians, east 0, counter-clockwise), from where it is around t. */
  const heading = (ch, t) => {
    const a = at(ch, t - 0.25), b = at(ch, t + 0.25);
    return Math.atan2(b.y - a.y, b.x - a.x);
  };

  // ---------------------------------------------------------------- drawing over a page's SVG
  const el = (name, attrs) => {
    const e = document.createElementNS(NS, name);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    return e;
  };

  /** Lay a cursor layer over one page's SVG (a no-op for a page with no marked graph). */
  function attachPage(svg, pageIndex) {
    if (!S.data || !svg) return;
    const boxes = S.data.pages[pageIndex] || [];
    if (!boxes.length) return;
    NS = svg.namespaceURI;
    const g = el("g", { class: "scrub-layer", "pointer-events": "none" });
    const corner = pageIndex >= 5;   // pages 0-4: summary, map, speed, throttle, G-G; then one page per corner
    const items = boxes.map((b) => {
      if (corner && b.kind === "map") {
        // braking = a white dot with a coloured rim; speeding up = a filled dot (the riding line itself is drawn solid / dashed in the page).
        // The white ring around the dot keeps the line and the dot's rim from running together.
        const who2 = S.data.cmp ? ["ref", "cmp"] : ["ref"];
        const o = { ref: null, cmp: null, halo: {}, style: "corner" };
        for (const w of who2) { o.halo[w] = el("circle", { r: (w === "cmp" && S.data.cmp.teacher) ? 10.5 : 8, fill: "#fff", visibility: "hidden" }); g.appendChild(o.halo[w]); }
        o.tag = {};
        for (const w of who2) {
          const teacher = w === "cmp" && S.data.cmp.teacher;   // the teacher's dot is bigger and carries 「教」
          o[w] = el("circle", { r: teacher ? 7 : 4.6, "stroke-width": 2.2, visibility: "hidden" });
          g.appendChild(o[w]);
          if (teacher) {
            o.tag[w] = el("text", { "font-size": 9, "font-weight": "bold", "text-anchor": "middle", "dominant-baseline": "central", visibility: "hidden" });
            o.tag[w].textContent = "教";
            g.appendChild(o.tag[w]);
          }
        }
        o.bikes = {};
        for (const w of who2) { o.bikes[w] = el("g", { class: "scrub-bike", visibility: "hidden" }); g.appendChild(o.bikes[w]); }
        return o;
      }
      const mk = (who) => {
        const color = S.data.colors[who];
        let e;
        if (b.kind === "dist") e = el("line", { y1: b.bbox[1], y2: b.bbox[3], stroke: color, "stroke-width": who === "ref" ? 1.6 : 1.3 });
        else e = el("circle", { r: who === "ref" ? 5 : 4.2, fill: color, stroke: "#fff", "stroke-width": 1.6 });
        e.setAttribute("visibility", "hidden");
        g.appendChild(e);
        return e;
      };
      return { ref: mk("ref"), cmp: S.data.cmp ? mk("cmp") : null };
    });
    svg.appendChild(g);
    S.layers.push({ g, boxes, items });
    paint(S.layers[S.layers.length - 1], state(S.data, S.t));
  }

  /** The dot of one lap on a corner page's map. */
  function paintCorner(box, it, who, q, st, p) {
    const dot = it[who], halo = it.halo[who], v = st[who];
    const tag = it.tag[who];
    const show = (on) => { for (const e of [dot, halo, tag]) if (e) e.setAttribute("visibility", on ? "visible" : "hidden"); };
    const icon = it.bikes[who];
    icon.setAttribute("visibility", q && v && S.bike ? "visible" : "hidden");
    if (!q || !v || S.bike) {
      show(false);
      if (q && v) {   // the bike in place of the dot
        const ch = S.data[who], tt = who === "cmp" ? cmpTime(S.data, st.t) : st.t;
        const perMetre = (box.bbox[2] - box.bbox[0]) / (box.xlim[1] - box.xlim[0]);
        icon.replaceChildren(...bikeShapes(q.x, q.y, heading(ch, tt), v.ay, S.data.colors[who], v.acc, perMetre * BIKE_SCALE,
          who === "cmp" && S.data.cmp.teacher).map(([name, attrs]) => {
          const { text, ...rest } = attrs;
          const e = el(name, rest);
          if (text) e.textContent = text;
          return e;
        }));
        icon.setAttribute("opacity", who === "cmp" && p.cmpEnded ? 0.45 : 1);
      }
      return;
    }
    show(true);
    const color = S.data.colors[who], acc = v.acc;
    for (const e of [dot, halo]) { e.setAttribute("cx", q.x); e.setAttribute("cy", q.y); }
    dot.setAttribute("stroke", color);
    dot.setAttribute("fill", acc ? color : "#fff");
    if (tag) {
      tag.setAttribute("x", q.x); tag.setAttribute("y", q.y);
      tag.setAttribute("fill", acc ? "#fff" : color);   // same rule as the dot: filled dot = white letter, white dot = coloured letter
    }
    const op = who === "cmp" && p.cmpEnded ? 0.45 : 1;
    for (const e of [dot, halo, tag]) if (e) e.setAttribute("opacity", op);
  }

  function paint(layer, st) {
    const pos = positions(layer.boxes, st);
    pos.forEach((p, i) => {
      const it = layer.items[i], dist = p.kind === "dist";
      for (const who of ["ref", "cmp"]) {
        const e = it[who], q = p[who];
        if (!e) continue;
        if (it.style === "corner") { paintCorner(layer.boxes[i], it, who, q, st, p); continue; }
        if (!q) { e.setAttribute("visibility", "hidden"); continue; }
        e.setAttribute("visibility", "visible");
        if (dist) { e.setAttribute("x1", q.x); e.setAttribute("x2", q.x); } else { e.setAttribute("cx", q.x); e.setAttribute("cy", q.y); }
        e.setAttribute("opacity", who === "cmp" && p.cmpEnded ? 0.45 : 1);
      }
    });
  }

  // ---------------------------------------------------------------- the bar
  const maxCs = () => Math.round(S.data.ref.t[S.data.ref.t.length - 1] * 100);

  function setT(t) {
    if (!S.data) return;
    const T = S.data.ref.t[S.data.ref.t.length - 1];
    S.t = Math.min(Math.max(t, 0), T);
    // forget what was shown once and has since been removed (the big view's copy); keep what is not in the page yet
    const alive = (o, node) => { if (node.isConnected) o.seen = true; return node.isConnected || !o.seen; };
    S.layers = S.layers.filter((l) => alive(l, l.g));
    S.bars = S.bars.filter((b) => alive(b, b.box));
    const st = state(S.data, S.t);
    for (const l of S.layers) paint(l, st);
    for (const b of S.bars) {
      b.range.value = Math.round(S.t * 100);
      const sn = sectorNo(S.data, S.t);
      b.time.textContent = `${fmtT(S.t)}秒${sn ? ` S${sn}` : ""}`;
      const vals = gaugeValues(S.data, S.t, b.spec);
      vals.forEach((pair, i) => pair.forEach((f, j) => {
        const fill = b.fills[i][j];
        if (fill) fill.style.width = f == null ? "0%" : `${(f * 100).toFixed(1)}%`;
      }));
    }
    for (const f of listeners) f(S.t);
  }

  const playLabel = (b, playing) => {
    b.play.textContent = playing ? "❚❚" : "▶";
    b.play.setAttribute("aria-label", playing ? "一時停止" : "再生");
  };
  function stop() {
    cancelAnimationFrame(S.raf);
    S.raf = 0;
    for (const b of S.bars) playLabel(b, false);
  }
  function play() {
    if (S.raf) return stop();
    // the whole lap, or the stretch the corner screen shows
    const [from, to] = S.win || [0, S.data.ref.t[S.data.ref.t.length - 1]];
    if (S.t >= to - 0.02 || S.t < from) S.t = from;
    let last = null;
    const step = (now) => {
      if (last != null) setT(Math.min(S.t + (now - last) / 1000, to));
      last = now;
      if (S.t >= to) return stop();
      S.raf = requestAnimationFrame(step);
    };
    for (const b of S.bars) playLabel(b, true);
    S.raf = requestAnimationFrame(step);
  }

  /** A small step from the keyboard, inside the stretch the corner screen shows (whole = the bar on screen covers the whole lap). */
  function nudge(d, whole) {
    if (!S.data) return;
    stop();
    setT(S.win && !whole ? Math.min(Math.max(S.t + d, S.win[0]), S.win[1]) : S.t + d);
  }

  /** A seek bar element. Every bar made is kept in step with the others (the one above the pages, the one in the big
   *  view and the corner screen's). range: [from, to] seconds when the bar covers only a stretch of the lap. */
  function makeBar({ range: win } = {}) {
    const box = document.createElement("div");
    box.className = "scrubbar";
    const mk = (tag, className, text) => {
      const e = document.createElement(tag);
      if (className) e.className = className;
      if (text) e.textContent = text;
      if (tag === "button") e.type = "button";
      return e;
    };
    const play_ = mk("button", "sbplay");
    const range = mk("input");
    range.type = "range"; range.step = 1;
    range.min = win ? Math.floor(win[0] * 100) : 0; range.max = win ? Math.ceil(win[1] * 100) : maxCs();
    range.value = Math.round(S.t * 100);
    range.setAttribute("aria-label", win ? "このコーナーの時間" : "周内の時間");
    const time = mk("span", "sbtime");
    const show = mk("button", "sbshow", "表示");
    show.setAttribute("aria-expanded", "false");
    const top = mk("div", "sbrow");
    top.append(play_, range, time, show);

    const read = mk("div", "sbgauges");
    const spec = gaugeSpec(S.data), fills = [];
    const lapNames = [[S.data.ref.label, S.data.colors.ref]].concat(S.data.cmp ? [[S.data.cmp.label, S.data.colors.cmp]] : []);
    for (const g of spec) {
      const blk = mk("div", "gauge");
      blk.title = g.key === "rpm" ? `${g.label}（〜${g.max}）` : `${g.label}（〜100%）`;
      blk.append(mk("span", "gaugecap", g.key === "rpm" ? "回転数" : "アクセル"));
      const tracks = mk("span", "gaugetracks");
      const mine = [];
      for (const [, color] of lapNames) {
        const track = mk("i", "gaugetrack"), fill = mk("i", "gaugefill");
        fill.style.background = color;
        track.append(fill); tracks.append(track); mine.push(fill);
      }
      blk.append(tracks); read.append(blk); fills.push(mine);
    }

    const more = mk("div", "sbmore");
    more.hidden = true;
    const steps = mk("div", "sbsteps");
    const back = mk("button", "", "−0.1秒"), fwd = mk("button", "", "+0.1秒");
    steps.append(back, fwd);
    more.append(steps);
    const check = (text, on, set) => {
      const lab = mk("label", "alignchk"), c = mk("input");
      c.type = "checkbox"; c.checked = on;
      c.onchange = () => set(c.checked);
      lab.append(c, text);
      more.append(lab);
      return c;
    };
    let alignBox = null, bikeBox = null;
    if (S.data.marks && S.data.cmp) {   // the course has sector gates and both laps cross them
      alignBox = check("揃える（セクターの開始を合わせる）", S.align, (v) => {
        S.align = v;
        for (const b of S.bars) if (b.alignBox) b.alignBox.checked = v;
        setT(S.t);
      });
    }
    if (S.data.corners || S.data.pages.slice(5).some((boxes) => (boxes || []).some((b) => b.kind === "map"))) {   // there are corner pages
      bikeBox = check("バイクアイコン", S.bike, (v) => {
        S.bike = v;
        for (const b of S.bars) if (b.bikeBox) b.bikeBox.checked = v;
        setT(S.t);
      });
    }
    const legend = mk("div", "gaugelegend");
    for (const [label, color] of lapNames) {
      const item = mk("span"), sw = mk("span", "sw");
      sw.style.background = color;
      item.append(sw, shortLabel(label));
      legend.append(item);
    }
    more.append(legend);

    box.append(top, read, more);
    range.oninput = () => { stop(); setT(Number(range.value) / 100); };
    const nudge = (d) => { stop(); setT(win ? Math.min(Math.max(S.t + d, win[0]), win[1]) : S.t + d); };
    back.onclick = () => nudge(-0.1);
    fwd.onclick = () => nudge(0.1);
    play_.onclick = play;
    show.onclick = () => {
      more.hidden = !more.hidden;
      show.textContent = more.hidden ? "表示" : "閉じる";
      show.setAttribute("aria-expanded", String(!more.hidden));
      if (alignBox) alignBox.checked = S.align;
      if (bikeBox) bikeBox.checked = S.bike;
      box.dispatchEvent(new Event("scrubsize", { bubbles: true }));   // the page measures the bar again
    };
    const bar = { box, range, time, read, spec, fills, alignBox, bikeBox, play: play_ };
    playLabel(bar, !!S.raf);
    S.bars.push(bar);
    setT(S.t);
    return box;
  }

  /** A new analysis: forget the old layers and bars. data = the "scrub" of the analysis result, or null (no bar). */
  function reset(data) {
    stop();
    S.data = data && data.ref && data.ref.t && data.ref.t.length > 1 ? data : null;
    S.t = 0;
    S.layers = [];
    S.bars = [];
    S.win = null;
  }

  const api = { reset, attachPage, makeBar, setT, stop, nudge, toggle: () => { if (S.data) play(); }, active: () => !!S.data, time: () => S.t, onTime: (f) => listeners.push(f),
    setWindow: (w) => { S.win = w; }, at, timeAt, state, positions, readout, gaugeSpec, gaugeValues, cmpTime, sectorNo, accelerating, bikeShapes, heading, setAlign: (v) => { S.align = !!v; } };
  if (typeof window !== "undefined") window.RideScrub = api;
})();
