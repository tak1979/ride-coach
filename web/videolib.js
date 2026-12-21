// ride-coach video page: the parts that do not touch the page (so node can test them).
//   1. syncByEngineSound: find the offset between the log clock and the video clock from the engine sound
//   2. Telemetry: the log's values at a video time
// Log time T = video time + offset. GPS-derived values (speed, G, position) are read at T + gpsLead.
// Port of the method the author uses in Python: whiten the sound's
// spectrogram, then for every offset add up the strength at 1x..8x of (log rpm / 60) Hz and keep the best offset.

export const SYNC_RATE = 16000;   // Hz the sound is brought to
const NFFT = 2048;                // 0.128 s window, 7.8 Hz per bin
const HOP = 256;                  // 16 ms
const MAX_HZ = 3000;              // bins above this are not kept (8 x 233 Hz = 1.9 kHz is the highest we look at)
const WHITEN_BINS = 41;           // moving average along frequency that is subtracted
const HARMONICS = 8;

// ---------------------------------------------------------------- sound -> 16 kHz mono
/** Average the channels and bring the rate to SYNC_RATE (box filter, then linear interpolation). */
export function toMono16k(channels, rate) {
  const n = channels[0].length;
  const mono = new Float32Array(n);
  for (const c of channels) for (let i = 0; i < n; i++) mono[i] += c[i] / channels.length;
  if (rate === SYNC_RATE) return mono;
  const ratio = rate / SYNC_RATE;
  const w = Math.max(1, Math.round(ratio));
  // box filter (a moving average of about one output sample's width) before dropping samples
  const cs = new Float64Array(n + 1);
  for (let i = 0; i < n; i++) cs[i + 1] = cs[i] + mono[i];
  const m = Math.floor(n / ratio);
  const out = new Float32Array(m);
  for (let j = 0; j < m; j++) {
    const c = j * ratio;
    const a = Math.max(0, Math.round(c - w / 2)), b = Math.min(n, a + w);
    out[j] = (cs[b] - cs[a]) / Math.max(1, b - a);
  }
  return out;
}

// ---------------------------------------------------------------- spectrogram
const hann = (() => { const w = new Float64Array(NFFT); for (let i = 0; i < NFFT; i++) w[i] = 0.5 - 0.5 * Math.cos(2 * Math.PI * i / NFFT); return w; })();
const cosT = new Float64Array(NFFT / 2), sinT = new Float64Array(NFFT / 2);
for (let i = 0; i < NFFT / 2; i++) { cosT[i] = Math.cos(2 * Math.PI * i / NFFT); sinT[i] = -Math.sin(2 * Math.PI * i / NFFT); }

function fft(re, im) {
  const n = re.length;
  for (let i = 1, j = 0; i < n; i++) {   // bit reversal
    let bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) { let t = re[i]; re[i] = re[j]; re[j] = t; t = im[i]; im[i] = im[j]; im[j] = t; }
  }
  for (let len = 2; len <= n; len <<= 1) {
    const half = len >> 1, step = n / len;
    for (let i = 0; i < n; i += len) {
      for (let k = 0; k < half; k++) {
        const wr = cosT[k * step], wi = sinT[k * step];
        const a = i + k, b = a + half;
        const xr = re[b] * wr - im[b] * wi, xi = re[b] * wi + im[b] * wr;
        re[b] = re[a] - xr; im[b] = im[a] - xi; re[a] += xr; im[a] += xi;
      }
    }
  }
}

