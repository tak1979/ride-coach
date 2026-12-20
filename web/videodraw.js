// ride-coach video page: draws the meters over a video frame (Canvas 2D). The same code draws the live
// preview and every frame of the exported video, so what is checked on screen is what is written.
//
// The layout follows the overlay videos the author makes with matplotlib:
// a 2082 x 1180 design, panels in translucent black, the middle left free for the rider.
//   top left     map around the bike (about 100 m wide, heading up) with the line ahead and behind
//   bottom left  G circle (friction circle) with a 1 s trail, longitudinal and lateral G
//   top right    date, rider, lap time panel
//   bottom right throttle bar, rev meter with estimated gear and speed
// An upright video fills the frame; a portrait video (phone held upright) sits in the middle with the panels
// on both sides, so nothing covers it.
import { fmtLap } from "./videolib.js?v=__BUILD__";

export const W = 2082, H = 1180;
const GREEN = "#3CDC6E", BLUE = "#3AB4E6", ORANGE = "#FF8A1F", RED = "#E5322D", DIM = "#9a9a9a";
const FONT = '"M PLUS 1p","Noto Sans JP","Yu Gothic UI","Meiryo",sans-serif';
const G_SCALE = 140;                // px of the G circle for 1.0 G
const MAP = { x: 12, y: 12, w: 500, h: 560 };
const MAP_C = [MAP.x + MAP.w / 2, MAP.y + MAP.h * 0.62];
const MAP_PX_PER_M = MAP.w / 100;
export const TITLE_SECONDS = 3.2;
// rev meter: the outer ring (R + 4) must stay clear of the throttle panel, which ends at x = 1700
const REV_R = 172;
const REV = { R: REV_R, gx: W - 12 - REV_R - 8, gy: H - 12 - REV_R - 8 };

const mk = (w, h) => (typeof OffscreenCanvas !== "undefined" ? new OffscreenCanvas(w, h) : Object.assign(document.createElement("canvas"), { width: w, height: h }));

function txt(ctx, s, x, y, size, color = "#fff", align = "center", bold = false) {
  ctx.font = `${bold ? 700 : 400} ${size}px ${FONT}`;
  ctx.textAlign = align;
  ctx.textBaseline = "middle";
  ctx.lineJoin = "round";
  ctx.lineWidth = Math.max(3, size / 9);
  ctx.strokeStyle = "#000";
  ctx.strokeText(s, x, y);
  ctx.fillStyle = color;
  ctx.fillText(s, x, y);
}
function panel(ctx, x0, y0, x1, y1) {
  ctx.save();
  ctx.globalAlpha = 0.5; ctx.fillStyle = "#000"; ctx.fillRect(x0, y0, x1 - x0, y1 - y0);
  ctx.globalAlpha = 1; ctx.strokeStyle = "#888"; ctx.lineWidth = 1.5; ctx.strokeRect(x0, y0, x1 - x0, y1 - y0);
  ctx.restore();
}
function line(ctx, pts, color, width, { dash = null, cap = "butt" } = {}) {
  ctx.beginPath();
  pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
  ctx.strokeStyle = color; ctx.lineWidth = width; ctx.lineCap = cap; ctx.lineJoin = "round";
  ctx.setLineDash(dash || []);
  ctx.stroke();
  ctx.setLineDash([]);
}
function arrow(ctx, x0, y0, x1, y1, color, width, head) {
  const a = Math.atan2(y1 - y0, x1 - x0), L = Math.hypot(x1 - x0, y1 - y0);
  if (L < 1) return;
  const hl = Math.min(head, L);
  ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1 - Math.cos(a) * hl * 0.6, y1 - Math.sin(a) * hl * 0.6);
  ctx.strokeStyle = color; ctx.lineWidth = width; ctx.lineCap = "round"; ctx.stroke();
  ctx.beginPath();
  ctx.moveTo(x1, y1);
  ctx.lineTo(x1 - Math.cos(a - 0.45) * hl, y1 - Math.sin(a - 0.45) * hl);
  ctx.lineTo(x1 - Math.cos(a + 0.45) * hl, y1 - Math.sin(a + 0.45) * hl);
  ctx.closePath(); ctx.fillStyle = color; ctx.fill();
}

