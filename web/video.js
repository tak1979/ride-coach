"use strict";
// ride-coach video page: puts the meters of a Drogger log on a video, in the browser.
// Nothing is uploaded: the log is read with Python (Pyodide), the video is decoded and encoded with WebCodecs
// (Mediabunny), and the result is a file saved from the page.
import {
  ALL_FORMATS, AudioBufferSink, BlobSource, BufferTarget, Conversion, Input, Mp4OutputFormat, Output, QUALITY_HIGH,
  getFirstEncodableVideoCodec,
} from "./vendor/mediabunny.min.mjs?v=__BUILD__";
import { Telemetry, defaultLap, fmtLap, lapForBar, lapTimeAtVideo, syncByEngineSound, toMono16k, videoTimeAtLap } from "./videolib.js?v=__BUILD__";
import { Overlay } from "./videodraw.js?v=__BUILD__";

const BUILD = "__BUILD__";
const v = (url) => `${url}${url.includes("?") ? "&" : "?"}v=${BUILD}`;
const $ = (id) => document.getElementById(id);
const tick = () => new Promise((r) => setTimeout(r, 30));
const AUDIO_SECONDS = 180;   // the first three minutes of the sound are searched
const PY_FILES = ["__init__.py", "geo.py", "gearing.py", "laps.py", "loader.py", "courses_data.py", "courses.py", "video.py"];

const S = {
  py: null, runs: [], run: null, vehicles: [], riders: [], vehicle: null, rider: null,
  tel: null, overlay: null, gen: 0, tvs: [], file: null, input: null, info: null, offset: 0, sync: null, url: null, conv: null, raf: 0, lapsIn: [],
};
window.__rc = S;   // for the automated browser test

// ---------------------------------------------------------------- the runs saved by the analysis page
function db() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open("ride-coach", 1);
    req.onupgradeneeded = () => {
      req.result.createObjectStore("runs", { keyPath: "id", autoIncrement: true });
      req.result.createObjectStore("meta", { keyPath: "key" });
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}
async function tx(store, mode, fn) {
  const d = await db();
  return new Promise((resolve, reject) => {
    const t = d.transaction(store, mode);
    const out = fn(t.objectStore(store));
    t.oncomplete = () => resolve(out && "result" in out ? out.result : undefined);
    t.onerror = () => reject(t.error);
    t.onabort = () => reject(t.error);
  });
}
const allRuns = () => tx("runs", "readonly", (s) => s.getAll());
const addRunToDb = (run) => tx("runs", "readwrite", (s) => s.add(run));
const getMeta = async (key) => { const r = await tx("meta", "readonly", (s) => s.get(key)); return r ? r.value : null; };
const setMeta = (key, value) => tx("meta", "readwrite", (s) => s.put({ key, value }));
const touch = () => tx("meta", "readwrite", (s) => s.put({ key: "changedAt", value: Date.now() }));

async function fetchJson(url) { const r = await fetch(v(url)); if (!r.ok) throw new Error(url + " " + r.status); return r.json(); }

// ---------------------------------------------------------------- Python
function engineMsg(text, pct) { $("engineMsg").textContent = text; if (pct != null) $("engineBar").value = pct; }
async function initEngine() {
  engineMsg("Python を読み込んでいます…", 10);
  const py = await loadPyodide();
  engineMsg("numpy / pandas を読み込んでいます…", 30);
  await py.loadPackage(["numpy", "pandas"]);
  engineMsg("解析プログラムを読み込んでいます…", 80);
  py.FS.mkdirTree("/home/pyodide/ride_report");
  for (const f of PY_FILES) {
    py.FS.writeFile(`/home/pyodide/ride_report/${f}`, new Uint8Array(await (await fetch(v(`ride_report/${f}`))).arrayBuffer()));
  }
  py.runPython("import sys, json\nsys.path.insert(0, '/home/pyodide')\nfrom ride_report import video");
  S.py = py;
  engineMsg("準備できました", 100);
  $("engineBox").hidden = true;
}