/** Spectrogram in dB, whitened along frequency. Returns {L (frames x bins, row-major), nb, df, times (s, frame centres)}. */
export function whitenedSpectrogram(x, rate = SYNC_RATE) {
  const df = rate / NFFT;
  const nb = Math.min(NFFT / 2 + 1, Math.floor(MAX_HZ / df) + 1);
  const frames = Math.max(0, Math.floor((x.length - NFFT) / HOP) + 1);
  const L = new Float32Array(frames * nb);
  const re = new Float64Array(NFFT), im = new Float64Array(NFFT);
  let sw2 = 0;
  for (let i = 0; i < NFFT; i++) sw2 += hann[i] * hann[i];
  const scale = 1 / (rate * sw2);
  const times = new Float64Array(frames);
  const row = new Float64Array(nb), cs = new Float64Array(nb + 1);
  const half = WHITEN_BINS >> 1;
  const refl = (i) => (i < 0 ? -i - 1 : i >= nb ? 2 * nb - i - 1 : i);   // scipy's 'reflect' edge mode
  for (let f = 0; f < frames; f++) {
    const o = f * HOP;
    for (let i = 0; i < NFFT; i++) { re[i] = x[o + i] * hann[i]; im[i] = 0; }
    fft(re, im);
    for (let b = 0; b < nb; b++) {
      const p = (re[b] * re[b] + im[b] * im[b]) * scale * (b === 0 || b === NFFT / 2 ? 1 : 2);
      row[b] = 10 * Math.log10(p + 1e-12);
    }
    // subtract the moving average along frequency (41 bins)
    let s = 0;
    for (let k = -half; k <= half; k++) s += row[refl(k)];
    for (let b = 0; b < nb; b++) {
      L[f * nb + b] = row[b] - s / WHITEN_BINS;
      s += row[refl(b + half + 1)] - row[refl(b - half)];
    }
    times[f] = (o + NFFT / 2) / rate;
  }
  return { L, nb, df, frames, times };
}

// ---------------------------------------------------------------- the search
function makeRpmLookup(rt, rpm, step = 0.01) {
  const g0 = rt[0], m = Math.floor((rt[rt.length - 1] - g0) / step) + 2;
  const g = new Float32Array(m);
  let k = 0;
  for (let j = 0; j < m; j++) {
    const t = g0 + j * step;
    while (k + 1 < rt.length - 1 && rt[k + 1] < t) k++;
    const t0 = rt[k], t1 = rt[Math.min(k + 1, rt.length - 1)];
    const a = t1 > t0 ? Math.min(1, Math.max(0, (t - t0) / (t1 - t0))) : 0;
    g[j] = rpm[k] * (1 - a) + rpm[Math.min(k + 1, rt.length - 1)] * a;
  }
  return (T) => {
    const u = (T - g0) / step;
    if (u <= 0) return g[0];
    if (u >= m - 1) return g[m - 1];
    const i = Math.floor(u), a = u - i;
    return g[i] * (1 - a) + g[i + 1] * a;
  };
}

const yieldUi = () => new Promise((r) => setTimeout(r, 0));

/**
 * Offset such that log time = video time + offset, from the engine sound.
 *   audio: Float32Array at SYNC_RATE (mono), taken from the video at audioStart seconds
 *   rt, rpm: the log's time (s) and engine speed, 50 Hz rows
 * Returns {offset, score, median, candidates: [{offset, score}], confidence: "high"|"medium"|"low", ratio}
 * The score is the comb strength in dB (the same number the Python tool prints).
 */