export function gaugeFor(vehicle) {
  const lim = vehicle.rev_limit || 13000;
  return { max: vehicle.gauge?.rpm_max ?? Math.ceil((lim + 300) / 1000) * 1000, red: vehicle.gauge?.rpm_red ?? lim };
}

export class Overlay {
  /**
   * tel: Telemetry; vehicle: vehicle json; labels: {date, rider, note, title}
   */
  constructor(tel, vehicle, labels = {}) {
    this.tel = tel;
    this.gauge = gaugeFor(vehicle);
    this.vehicleName = vehicle.short || (vehicle.name || "").replace(/\s*\d{4}$/, "");
    this.labels = labels;
    this.statics = new Map();   // the parts that never change, drawn once per output size
    this.roadLap = new Map(tel.road.map((r) => [r.no, r.p]));
  }

  // ---------------------------------------------------------------- parts that never change
  _staticLayer() {
    const c = mk(W, H), ctx = c.getContext("2d");
    const { max, red } = this.gauge;
    const L = this.labels;

    // map frame
    panel(ctx, MAP.x, MAP.y, MAP.x + MAP.w, MAP.y + MAP.h);
    line(ctx, [[MAP.x + 14, MAP.y + MAP.h - 40], [MAP.x + 14 + 20 * MAP_PX_PER_M, MAP.y + MAP.h - 40]], "#fff", 4);
    txt(ctx, "20m", MAP.x + 14, MAP.y + MAP.h - 20, 24, "#fff", "left");

    // G circle
    panel(ctx, 12, 584, 452, 1168);
    txt(ctx, "G（推定値・GPSから計算）", 232, 606, 24, "#ddd");
    const fx = 232, fy = 805;
    for (const [r, lab] of [[0.5, "0.5G"], [1.0, "1.0G"]]) {
      ctx.beginPath(); ctx.arc(fx, fy, r * G_SCALE, 0, 2 * Math.PI); ctx.strokeStyle = "#ccc"; ctx.lineWidth = 2; ctx.stroke();
      txt(ctx, lab, fx + 6, fy - r * G_SCALE + 14, 20, "#ccc", "left");
    }
    line(ctx, [[fx - 160, fy], [fx + 160, fy]], "#aaa", 1.5);
    line(ctx, [[fx, fy - 160], [fx, fy + 160]], "#aaa", 1.5);
    txt(ctx, "加速", fx, 640, 26);
    txt(ctx, "減速（エンブレ＋ブレーキ）", fx, 978, 24);
    txt(ctx, "左", fx - 192, fy, 30);
    txt(ctx, "右", fx + 192, fy, 30);
    txt(ctx, "前後G", 28, 1034, 28, DIM, "left");
    txt(ctx, "横G", 28, 1110, 28, DIM, "left");

    // top right: date, rider, note; lap panel
    panel(ctx, 1730, 12, W - 12, 134);
    if (L.date) txt(ctx, L.date, W - 28, 44, 38, "#fff", "right", true);
    txt(ctx, [L.rider, this.vehicleName].filter(Boolean).join(" / "), W - 28, 88, 28, "#fff", "right");
    if (L.note) txt(ctx, L.note, W - 28, 118, 22, DIM, "right");
    panel(ctx, 1730, 150, W - 12, 560);
    txt(ctx, "LAP", 1900, 186, 26, DIM);
    txt(ctx, "周タイム", 1900, 310, 24, DIM);
    txt(ctx, "前の周", 1752, 440, 26, DIM, "left");
    txt(ctx, "ベスト", 1752, 508, 26, DIM, "left");
    txt(ctx, fmtLap(this.tel.best), W - 32, 508, 36, GREEN, "right", true);

    // throttle
    panel(ctx, 1478, 600, 1700, 1168);
    txt(ctx, "THROTTLE", 1589, 628, 32, "#fff", "center", true);
    txt(ctx, "アクセル開度 [%]", 1589, 662, 24, DIM);
    const bx = 1506, bw = 64, by = 772, bh = 320;
    ctx.save(); ctx.globalAlpha = 0.8; ctx.fillStyle = "#111"; ctx.fillRect(bx, by, bw, bh); ctx.restore();
    ctx.strokeStyle = "#e0e0e0"; ctx.lineWidth = 2.5; ctx.strokeRect(bx, by, bw, bh);
    for (const v of [0, 50, 100]) {
      const y = by + bh * (1 - v / 100);
      line(ctx, [[bx + bw, y], [bx + bw + 10, y]], "#fff", 2.5);
      txt(ctx, String(v), bx + bw + 14, y, 24, "#fff", "left");
    }
    const y10 = by + bh * 0.9;
    line(ctx, [[bx - 8, y10], [bx + bw + 10, y10]], ORANGE, 2.5, { dash: [8, 6] });
    txt(ctx, "10%", bx + bw + 14, y10 - 4, 22, ORANGE, "left");

    // rev meter
    const { R, gx, gy } = REV;
    ctx.save(); ctx.globalAlpha = 0.6; ctx.fillStyle = "#000"; ctx.beginPath(); ctx.arc(gx, gy, R + 4, 0, 2 * Math.PI); ctx.fill(); ctx.restore();
    ctx.beginPath(); ctx.arc(gx, gy, R + 4, 0, 2 * Math.PI); ctx.strokeStyle = "#e0e0e0"; ctx.lineWidth = 4; ctx.stroke();
    const pt = this._pt(max);
    for (let r = 0; r <= max; r += 500) {
      const major = r % 1000 === 0;
      line(ctx, [pt(r, major ? 0.87 : 0.93), pt(r, 0.99)], "#fff", major ? 3.5 : 1.8);
      if (major) { const p = pt(r, 0.75); txt(ctx, String(r / 1000), p[0], p[1], 26); }
    }
    const redPts = [];
    for (let i = 0; i < 8; i++) redPts.push(pt(red + (max - red) * i / 7, 0.95));
    line(ctx, redPts, RED, 9);
    txt(ctx, "rpm", gx, gy - 42, 24, DIM);
    txt(ctx, "推定", gx - 76, gy + 50, 22, DIM);
    txt(ctx, "km/h", gx, gy + 136, 24, DIM);
    return c;
  }
  _pt(max) {
    const { R, gx, gy } = REV;
    return (rpm, k) => {
      const a = ((225 - 270 * rpm / max) * Math.PI) / 180;
      return [gx + R * k * Math.cos(a), gy - R * k * Math.sin(a)];
    };
  }