// ---------------------------------------------------------------- 1. the log
const fillSelect = (sel, items, value) => {
  sel.innerHTML = "";
  for (const [val, text] of items) { const o = document.createElement("option"); o.value = val; o.textContent = text; sel.appendChild(o); }
  if ([...sel.options].some((o) => o.value === String(value))) sel.value = String(value);
};
async function refreshRuns(selectId) {
  S.runs = (await allRuns()).sort((a, b) => a.addedAt - b.addedAt);
  // the run last chosen on the analysis page, if it is still there
  const last = selectId ?? await getMeta("lastSel");
  fillSelect($("runSel"), S.runs.length ? S.runs.map((r) => [r.id, r.name]) : [["", "（保存した走行はありません）"]],
    S.runs.some((r) => r.id === last) ? last : S.runs.at(-1)?.id);
}
async function renderRiders(value) {
  const veh = $("vehicleSel").value;
  fillSelect($("riderSel"), [["", "設定なし（車種の初期値）"], ...S.riders.filter((r) => !r.vehicle || r.vehicle === veh).map((r) => [r.id, r.name])], value || "");
}
// Each new run, video or search moves the generation on; work begun before that drops its result.
async function loadRun() {
  S.gen++;
  $("syncBar").hidden = true;
  cancelAnimationFrame(S.raf);   // the preview draws the run that is being left
  const id = Number($("runSel").value);
  S.run = S.runs.find((r) => r.id === id) || null;
  S.tel = null; S.overlay = null;
  $("lapSel").innerHTML = "";   // another run: the lap is picked anew
  $("videoBox").hidden = true; $("syncBox").hidden = true; $("outBox").hidden = true;
  if (!S.run) { $("runMsg").textContent = "走行を選んでください"; return; }
  const own = S.vehicles.filter((x) => !x.teacher_only);
  const sv = S.run.settings?.vehicle || await getMeta("lastVehicle");
  fillSelect($("vehicleSel"), own.map((x) => [x.id, x.name]), own.some((x) => x.id === sv) ? sv : own[0].id);
  await renderRiders(S.run.settings?.rider);
  await buildTelemetry();
}
async function buildTelemetry() {
  S.gen++;
  if (!S.run) return;
  $("runMsg").textContent = "走行ログを読んでいます…";
  await tick();
  try {
    const vehicle = await fetchJson(`vehicles/${$("vehicleSel").value}.json`);
    const rid = $("riderSel").value;
    const rider = rid ? await fetchJson(`riders/${rid}.json`) : null;
    S.vehicle = vehicle; S.rider = rider;
    S.py.globals.set("_csv", S.run.csv);
    S.py.globals.set("_opt", JSON.stringify({ vehicle, rider }));
    const data = JSON.parse(S.py.runPython("video.video_data(_csv, _opt)"));
    S.tel = new Telemetry(data);
    S.overlay = new Overlay(S.tel, vehicle, {});
    const best = S.tel.laps.find((l) => l.no === S.tel.bestNo);
    $("runMsg").textContent = `${S.tel.rt.length.toLocaleString()} 行 / ${S.tel.laps.length} 周` + (best ? ` / ベストラップ 周 ${best.no}（${fmtLap(best.time)}）` : "");
    $("videoBox").hidden = false;
    if (S.file) await openVideo(S.file);
  } catch (e) {
    $("runMsg").innerHTML = "";
    const b = document.createElement("div"); b.className = "banner err"; b.textContent = String(e.message || e).split("\n").filter(Boolean).pop();
    $("runMsg").appendChild(b);
    $("videoBox").hidden = true;
  }
}