export async function syncByEngineSound(audio, rt, rpm, { audioStart = 0, onProgress = null, lo = null, hi = null } = {}) {
  const sp = whitenedSpectrogram(audio);
  const { L, nb, df, times } = sp;
  const audioEnd = audio.length / SYNC_RATE;
  // frames used: 1 s in from either end, every third one
  const use = [];
  for (let f = 0; f < sp.frames; f++) if (times[f] > 1 && times[f] < audioEnd - 1) use.push(f);
  const idx = use.filter((_, i) => i % 3 === 0);
  if (idx.length < 60) throw new Error("音声が短すぎて時刻を合わせられません（5秒以上の音が必要です）");
  const tFrame = Float64Array.from(idx, (f) => audioStart + times[f]);
  const rpmAt = makeRpmLookup(rt, rpm);
  const score = (off) => {
    let sum = 0;
    for (let n = 0; n < idx.length; n++) {
      const r = rpmAt(tFrame[n] + off) / 60, base = idx[n] * nb;
      for (let k = 1; k <= HARMONICS; k++) {
        let b = Math.round(r * k / df);
        if (b >= nb) b = nb - 1;
        sum += L[base + b];
      }
    }
    return sum / idx.length;
  };
  // the video starts at video time 0; the audio window starts at audioStart
  const lo0 = lo ?? rt[0] - audioStart, hi0 = hi ?? rt[rt.length - 1] - audioStart - audioEnd;
  if (!(hi0 > lo0)) throw new Error("走行ログが動画の音声より短いため、時刻を合わせられません");
  const offs = [], sc = [];
  let done = 0;
  const total = Math.ceil((hi0 - lo0) / 0.1);
  for (let o = lo0; o < hi0; o += 0.1) {
    offs.push(o); sc.push(score(o));
    if (++done % 150 === 0) { onProgress && onProgress(done / total); await yieldUi(); }
  }
  const order = sc.map((s, i) => i).sort((a, b) => sc[b] - sc[a]);
  const picked = [];
  for (const i of order) {
    if (picked.every((p) => Math.abs(offs[i] - p) > 1.0)) picked.push(offs[i]);
    if (picked.length >= 5) break;
  }
  const refine = (c) => {
    let best = c, bs = -Infinity;
    for (let o = c - 0.3; o < c + 0.3; o += 0.02) { const s = score(o); if (s > bs) { bs = s; best = o; } }
    return { offset: best, score: bs };
  };
  const cands = picked.map(refine).sort((a, b) => b.score - a.score);
  const sorted = [...sc].sort((a, b) => a - b);
  const median = sorted[sorted.length >> 1];
  const peak = cands[0].score - median;
  const runner = cands.length > 1 ? cands[1].score - median : 0;
  const ratio = runner > 0 ? peak / runner : Infinity;
  // a clear winner (well above the runner-up and the bulk of offsets) is "high"; a close second place needs a look
  const confidence = peak >= 3 && ratio >= 1.8 ? "high" : peak >= 2 && ratio >= 1.3 ? "medium" : "low";
  onProgress && onProgress(1);
  return { offset: cands[0].offset, score: cands[0].score, median, candidates: cands, confidence, ratio };
}

// ---------------------------------------------------------------- telemetry
function lowerBound(a, x) {   // first index with a[i] >= x
  let lo = 0, hi = a.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (a[m] < x) lo = m + 1; else hi = m; }
  return lo;
}
function interp(xs, ys, x) {
  const n = xs.length;
  if (x <= xs[0]) return ys[0];
  if (x >= xs[n - 1]) return ys[n - 1];
  const i = lowerBound(xs, x);
  const x0 = xs[i - 1], x1 = xs[i];
  return x1 > x0 ? ys[i - 1] + (ys[i] - ys[i - 1]) * (x - x0) / (x1 - x0) : ys[i];
}

export class Telemetry {
  /** data: the JSON from ride_report.video.video_data */
  constructor(data) {
    this.rt = Float64Array.from(data.rt);
    this.rpm = Float64Array.from(data.rpm);
    this.thr = data.thr ? Float64Array.from(data.thr) : null;
    this.gear = Int8Array.from(data.gear);
    const g = data.gps;
    this.gt = Float64Array.from(g.t);
    this.x = Float64Array.from(g.x); this.y = Float64Array.from(g.y);
    this.speed = Float64Array.from(g.speed); this.ay = Float64Array.from(g.ay); this.ax = Float64Array.from(g.ax);
    this.hc = Float64Array.from(g.h, Math.cos); this.hs = Float64Array.from(g.h, Math.sin);   // average the direction as a vector
    this.lead = data.gps_lead ?? 0.3;
    this.laps = data.laps;
    this.bestNo = data.best_no;
    this.best = (data.laps.find((l) => l.no === data.best_no) || {}).time ?? null;
    this.road = data.road;
    this.course = data.course || null;   // a registered course: {short, numbering, corners:[{no,x,y}]}
    this.upT = [];   // when the gear went up (for the ▲ UP mark)
    for (let i = 1; i < this.gear.length; i++) if (this.gear[i] > this.gear[i - 1] && this.gear[i - 1] > 0) this.upT.push(this.rt[i]);
  }