  // ---------------------------------------------------------------- one frame
  /**
   * Draws the meters for video time tv onto ctx, with the 2082 x 1180 design mapped into (0,0,outW,outH).
   * `offset`: log time = video time + offset. `elapsed`: seconds since the start of the clip (for the title).
   */
  draw(ctx, outW, outH, tv, offset, elapsed = tv) {
    const s = Math.min(outW / W, outH / H);
    const key = `${outW}x${outH}`;
    let layer = this.statics.get(key);
    if (!layer) {   // rendered at output size so lines stay sharp
      layer = mk(Math.round(W * s), Math.round(H * s));
      const lc = layer.getContext("2d");
      lc.scale(s, s);
      lc.drawImage(this._staticLayer(), 0, 0);
      this.statics.set(key, layer);
    }
    const ox = (outW - W * s) / 2, oy = (outH - H * s) / 2;
    ctx.save();
    ctx.drawImage(layer, ox, oy, Math.round(W * s), Math.round(H * s));
    ctx.translate(ox, oy);
    ctx.scale(s, s);
    const d = this.tel.at(tv, offset);
    this._map(ctx, d);
    this._gcircle(ctx, d);
    this._rev(ctx, d);
    this._throttle(ctx, d);
    this._lap(ctx, d);
    const al = Math.max(0, Math.min(1, (TITLE_SECONDS - elapsed) / 0.4));
    if (al > 0 && this.labels.title) {
      ctx.globalAlpha = al;
      ctx.fillStyle = "rgba(0,0,0,0.65)"; ctx.fillRect(530, 16, 1150, 68);
      txt(ctx, this.labels.title, 1105, 52, 34);
    }
    ctx.restore();
  }