// ---------------------------------------------------------------- 2. the video
// When the video was shot, from the file's own tags: an iPhone writes the local time with its offset
// (com.apple.quicktime.creationdate, "2026-11-01T10:23:45+0900"); other cameras only the creation time in UTC.
// Falls back to the file's last-modified time (an upload or a copy can change that).
async function shotTime(input, file) {
  try {
    const tags = await input.getMetadataTags();
    const local = tags.raw && tags.raw["com.apple.quicktime.creationdate"];
    const m = typeof local === "string" && local.match(/^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)/);
    if (m && tags.date instanceof Date && tags.date.getUTCFullYear() >= 2000) {
      // show the clock reading the phone wrote (its own time zone), not the viewer's
      return { date: new Date(+m[1], +m[2] - 1, +m[3]), text: `${m[1]}/${m[2]}/${m[3]} ${m[4]}:${m[5]}:${m[6]}`, from: "iPhone の撮影情報", utc: tags.date };
    }
    const t = tags.date instanceof Date ? tags.date : tags.creationTime;
    if (t instanceof Date && t.getUTCFullYear() >= 2000) {
      const text = t.toLocaleString("ja-JP", { year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" });
      return { date: t, text, from: "動画の作成時刻", utc: t };
    }
  } catch { /* no tags: use the file's time */ }
  return null;
}

async function openVideo(file) {
  const gen = ++S.gen;
  S.file = file;
  $("syncBox").hidden = true; $("outBox").hidden = true; $("lapBox").hidden = true;
  if (S.input) { try { S.input.dispose?.(); } catch { /* ignore */ } }
  if (S.url) URL.revokeObjectURL(S.url);
  $("videoMsg").textContent = "動画を調べています…";
  try {
    const input = new Input({ source: new BlobSource(file), formats: ALL_FORMATS });
    const vt = await input.getPrimaryVideoTrack();
    const at = await input.getPrimaryAudioTrack();
    if (!vt) throw new Error("映像が見つかりません。MP4 の動画を選んでください");
    if (!at) throw new Error("この動画には音声がありません。エンジン音で時刻を合わせるには、音声つきの動画が必要です");
    const dur = await input.computeDuration();
    const canDecode = await vt.canDecode();
    if (gen !== S.gen) return;
    S.input = input;
    S.info = { w: vt.displayWidth, h: vt.displayHeight, dur, codec: vt.codec, canDecode };
    if (!canDecode) {
      throw new Error(`この動画の形式（${vt.codec}）を、このブラウザでは読めません。Chrome か Edge の最新版で開いてください（H.265 の動画は、パソコンによっては読めません）`);
    }
    const shot = await shotTime(input, file);
    if (gen !== S.gen) return;
    $("videoMsg").textContent = `${vt.displayWidth}×${vt.displayHeight} / ${fmtLap(dur, 1)} / ${vt.codec}`
      + (shot ? ` / 撮影 ${shot.text}（${shot.from}）` : "");
    S.url = URL.createObjectURL(file);
    $("pv").src = S.url;
    $("dateText").value = (shot ? shot.date : new Date(file.lastModified)).toLocaleDateString("ja-JP", { year: "numeric", month: "2-digit", day: "2-digit" });
    $("riderText").value = S.rider?.name && S.rider.name !== "neil" ? S.rider.name : "";
    $("audioStart").value = "0";
    $("syncBox").hidden = false;
    const kept = await getMeta(offsetKey());
    if (gen !== S.gen) return;
    if (kept) useKept(kept.offset); else await runSync(0);
  } catch (e) {
    if (gen !== S.gen) return;
    $("videoMsg").innerHTML = "";
    const b = document.createElement("div"); b.className = "banner err"; b.textContent = e.message || String(e);
    $("videoMsg").appendChild(b);
  }
}

// ---------------------------------------------------------------- 3. the sync
// The offset settled for this run and video is kept on the device, so it is not searched for (or nudged) again.
// The video is known by its size and length: a phone may give the same file another name each time it is picked.
const offsetKey = () => `voffset:${S.run.id}|${S.file.size}|${S.info.dur.toFixed(2)}`;
const keepOffset = () => setMeta(offsetKey(), { offset: S.offset }).catch(() => {});
function useKept(offset) {
  S.sync = null; S.offset = offset; S.audioStart = 0;
  fillSelect($("candSel"), [["", "（合わせ直すと出ます）"]], "");
  const b = document.createElement("div"); b.className = "banner ok"; b.textContent = "前回合わせた値を使っています ";
  const again = document.createElement("button"); again.id = "againBtn"; again.textContent = "エンジン音で合わせ直す";
  again.onclick = () => runSync(0);
  b.appendChild(again);
  $("syncMsg").innerHTML = "";
  $("syncMsg").appendChild(b);
  $("syncNote").textContent = `動画の 0 秒 ＝ 走行ログの ${offset.toFixed(2)} 秒`;
  afterSync();
}
async function extractAudio(start) {
  const at = await S.input.getPrimaryAudioTrack();
  const end = Math.min(S.info.dur, start + AUDIO_SECONDS);
  const sink = new AudioBufferSink(at);
  const parts = [];
  let rate = 0, n = 0;
  for await (const { buffer } of sink.buffers(start, end)) {
    rate = buffer.sampleRate;
    const ch = buffer.numberOfChannels, len = buffer.length, mono = new Float32Array(len);
    for (let c = 0; c < ch; c++) { const d = buffer.getChannelData(c); for (let i = 0; i < len; i++) mono[i] += d[i] / ch; }
    parts.push(mono); n += len;
  }
  if (!n) throw new Error("音声を取り出せませんでした");
  const all = new Float32Array(n);
  let o = 0;
  for (const p of parts) { all.set(p, o); o += p.length; }
  return toMono16k([all], rate);
}
async function runSync(start) {
  const gen = ++S.gen;
  $("syncMsg").textContent = "エンジン音と走行ログの回転数を重ねて、時刻を合わせています…";
  $("syncNote").textContent = "";
  $("syncBar").hidden = false; $("syncBar").value = 0;
  await tick();
  try {
    const audio = await extractAudio(start);
    if (gen !== S.gen) return;
    const r = await syncByEngineSound(audio, S.tel.rt, S.tel.rpm, { audioStart: start, onProgress: (p) => ($("syncBar").value = Math.round(p * 100)) });
    if (gen !== S.gen) return;
    S.sync = r; S.offset = r.offset;
    const words = { high: ["ok", "確かさ: 高い。ほぼ合っています"], medium: ["warn", "確かさ: 中くらい。再生して針と音を確かめてください"], low: ["err", "確かさ: 低い。エンジン音が小さいか、別の走行かもしれません。下の「うまく合わないとき」を見てください"] }[r.confidence];
    $("syncMsg").innerHTML = "";
    const b = document.createElement("div"); b.className = `banner ${words[0]}`; b.textContent = words[1];
    $("syncMsg").appendChild(b);
    $("syncNote").textContent = `動画の 0 秒 ＝ 走行ログの ${r.offset.toFixed(2)} 秒（目安の精度 ±0.05 秒）`;
    fillSelect($("candSel"), r.candidates.map((c, i) => [i, `${i + 1}. ログの ${c.offset.toFixed(2)} 秒（点数 ${c.score.toFixed(1)}）`]), 0);
    S.audioStart = start;
    if (r.confidence === "high") await keepOffset();   // a doubtful match is kept only once adjusted by hand
    if (gen !== S.gen) return;
    afterSync();
  } catch (e) {
    if (gen !== S.gen) return;
    $("syncMsg").innerHTML = "";
    const b = document.createElement("div"); b.className = "banner err"; b.textContent = e.message || String(e);
    $("syncMsg").appendChild(b);
    S.offset = 0; S.sync = null;
    afterSync();
  } finally {
    if (gen === S.gen) $("syncBar").hidden = true;
  }
}
function afterSync() {
  $("offsetText").textContent = `ずれ補正後: ${S.offset.toFixed(2)} 秒`;
  S.lapsIn = S.tel.lapsInVideo(S.info.dur, S.offset);
  const def = defaultLap(S.lapsIn);
  const items = S.lapsIn.filter((l) => l.covered > 0).map((l) =>
    [l.no, `周 ${l.no}  ${fmtLap(l.time)}${l.no === S.tel.bestNo ? "（ベスト）" : ""}${l.valid ? "" : "（除外された周）"}${l.full ? "" : "（動画に一部だけ）"}`]);
  items.push(["all", "動画の全部（長いと時間がかかります）"]);
  const chosen = $("lapSel").value;   // a fine adjustment keeps the lap being looked at
  fillSelect($("lapSel"), items, items.some(([x]) => String(x) === chosen) ? chosen : def ? def.no : "all");
  $("lapBox").hidden = false;
  $("outBox").hidden = false;
  startPreview();
}
$("candSel").onchange = () => { if (!S.sync) return; S.offset = S.sync.candidates[Number($("candSel").value)].offset; keepOffset(); afterSync(); };
$("resyncBtn").onclick = () => runSync(Math.max(0, Number($("audioStart").value) || 0));
document.querySelectorAll("[data-nudge]").forEach((b) => (b.onclick = () => { S.offset += Number(b.dataset.nudge); keepOffset(); afterSync(); }));

// the preview: the video element plays, the same drawing code puts the meters on a canvas above it
function overlayFor() {
  S.overlay.labels.date = $("dateText").value.trim();
  S.overlay.labels.rider = $("riderText").value.trim();
  S.overlay.labels.note = "時刻はエンジン音で同期";
  S.overlay.labels.title = "データ：Drogger のログ／時刻はエンジン音で同期";
  S.overlay.statics.clear();
  return S.overlay;
}
// our own play controls: the browser's bar would sit on top of the meters
const fmtT = (t) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;
function syncControls() {
  const vid = $("pv"), dur = vid.duration || 0;
  $("playBtn").textContent = vid.paused ? "▶ 再生" : "⏸ 一時停止";
  if (document.activeElement !== $("seek") && dur) $("seek").value = Math.round(vid.currentTime / dur * 1000);
  $("timeText").textContent = `${fmtT(vid.currentTime)} / ${fmtT(dur)}`;
  syncLapBar();
}
// the same position as time within the lap (0 = the lap's start): the bar follows the picked lap, or the lap the video is in
function barLap() {
  return S.tel && S.info ? lapForBar(S.tel.laps, $("lapSel").value, S.offset, $("pv").currentTime) : null;
}
function syncLapBar() {
  const lap = barLap(), bar = $("lapSeek");
  if (!lap) { bar.disabled = true; $("lapTimeText").textContent = "この位置は周の外です"; return; }
  const len = lap.end - lap.start, t = lapTimeAtVideo(lap, S.offset, $("pv").currentTime);
  bar.disabled = false;
  bar.max = Math.round(len * 100);
  if (document.activeElement !== bar) bar.value = Math.round(Math.min(Math.max(t, 0), len) * 100);
  $("lapTimeText").textContent = t < 0 || t > len
    ? `周 ${lap.no}　周の外（${t < 0 ? "スタート前" : "ゴール後"}）`
    : `周 ${lap.no}　${t.toFixed(2)} / ${len.toFixed(2)} 秒`;
}
$("lapSeek").oninput = () => {
  const lap = barLap(), vid = $("pv");
  if (!lap || !vid.duration) return;
  // a lap only partly in the video: the bar goes to the nearest moment the video has
  vid.currentTime = Math.min(Math.max(videoTimeAtLap(lap, S.offset, Number($("lapSeek").value) / 100), 0), vid.duration);
};
$("playBtn").onclick = () => { const v = $("pv"); v.paused ? v.play() : v.pause(); };
$("seek").oninput = () => { const v = $("pv"); if (v.duration) v.currentTime = $("seek").value / 1000 * v.duration; };
function startPreview() {
  cancelAnimationFrame(S.raf);
  overlayFor();
  const vid = $("pv"), cv = $("pc"), ctx = cv.getContext("2d");
  const frame = () => {
    ctx.clearRect(0, 0, cv.width, cv.height);
    syncControls();
    S.overlay.draw(ctx, cv.width, cv.height, vid.currentTime, S.offset, vid.currentTime);
    S.raf = requestAnimationFrame(frame);
  };
  frame();
}
$("dateText").oninput = $("riderText").oninput = () => S.overlay && overlayFor();

// ---------------------------------------------------------------- 4. the export
function clipFor() {
  const sel = $("lapSel").value;
  if (sel === "all") return { start: 0, end: S.info.dur, name: "all", lapNo: null };
  const lap = S.lapsIn.find((l) => String(l.no) === sel);
  const margin = Math.max(0, Number($("margin").value) || 0);
  const start = Math.max(0, lap.start - margin - S.offset), end = Math.min(S.info.dur, lap.end + margin - S.offset);
  return { start, end, name: `lap${lap.no}`, lapNo: lap.no };
}
async function exportVideo() {
  const clip = clipFor();
  if (clip.end - clip.start < 1) { $("expMsg").textContent = "その周は動画に入っていません。時刻合わせを確かめてください"; return; }
  const H_ = Number($("resSel").value), outH = H_, outW = Math.round((H_ * 16) / 9);
  $("exportBtn").disabled = true; $("cancelBtn").hidden = false; $("result").hidden = true;
  $("expBar").hidden = false; $("expBar").value = 0;
  $("expMsg").textContent = "書き出しの準備をしています…";
  cancelAnimationFrame(S.raf);
  const t0 = performance.now();
  try {
    const codec = await getFirstEncodableVideoCodec(["avc", "vp9", "av1"], { width: outW, height: outH });
    if (!codec) throw new Error("この端末のブラウザでは動画を書き出せません。パソコンの Chrome か Edge で開いてください");
    const ov = overlayFor();
    const canvas = new OffscreenCanvas(outW, outH), ctx = canvas.getContext("2d");
    const iw = S.info.w, ih = S.info.h, sc = Math.min(outW / iw, outH / ih);
    const dw = iw * sc, dh = ih * sc, dx = (outW - dw) / 2, dy = (outH - dh) / 2;
    const output = new Output({ format: new Mp4OutputFormat({ fastStart: "in-memory" }), target: new BufferTarget() });
    S.tvs = [];
    let shift = null;   // video time of a frame = its timestamp in the output + where the clip starts
    const conv = await Conversion.init({
      input: S.input, output, trim: { start: clip.start, end: clip.end },
      video: {
        codec, quality: QUALITY_HIGH, forceTranscode: true, processedWidth: outW, processedHeight: outH,
        process: (sample) => {
          if (shift === null) shift = Math.abs(sample.timestamp - clip.start) < Math.abs(sample.timestamp) ? 0 : clip.start;   // timestamps keep the input clock, or restart at 0
          const tv = sample.timestamp + shift;
          if (S.tvs.length < 200000) S.tvs.push([sample.timestamp, tv]);   // read by the browser test
          ctx.fillStyle = "#000"; ctx.fillRect(0, 0, outW, outH);
          sample.draw(ctx, dx, dy, dw, dh);
          ov.draw(ctx, outW, outH, tv, S.offset, tv - clip.start);
          return canvas;
        },
      },
    });
    S.conv = conv;
    if (!conv.isValid) {
      const why = conv.discardedTracks.map((d) => `${d.track.type}: ${d.reason}`).join(", ");
      throw new Error("動画を書き出せません（" + why + "）");
    }
    conv.onProgress = (p) => {
      $("expBar").value = Math.round(p * 100);
      const sec = (performance.now() - t0) / 1000;
      $("expMsg").textContent = `書き出し中 ${Math.round(p * 100)}%（経過 ${Math.round(sec)} 秒` + (p > 0.05 ? `・あと約 ${Math.round(sec / p * (1 - p))} 秒）` : "）");
    };
    await conv.execute();
    const buf = output.target.buffer;
    const blob = new Blob([buf], { type: "video/mp4" });
    const url = URL.createObjectURL(blob);
    $("saveLink").href = url;
    $("saveLink").download = `overlay-${clip.name}.mp4`;
    $("saveInfo").textContent = `${(blob.size / 1e6).toFixed(0)} MB / ${codec === "avc" ? "H.264" : codec}`;
    $("resultVideo").src = url;
    S.outFile = new File([blob], `overlay-${clip.name}.mp4`, { type: "video/mp4" });
    $("shareRow").hidden = !(navigator.canShare && navigator.canShare({ files: [S.outFile] }));   // the iPhone/Android share sheet
    $("result").hidden = false;
    const secs = (performance.now() - t0) / 1000;
    $("expMsg").textContent = `${(clip.end - clip.start).toFixed(1)} 秒の動画を ${secs.toFixed(0)} 秒で書き出しました（${(( clip.end - clip.start) / secs).toFixed(2)} 倍速）`;
    S.last = { seconds: secs, clip: clip.end - clip.start, codec, size: blob.size, url, shift };
  } catch (e) {
    $("expMsg").textContent = e && e.name === "ConversionCanceledError" ? "やめました" : "書き出せませんでした: " + (e.message || e);
  } finally {
    $("exportBtn").disabled = false; $("cancelBtn").hidden = true; $("expBar").hidden = true; S.conv = null;
    startPreview();
  }
}
$("shareBtn").onclick = async () => {
  try { await navigator.share({ files: [S.outFile] }); } catch (e) { if (e.name !== "AbortError") $("expMsg").textContent = "共有できませんでした: " + (e.message || e); }
};
$("exportBtn").onclick = exportVideo;
$("cancelBtn").onclick = () => S.conv && S.conv.cancel();

// ---------------------------------------------------------------- start
async function main() {
  $("buildInfo").textContent = `版: ${BUILD}`;
  // LINE, Instagram, Facebook ... open links in their own browser, which cannot save a file the page made
  if (/\bLine\/|FBAN|FBAV|Instagram|MicroMessenger|KAKAOTALK/i.test(navigator.userAgent)) {
    $("supportBanner").innerHTML = `<div class="banner err">このページは LINE などアプリの中のブラウザで開かれています。ここでは動画を保存できません。
      右下（または右上）の共有・「…」のボタンから <b>「Safari で開く」</b>（Android は「Chrome で開く」）を選んで、開き直してください。</div>`;
  }
  const missing = [];
  if (typeof VideoEncoder === "undefined" || typeof VideoDecoder === "undefined") missing.push("動画を読み書きする機能（WebCodecs）");
  if (typeof OffscreenCanvas === "undefined") missing.push("OffscreenCanvas");
  if (missing.length) {
    $("supportBanner").innerHTML += `<div class="banner err">このブラウザでは動画を作れません（足りないもの: ${missing.join("、")}）。パソコンの Chrome か Edge で開いてください。</div>`;
  }
  try { await document.fonts.load('700 24px "M PLUS 1p"'); await document.fonts.load('400 24px "M PLUS 1p"'); } catch { /* fall back to system fonts */ }
  try {
    S.vehicles = await fetchJson("vehicles/index.json");
    S.riders = await fetchJson("riders/index.json");
    await initEngine();
  } catch (e) {
    engineMsg("読み込みに失敗しました: " + e.message + "（通信を確認して再読み込みしてください）", 0);
    $("engineBox").classList.add("banner", "err");
    return;
  }
  await refreshRuns();
  $("runSel").onchange = loadRun;
  $("vehicleSel").onchange = async () => { await renderRiders(""); await buildTelemetry(); };
  $("riderSel").onchange = buildTelemetry;
  $("csvInput").onchange = async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    const id = await addRunToDb({ name: f.name, addedAt: Date.now(), csv: await f.text(), settings: {} });
    await touch();
    await refreshRuns(id);
    await loadRun();
  };
  $("videoInput").onchange = (e) => e.target.files[0] && openVideo(e.target.files[0]);
  await loadRun();
  S.ready = true;
}
main();
