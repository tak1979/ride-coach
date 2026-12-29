// The meters over the chase view, drawn on a 2D canvas: the course map (heading up), the tachometer with gear and
// speed, lateral G beside it, ACCEL / DECEL G bars, the lap time and the gap to a teacher lap. The layout is that of the PC picture, given in
// the pixels of a 1280 x 720 picture; on a wider or taller canvas the parts keep to the edges.
(() => {
  "use strict";
  const W = 1280, H = 720;
  const PANEL = "rgba(10,14,22,0.8)", TAB = "rgba(28,34,46,0.92)", EDGE = "rgba(130,138,150,0.86)", DARK = "rgba(58,62,70,0.9)";
  const YELLOW = "#ffd22a", GHOST = "#b9bec6";
  const WAIT_MIN_S = 0.8; // a short wait still shows its sign this long (stack.py)
  const SILVER = "#bec6d0", WHITE = "#fff", GREY = "#a5acb6", RED = "#e81c28", CYAN = "#1ed6f5", GREEN = "#28eb3c", BLUE = "#2d7dff";
  const UNSURE = "#808690";
  const RPM_HOT = 9000;            // filled red above this (a look; the red zone is that of the bike)
  const G_LAT_MAX = 1.2, G_DEC_MAX = 1.0;
  const TACH = 0.55, TACH_R = Math.floor(147 * TACH), TACH_X = 640, TACH_Y = 627;
  const MAP_R = 80, MAP_X = 92, MAP_Y = 90, MAP_PX_M = 2 * 160 / 104 * 0.5; // about 104 m across

  const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi);

  // where a world point sits on the map, relative to the rider (screen pixels, y down): the heading points up
  function mapPoint(x, y, me, heading) {
    const a = Math.PI / 2 - heading, c = Math.cos(a), s = Math.sin(a), dx = x - me[0], dy = y - me[1];
    return [(c * dx - s * dy) * MAP_PX_M, -(s * dx + c * dy) * MAP_PX_M];
  }

  // the parts of the throttle bar: [from, to, colour] in percent, the same steps as the colour of the line
  function throttleParts(thr, lo, hi) {
    const out = [];
    let from = 0;
    for (const [top, color] of [[lo, WHITE], [hi, GREEN], [Infinity, RED]]) {
      if (thr > from) out.push([from, Math.min(thr, top), color]);
      from = top;
    }
    return out;
  }

  // gear_state: 0 unknown, 1 certain, 2 the last certain one
  const gearText = (gear, state) => (state > 0 ? String(gear) : "－");

  const lapClock = (t) => `${Math.floor(t / 60)}:${(t % 60).toFixed(2).padStart(5, "0")}`;

  // the head and the value of the gap to the teacher (+ = the rider is slower); section -1: lined up at the start
  function gapText(sections, section, sec, finished) {
    const value = `${sec < -0.0049 ? "-" : "+"}${Math.abs(sec).toFixed(2)} 秒`;
    if (section < 0) return ["差", value];
    return [finished ? sections[section] : `区間 ${sections[section]}`, value];
  }

  // the frames that show WAIT: while the teacher waits, and at least `hold` frames from the start of each wait
  function waitSign(waiting, hold) {
    const out = Uint8Array.from(waiting);
    for (let i = 0; i < waiting.length; i++) {
      if (waiting[i] && !(i && waiting[i - 1])) out.fill(1, i, i + hold);
    }
    return out;
  }

  // ---------- drawing ----------
  function path(g, pts) {
    g.beginPath();
    pts.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
  }
  function poly(g, pts, fill, line, width = 1) {
    path(g, pts);
    g.closePath();
    if (fill) { g.fillStyle = fill; g.fill(); }
    if (line) { g.strokeStyle = line; g.lineWidth = width; g.stroke(); }
  }
  function seg(g, pts, color, width = 1) {
    path(g, pts);
    g.strokeStyle = color;
    g.lineWidth = width;
    g.stroke();
  }
  function box(g, x0, y0, x1, y1, fill, line) {
    g.fillStyle = fill;
    g.fillRect(x0, y0, x1 - x0, y1 - y0);
    if (line) { g.strokeStyle = line; g.lineWidth = 1; g.strokeRect(x0, y0, x1 - x0, y1 - y0); }
  }
  function circle(g, x, y, r, fill, line, width = 1) {
    g.beginPath();
    g.arc(x, y, r, 0, 2 * Math.PI);
    if (fill) { g.fillStyle = fill; g.fill(); }
    if (line) { g.strokeStyle = line; g.lineWidth = width; g.stroke(); }
  }
  // angles in degrees, clockwise from the right; the band lies inside the radius
  function arc(g, x, y, r, a0, a1, color, width) {
    if (a1 <= a0) return;
    g.beginPath();
    g.arc(x, y, r - width / 2, (a0 * Math.PI) / 180, (a1 * Math.PI) / 180);
    g.strokeStyle = color;
    g.lineWidth = width;
    g.stroke();
  }
  function text(g, x, y, s, size, color = WHITE, align = "center") {
    g.font = `italic 700 ${size}px "Avenir Next Condensed", "Roboto Condensed", "Arial Narrow", system-ui, sans-serif`;
    g.textAlign = align;
    g.textBaseline = "middle";
    g.lineJoin = "round";
    g.lineWidth = 2;
    g.strokeStyle = "rgba(0,0,0,0.86)";
    g.strokeText(s, x, y);
    g.fillStyle = color;
    g.fillText(s, x, y);
  }

  const rpmAngle = (v, max) => 135 + (270 * clamp(v, 0, max)) / max;

  // draws in the 320 x 320 coordinates of the full-size tachometer
  function inTach(g, fn) {
    g.save();
    g.translate(TACH_X - 160 * TACH, TACH_Y - 160 * TACH);
    g.scale(TACH, TACH);
    fn();
    g.restore();
  }

  function tachBack(g, max, red) {
    const c = 160, R = 138;
    circle(g, c, c, R + 9, "rgba(40,46,58,0.75)", SILVER, 3);
    circle(g, c, c, R, "rgba(8,10,15,0.92)", "#6e7682", 2);
    circle(g, c, c, 77, null, "#242832", 10);
    arc(g, c, c, R - 7, 135, 405, DARK, 11);
    arc(g, c, c, R - 7, rpmAngle(red, max), 405, "#96141c", 11);
    for (let v = 0; v <= max; v += 500) {
      const a = (rpmAngle(v, max) * Math.PI) / 180, big = v % 2000 === 0;
      const at = (r) => [c + r * Math.cos(a), c + r * Math.sin(a)];
      seg(g, [at(R - (big ? 32 : 25)), at(R - 19)], v >= red ? RED : SILVER, big ? 4 : 2);
      if (big) text(g, ...at(R - 50), String(v / 1000), 25);
    }
    text(g, c, c + 75, "km/h", 22);
    seg(g, [[c - 42, c + 126], [c + 42, c + 126]], RED, 4);
  }

  // the frames that do not move. dx: how far the right-hand parts move, dy: the bottom ones
  function drawBack(g, v, max, red) {
    const { dx, dy } = v;
    g.save(); // lateral G: two wings, their inner ends under the tachometer
    g.translate(dx / 2, dy);
    for (const m of [1, -1]) {
      const X = (x) => 640 + m * (x - 640);
      poly(g, [[X(198), 589], [X(590), 586], [X(590), 660], [X(156), 661], [X(172), 650]], PANEL, EDGE);
      seg(g, [[X(192), 592], [X(160), 655]], SILVER, 3);
      poly(g, [[X(216), 596], [X(326), 596], [X(314), 621], [X(204), 621]], TAB);
      box(g, Math.min(X(208), X(572)), 627, Math.max(X(208), X(572)), 643, DARK, "#969ca6");
    }
    text(g, 228, 609, "L", 19);
    text(g, 1052, 609, "R", 19);
    g.restore();

    g.save(); // ACCEL / DECEL G
    g.translate(dx, dy);
    poly(g, [[1127, 395], [1253, 395], [1263, 406], [1263, 660], [1252, 670], [1078, 670], [1096, 645], [1096, 424]], PANEL, EDGE);
    seg(g, [[1124, 397], [1103, 426]], RED, 4);
    seg(g, [[1100, 644], [1082, 668]], RED, 4);
    seg(g, [[1181, 410], [1181, 660]], "#464e5a");
    text(g, 1142, 415, "ACCEL", 18);
    text(g, 1222, 415, "DECEL G", 18);
    for (const x of [1125, 1205]) box(g, x, 436, x + 35, 624, DARK, "#969ca6");
    g.restore();

    g.save(); // lap time
    g.translate(dx, 0);
    poly(g, [[986, 17], [1250, 17], [1258, 25], [1258, 68], [1250, 76], [928, 76]], PANEL, EDGE);
    poly(g, [[990, 26], [1072, 26], [1054, 54], [972, 54]], TAB);
    seg(g, [[988, 25], [968, 55]], RED, 4);
    g.restore();

    g.save(); // the frame of the map
    circle(g, MAP_X, MAP_Y, MAP_R, PANEL, SILVER, 1.5);
    g.restore();

    g.save();
    g.translate(dx / 2, dy);
    inTach(g, () => tachBack(g, max, red));
    g.restore();
  }

  function drawMap(g, scene, pos, me, heading, ghost) {
    const at = [MAP_X, MAP_Y + 0.24 * MAP_R];
    const P = (p, n) => {
      const [u, v] = mapPoint(p[n * 2], p[n * 2 + 1], me, heading);
      return [at[0] + u, at[1] + v];
    };
    const all = (p) => Array.from({ length: p.length / 2 }, (_, n) => P(p, n));
    g.save();
    g.beginPath();
    g.arc(MAP_X, MAP_Y, MAP_R - 3.5, 0, 2 * Math.PI);
    g.clip();
    if (scene) {
      const L = all(scene.left.data), R = all(scene.right.data);
      g.beginPath(); // the road in pieces: one polygon leaves holes when enlarged
      for (let i = 0; i + 1 < L.length; i++) {
        g.moveTo(...L[i]); g.lineTo(...L[i + 1]); g.lineTo(...R[i + 1]); g.lineTo(...R[i]); g.closePath();
      }
      g.fillStyle = "#3e4656";
      g.fill();
      for (const side of [L, R]) poly(g, side, null, "#ebf0f6", 2);
    }
    path(g, all(pos));
    g.strokeStyle = "rgba(255,255,255,0.9)";
    g.lineWidth = 1.5;
    g.stroke();
    if (ghost) {
      const [u, v] = mapPoint(ghost[0], ghost[1], me, heading);
      circle(g, at[0] + u, at[1] + v, 4.5, GHOST, "#000", 1.5);
    }
    circle(g, at[0], at[1], 6, CYAN, "#000", 1.5);
    g.restore();
    // ticks and the red mark stay above the road
    for (let d = 0; d < 360; d += 6) {
      const a = (d * Math.PI) / 180, r1 = MAP_R - (d % 90 ? 5.5 : 7.5);
      seg(g, [[MAP_X + r1 * Math.cos(a), MAP_Y + r1 * Math.sin(a)], [MAP_X + (MAP_R - 4) * Math.cos(a), MAP_Y + (MAP_R - 4) * Math.sin(a)]], "rgba(120,128,140,0.86)", 0.5);
    }
    circle(g, MAP_X, MAP_Y, MAP_R - 3, null, "rgba(120,128,140,0.78)", 0.5);
    arc(g, MAP_X, MAP_Y, MAP_R + 0.5, 300, 340, RED, 2.5);
  }

  // st: rpm, spd, gear (text), sure, thr, thrLo, thrHi, ax, ay (+ left), lap, lt, max, red
  function drawFront(g, v, st) {
    const { dx, dy } = v;
    g.save(); // lateral G grows outwards from the tachometer
    g.translate(dx / 2, dy);
    for (const [m, x] of [[1, 292], [-1, 1004]]) {
      const lat = Math.max(m * st.ay, 0);
      if (lat > 0) {
        const inner = 640 - m * TACH_R, outer = 640 - m * (640 - 208);
        const end = inner + (outer - inner) * Math.min(lat / G_LAT_MAX, 1);
        box(g, Math.min(inner, end), 628, Math.max(inner, end), 642, CYAN);
      }
      text(g, x, 610, `G ${lat.toFixed(2)}`, 18, lat > 0.005 ? WHITE : GREY);
    }
    inTach(g, () => {
      const c = 160, R = 138;
      arc(g, c, c, R - 7, 135, rpmAngle(Math.min(st.rpm, RPM_HOT), st.max), WHITE, 11);
      arc(g, c, c, R - 7, rpmAngle(RPM_HOT, st.max), rpmAngle(st.rpm, st.max), RED, 11);
      text(g, c, c - 28, st.gear, 86, st.sure ? WHITE : UNSURE);
      text(g, c, c + 38, st.spd.toFixed(0), 62);
      text(g, c, c + 106, `${st.rpm.toFixed(0)} rpm`, 25);
    });
    g.restore();

    g.save();
    g.translate(dx, dy);
    const level = (p) => 624 - 187 * clamp(p / 100, 0, 1);
    for (const [from, to, color] of throttleParts(st.thr, st.thrLo, st.thrHi)) box(g, 1126, level(to), 1159, level(from), color);
    for (const [p, color] of [[st.thrLo, GREEN], [st.thrHi, RED]]) seg(g, [[1119, level(p)], [1125, level(p)]], color, 2);
    box(g, 1206, 437, 1239, Math.max(437 + 187 * clamp(-st.ax / G_DEC_MAX, 0, 1), 440), BLUE);
    text(g, 1142, 647, `${st.thr.toFixed(0)}%`, 24);
    text(g, 1222, 647, Math.max(-st.ax, 0).toFixed(2), 24);
    g.restore();

    g.save();
    g.translate(dx, 0);
    text(g, 1020, 40, `LAP ${st.lap}`, 21);
    text(g, 1244, 46, lapClock(st.lt), 46, WHITE, "right");
    if (st.gap) {
      const [head, value] = st.gap;
      text(g, 1244, 85, value, 23, YELLOW, "right");
      text(g, 1244 - g.measureText(value).width - 6, 85, head, 22, WHITE, "right");
      text(g, 1244, 109, st.versus, 13, WHITE, "right");
    }
    g.restore();

    if (st.wait) {
      g.save();
      g.translate(dx / 2, 0);
      box(g, 558, 108, 722, 162, PANEL, YELLOW);
      text(g, 640, 136, "WAIT", 40, YELLOW);
      g.restore();
    }
  }

  // scale of the picture on a width x height canvas, and how much wider / taller than 1280 x 720 it is
  function layout(width, height) {
    const s = Math.min(width / W, height / H);
    return { s, dx: width / s - W, dy: height / s - H };
  }

  class Hud {
    constructor(canvas) {
      this.canvas = canvas;
      this.back = canvas.ownerDocument.createElement("canvas");
      this.key = "";
      this.scene = this.ride = this.meta = this.ghost = null;
    }
    setScene(scene) { this.scene = scene; }
    setRide(ride, meta) {
      this.ride = ride;
      this.meta = meta;
      // the path of this lap, for the map
      const p = ride["bikes.0.pos"].data, at = (t) => clamp(Math.round((t - meta.start) / meta.dt), 0, meta.n - 1);
      this.path = p.subarray(2 * at(0), 2 * at(meta.laptime) + 2);
      this.ghost = null; // a teacher belongs to the lap it was matched to
      this.key = "";
    }
    // arrays and meta of replay_core.to_browser_ghost and the name of the teacher's ride, or null
    setGhost(arrays, meta, name) {
      if (!arrays) { this.ghost = null; return; }
      const short = name.length > 24 ? name.slice(0, 23) + "…" : name;
      const diff = `${meta.lap_diff < 0 ? "-" : "+"}${Math.abs(meta.lap_diff).toFixed(2)}`;
      this.ghost = {
        arrays, meta, versus: `対 ${short} ${meta.lap} 周目（1周 ${diff}秒）`,
        sign: waitSign(arrays["hud.waiting"].data, Math.round(WAIT_MIN_S / this.meta.dt)),
      };
    }
    clear() { this.canvas.getContext("2d").clearRect(0, 0, this.canvas.width, this.canvas.height); }

    draw(i) {
      const cv = this.canvas, m = this.meta;
      if (!this.ride || !cv.width || !cv.height) return;
      const v = layout(cv.width, cv.height), key = `${cv.width}x${cv.height}`;
      if (key !== this.key) {
        this.back.width = cv.width;
        this.back.height = cv.height;
        const b = this.back.getContext("2d");
        b.setTransform(v.s, 0, 0, v.s, 0, 0);
        drawBack(b, v, m.rpm_max, m.rpm_red);
        this.key = key;
      }
      const g = cv.getContext("2d");
      g.setTransform(1, 0, 0, 1, 0, 0);
      g.clearRect(0, 0, cv.width, cv.height);
      g.drawImage(this.back, 0, 0);
      g.setTransform(v.s, 0, 0, v.s, 0, 0);
      const a = (name) => this.ride[name].data[i];
      const p = this.ride["bikes.0.pos"].data, state = a("hud.gear_state");
      const t = this.ghost, b = (name) => t.arrays[name].data;
      const lt = m.start + i * m.dt;
      drawMap(g, this.scene, this.path, [p[2 * i], p[2 * i + 1]], a("hud.heading"), t && [b("ghost.pos")[2 * i], b("ghost.pos")[2 * i + 1]]);
      drawFront(g, v, {
        rpm: a("hud.rpm"), spd: a("hud.spd"), thr: a("hud.thr"), ax: a("hud.ax"), ay: a("hud.ay"),
        gear: gearText(a("hud.gear"), state), sure: state === 1, thrLo: m.thr_lo, thrHi: m.thr_hi,
        lap: m.lap, lt: clamp(lt, 0, m.laptime), max: m.rpm_max, red: m.rpm_red,
        gap: t && gapText(t.meta.sections, b("hud.gap_section")[i], b("hud.gap")[i], lt >= m.laptime),
        versus: t && t.versus, wait: t && t.sign[i],
      });
    }
  }

  window.RideHud = { Hud, mapPoint, throttleParts, gearText, lapClock, layout, gapText, waitSign, MAP_PX_M };
})();