  lapAt(T) { return this.laps.find((l) => T >= l.start && T < l.end) || null; }

  /** The values to draw at log time T (not video time). */
  atLog(T) {
    const Tg = T + this.lead;
    const i = Math.min(this.rt.length - 1, Math.max(0, lowerBound(this.rt, Tg)));
    const lap = this.lapAt(T);
    const prev = lap ? this.laps.find((l) => l.no === lap.no - 1) : null;
    const h = Math.atan2(interp(this.gt, this.hs, Tg), interp(this.gt, this.hc, Tg));
    const trail = [], path = [];
    for (let k = 0; k <= 10; k++) {
      const t = Tg - 1 + k * 0.1;
      trail.push([interp(this.gt, this.ay, t), interp(this.gt, this.ax, t)]);
    }
    for (let k = 0; k <= 25; k++) {   // 2 s behind and 3 s ahead; index 10 is now
      const t = Tg - 2 + k * 0.2;
      path.push([interp(this.gt, this.x, t), interp(this.gt, this.y, t)]);
    }
    let up = false;
    for (const u of this.upT) { if (u <= T && T < u + 0.5) { up = true; break; } if (u > T) break; }
    return {
      rpm: interp(this.rt, this.rpm, T),
      thr: this.thr ? interp(this.rt, this.thr, T) : null,
      speed: interp(this.gt, this.speed, Tg),
      ax: interp(this.gt, this.ax, Tg), ay: interp(this.gt, this.ay, Tg),
      gear: this.gear[i], up,
      lapNo: lap ? lap.no : null, lapTime: lap ? T - lap.start : null, prev: prev ? prev.time : null,
      pos: [interp(this.gt, this.x, Tg), interp(this.gt, this.y, Tg)], h, trail, path,
    };
  }
  at(tv, offset) { return this.atLog(tv + offset); }

  /** Laps whose whole run fits inside the video: [{...lap, covered: seconds of it inside, full: bool}] */
  lapsInVideo(duration, offset) {
    return this.laps.map((l) => {
      const a = Math.max(l.start, offset), b = Math.min(l.end, offset + duration);
      return { ...l, covered: Math.max(0, b - a), full: l.start >= offset && l.end <= offset + duration };
    });
  }
}

/** The lap to offer first: the fastest valid lap that lies wholly inside the video; else the one most of which is in it. */
export function defaultLap(lapsInVideo) {
  const full = lapsInVideo.filter((l) => l.full && l.valid);
  if (full.length) return full.reduce((a, b) => (b.time < a.time ? b : a));
  const part = lapsInVideo.filter((l) => l.covered > 0);
  return part.length ? part.reduce((a, b) => (b.covered > a.covered ? b : a)) : null;
}

// ---- time within a lap <-> time in the video. Log time = video time + offset (the same rule as lapsInVideo).
export const lapTimeAtVideo = (lap, offset, videoT) => videoT + offset - lap.start;
export const videoTimeAtLap = (lap, offset, lapT) => lap.start + lapT - offset;

/** The lap the in-lap bar follows: the lap picked for export; with "all" (no lap picked), the lap the video is in
 *  right now, else null. `laps` are Telemetry laps ({no, start, end, ...}); `sel` is the picker's value. */
export function lapForBar(laps, sel, offset, videoT) {
  if (sel !== "all" && sel != null) return laps.find((l) => String(l.no) === String(sel)) || null;
  const T = videoT + offset;
  return laps.find((l) => T >= l.start && T < l.end) || null;
}

export const fmtLap = (s, dec = 3) => {
  if (s == null || !Number.isFinite(s)) return "-";
  const m = Math.floor(s / 60);
  return `${m}:${(s - m * 60).toFixed(dec).padStart(3 + dec, "0")}`;
};