  _map(ctx, d) {
    const [cx, cy] = MAP_C, S = MAP_PX_PER_M;
    const [px, py] = d.pos, h = d.h;
    const fx = Math.cos(h), fy = Math.sin(h), rx = Math.sin(h), ry = -Math.cos(h);
    const tf = (x, y) => [cx + ((x - px) * rx + (y - py) * ry) * S, cy - ((x - px) * fx + (y - py) * fy) * S];
    ctx.save();
    ctx.beginPath(); ctx.rect(MAP.x, MAP.y, MAP.w, MAP.h); ctx.clip();
    // the road: every lap's line, drawn wide and grey where it is within about 95 m
    ctx.beginPath();
    for (const r of this.tel.road) {
      const p = r.p;
      let pen = false;
      for (let i = 0; i < p.length; i += 2) {
        if (Math.abs(p[i] - px) > 95 || Math.abs(p[i + 1] - py) > 95) { pen = false; continue; }
        const [u, v] = tf(p[i], p[i + 1]);
        if (pen) ctx.lineTo(u, v); else { ctx.moveTo(u, v); pen = true; }
      }
    }
    ctx.strokeStyle = "#6e6e6e"; ctx.lineWidth = 7 * S; ctx.lineCap = "round"; ctx.lineJoin = "round"; ctx.stroke();
    // the lap being ridden, in white
    const cur = d.lapNo != null ? this.roadLap.get(d.lapNo) : null;
    if (cur) {
      ctx.beginPath();
      let pen = false;
      for (let i = 0; i < cur.length; i += 2) {
        if (Math.abs(cur[i] - px) > 95 || Math.abs(cur[i + 1] - py) > 95) { pen = false; continue; }
        const [u, v] = tf(cur[i], cur[i + 1]);
        if (pen) ctx.lineTo(u, v); else { ctx.moveTo(u, v); pen = true; }
      }
      ctx.strokeStyle = "#fff"; ctx.lineWidth = 4; ctx.stroke();
    }
    const path = d.path.map(([x, y]) => tf(x, y));
    line(ctx, path.slice(10), "#fff", 2.5, { dash: [8, 8] });
    line(ctx, path.slice(0, 11), BLUE, 9, { cap: "round" });
    ctx.beginPath(); ctx.arc(cx, cy, 13, 0, 2 * Math.PI); ctx.fillStyle = BLUE; ctx.fill();
    ctx.strokeStyle = "#fff"; ctx.lineWidth = 3.5; ctx.stroke();
    // registered corners of a known course: the corner number in a box (not in the clipped-out surroundings)
    if (this.tel.course) {
      for (const c of this.tel.course.corners) {
        if (Math.abs(c.x - px) > 110 || Math.abs(c.y - py) > 110) continue;
        const [u, v] = tf(c.x, c.y);
        const s = String(c.label), size = s.length > 3 ? 20 : 24;
        ctx.font = `700 ${size}px ${FONT}`;
        const w = Math.max(30, ctx.measureText(s).width + 14);
        ctx.fillStyle = "rgba(0,0,0,0.75)"; ctx.fillRect(u - w / 2, v - 15, w, 30);
        ctx.strokeStyle = "#ffd24a"; ctx.lineWidth = 2; ctx.strokeRect(u - w / 2, v - 15, w, 30);
        txt(ctx, s, u, v + 1, size, "#ffd24a", "center", true);
      }
    }
    ctx.restore();
    // north arrow: north is where "up" points when the bike heads along h
    const nu = -Math.cos(h), nv = Math.sin(h), ox = MAP.x + MAP.w - 50, oy = MAP.y + 90;
    arrow(ctx, ox - nu * 10, oy + nv * 10, ox + nu * 30, oy - nv * 30, "#ff6666", 3, 14);
    txt(ctx, "北", ox + nu * 52, oy - nv * 52, 24, "#ff8888");
    // captions go on top of the road
    txt(ctx, "進行方向が上", MAP.x + 130, MAP.y + 22, 22, "#ddd");
    txt(ctx, "灰色＝この走行で走った範囲", MAP.x + MAP.w - 12, MAP.y + MAP.h - 18, 22, "#ddd", "right");
  }

  _gcircle(ctx, d) {
    const fx = 232, fy = 805;
    d.trail.forEach(([ay, ax], i) => {
      const k = i / (d.trail.length - 1), a = 0.08 + 0.82 * k, r = (4.5 + 6.9 * k) / 2 * 1.4;
      const x = fx - Math.max(-1.15, Math.min(1.15, ay)) * G_SCALE, y = fy - Math.max(-1.15, Math.min(1.15, ax)) * G_SCALE;
      ctx.beginPath(); ctx.arc(x, y, r, 0, 2 * Math.PI); ctx.fillStyle = `rgba(58,180,230,${a})`; ctx.fill();
    });
    const gx = Math.max(-1.15, Math.min(1.15, d.ay)), gy = Math.max(-1.15, Math.min(1.15, d.ax));
    arrow(ctx, fx, fy, fx - gx * G_SCALE, fy - gy * G_SCALE, BLUE, 6, 28);
    txt(ctx, (d.ax >= 0 ? "+" : "−") + Math.abs(d.ax).toFixed(2), 436, 1034, 56, "#fff", "right", true);
    txt(ctx, `${d.ay >= 0 ? "左" : "右"} ${Math.abs(d.ay).toFixed(2)}`, 436, 1110, 56, "#fff", "right", true);
  }

  _rev(ctx, d) {
    const { R, gx, gy } = REV;
    const { max } = this.gauge, pt = this._pt(max), rpm = Math.min(d.rpm, max);
    line(ctx, [pt(rpm, 0.62), pt(rpm, 0.99)], GREEN, 8, { cap: "round" });
    txt(ctx, (Math.round(d.rpm / 10) * 10).toLocaleString("en-US"), gx, gy - 76, 46, "#fff", "center", true);
    txt(ctx, d.gear ? String(d.gear) : "N", gx, gy + 14, 104, GREEN, "center", true);
    if (d.up) { txt(ctx, "▲", gx + 76, gy + 6, 44, GREEN, "center", true); txt(ctx, "UP", gx + 76, gy + 44, 24, GREEN); }
    txt(ctx, d.speed.toFixed(0), gx, gy + 96, 56, "#fff", "center", true);
  }

  _throttle(ctx, d) {
    const bx = 1506, bw = 64, by = 772, bh = 320;
    if (d.thr == null) {
      txt(ctx, "—", 1589, 724, 70, DIM, "center", true);
      txt(ctx, "データなし", 1588, 1133, 32, "#777", "center", true);
      return;
    }
    const closed = d.thr < 10, col = closed ? ORANGE : GREEN, h = bh * Math.max(0, Math.min(100, d.thr)) / 100;
    ctx.fillStyle = col; ctx.fillRect(bx, by + bh - h, bw, h);
    txt(ctx, `${Math.min(d.thr, 100).toFixed(0)}%`, 1589, 724, 70, col, "center", true);
    ctx.fillStyle = closed ? ORANGE : "#222"; ctx.fillRect(1494, 1110, 188, 46);
    ctx.strokeStyle = "#888"; ctx.lineWidth = 1.5; ctx.strokeRect(1494, 1110, 188, 46);
    txt(ctx, "アクセル閉", 1588, 1133, 32, closed ? "#000" : "#777", "center", true);
    // the 10 % line is drawn in the static layer under the fill: redraw it on top so it stays visible
    const y10 = by + bh * 0.9;
    line(ctx, [[bx - 8, y10], [bx + bw + 10, y10]], ORANGE, 2.5, { dash: [8, 6] });
  }

  _lap(ctx, d) {
    txt(ctx, d.lapNo != null ? String(d.lapNo) : "-", 1900, 246, 64, "#fff", "center", true);
    txt(ctx, d.lapTime != null ? fmtLap(d.lapTime, 1) : "-", 1900, 364, 60, "#fff", "center", true);
    txt(ctx, fmtLap(d.prev), W - 32, 440, 36, "#fff", "right");
  }
}
