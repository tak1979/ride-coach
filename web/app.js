"use strict";
// ride-coach web page. Python (analysis/ride_report) runs in the browser through Pyodide.
// Runs are kept in IndexedDB on this device only; nothing is uploaded.

const BUILD = "__BUILD__"; // replaced by web/build_site.py; added to every URL so phones never mix old and new files
const v = (url) => `${url}${url.includes("?") ? "&" : "?"}v=${BUILD}`;
const $ = (id) => document.getElementById(id);
const tick = () => new Promise((r) => setTimeout(r, 30));

// ---------- IndexedDB ----------
const DB_NAME = "ride-coach";
let dbp = null;
function db() {
  if (!dbp) {
    dbp = new Promise((resolve, reject) => {
      const req = indexedDB.open(DB_NAME, 1);
      req.onupgradeneeded = () => {
        req.result.createObjectStore("runs", { keyPath: "id", autoIncrement: true });
        req.result.createObjectStore("meta", { keyPath: "key" });
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  }
  return dbp;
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
const putRun = (r) => tx("runs", "readwrite", (s) => s.put(r));
const delRun = (id) => tx("runs", "readwrite", (s) => s.delete(id));
async function getMeta(key, dflt = null) {
  const r = await tx("meta", "readonly", (s) => s.get(key));
  return r ? r.value : dflt;
}
const setMeta = (key, value) => tx("meta", "readwrite", (s) => s.put({ key, value }));
// "changedAt" moves on every change; the banner shows while it is newer than the last export.
const touch = () => setMeta("changedAt", Date.now());

// ---------- state ----------
const S = { runs: [], teachers: [], teacherId: null, selId: null, info: null, vehicles: [], riders: [], vehCache: {}, ridCache: {}, py: null, ready: false, last: null };

async function fetchJson(url) { const r = await fetch(v(url)); if (!r.ok) throw new Error(url + " " + r.status); return r.json(); }
const vehicleData = async (id) => (S.vehCache[id] ||= await fetchJson(`vehicles/${id}.json`));
const riderData = async (id) => (S.ridCache[id] ||= await fetchJson(`riders/${id}.json`));

// ---------- engine (Pyodide) ----------
function engineMsg(text, pct) {
  $("engineMsg").textContent = text;
  if (pct != null) $("engineBar").value = pct;
}
async function initEngine() {
  try {
    engineMsg("Python を読み込んでいます…", 10);
    const py = await loadPyodide();
    engineMsg("numpy / pandas / matplotlib を読み込んでいます…", 30);
    await py.loadPackage(["numpy", "pandas", "matplotlib"]);
    engineMsg("解析プログラムを読み込んでいます…", 75);
    const files = await fetchJson("pyfiles.json");
    py.FS.mkdirTree("/home/pyodide/ride_report");
    for (const f of files) {
      py.FS.writeFile(`/home/pyodide/ride_report/${f}`, new Uint8Array(await (await fetch(v(`ride_report/${f}`))).arrayBuffer()));
    }
    engineMsg("日本語フォントを読み込んでいます…", 85);
    py.FS.mkdirTree("/home/pyodide/fonts");
    const fonts = ["MPLUS1p-Regular.ttf", "MPLUS1p-Bold.ttf"];
    for (const f of fonts) {
      py.FS.writeFile(`/home/pyodide/fonts/${f}`, new Uint8Array(await (await fetch(v(`fonts/${f}`))).arrayBuffer()));
    }
    py.runPython("import sys, json\nsys.path.insert(0, '/home/pyodide')\nfrom ride_report import webapi");
    py.globals.set("_fonts", JSON.stringify(fonts.map((f) => `/home/pyodide/fonts/${f}`)));
    const name = py.runPython("webapi.setup_fonts(_fonts)");
    await loadAerialIndex(py);
    S.py = py;
    S.ready = true;
    S.fontName = name;
    engineMsg(`準備できました（フォント: ${name || "なし"}）`, 100);
    showMetrics();
    $("engineBox").style.display = "none";
    if (S.selId) await selectRun(S.selId);
  } catch (e) {
    engineMsg("解析エンジンの読み込みに失敗しました: " + e.message + "（通信を確認して再読み込みしてください）", 0);
    $("engineBox").classList.add("banner", "err");
  }
}
// build stamp, and whether this device's FreeType measures text (on iPhone it does not: the report's layout
// then measures from the font file). Shown so a phone's screenshot says which way its report was laid out.
function showMetrics() {
  let m = null;
  try { m = JSON.parse(S.py.runPython("webapi.text_metrics_status()")); } catch (e) { /* older engine */ }
  $("buildInfo").textContent = `版: ${BUILD}` + (!m ? "" : m.freetype_ok ? "・文字の計測: 通常"
    : `・文字の計測: フォントファイルから（FreeType が 幅${m.w} 高さ${m.h} を返したため。${m.from_file}/${m.fallbacks} 回）`);
}
function py(fn, ...args) {
  args.forEach((a, i) => S.py.globals.set(`_a${i}`, a));
  return JSON.parse(S.py.runPython(`${fn}(${args.map((_, i) => `_a${i}`).join(", ")})`));
}

// ---------- banners ----------
async function persistStatus() {
  const box = $("persistBanner");
  if (!navigator.storage || !navigator.storage.persisted) { box.innerHTML = ""; return; }
  const ok = await navigator.storage.persisted();
  box.innerHTML = ok ? "" : '<div class="banner warn">この端末が保存を「消えにくい形」にしていません。ホーム画面に追加して使うか、バックアップをこまめに書き出してください。</div>';
}
async function askPersist() {
  if (navigator.storage && navigator.storage.persist) { try { await navigator.storage.persist(); } catch (e) { /* ignore */ } }
  await persistStatus();
}
async function backupStatus() {
  const changed = await getMeta("changedAt", 0);
  const exported = await getMeta("exportedAt", 0);
  const box = $("backupBanner");
  if (!S.runs.length) { box.innerHTML = ""; return; }
  if (changed > exported) {
    box.innerHTML = '<div class="banner warn">バックアップに書き出していない変更があります。下の「バックアップを書き出す」を押してください。</div>';
  } else {
    box.innerHTML = `<div class="banner ok">最後のバックアップ: ${new Date(exported).toLocaleString("ja-JP")}</div>`;
  }
}

// ---------- runs ----------
async function refreshRuns() {
  S.runs = (await allRuns()).sort((a, b) => a.addedAt - b.addedAt);
  // the teacher is an uploaded run (its id) or a built-in teacher ("builtin:<id>")
  S.teacherId = await getMeta("teacherId");
  if (S.teacherId && !S.runs.some((r) => r.id === S.teacherId) && !builtinTeacher()) S.teacherId = null;
  const ul = $("runList");
  ul.innerHTML = "";
  for (const r of S.runs) {
    const li = document.createElement("li");
    if (r.id === S.selId) li.className = "sel";
    li.innerHTML = '<span class="name"></span>'
      + '<label class="tick pick"><input type="checkbox"><span>解析する</span></label>'
      + '<label class="tick teacher"><input type="checkbox"><span>教師データ</span></label>'
      + '<button class="del danger">削除</button>';
    li.querySelector(".name").textContent = r.name;
    // one run to analyse: ticking it is the same as tapping the row; unticking leaves no run chosen
    const pl = li.querySelector(".pick");
    const pick = pl.querySelector("input");
    pl.onclick = (e) => e.stopPropagation();
    pick.onchange = async () => { if (pick.checked) await selectRun(r.id); else await unselectRun(); };
    // one teacher run at most: ticking one unticks the others (refreshRuns redraws the list)
    const tl = li.querySelector(".teacher");
    const tick = tl.querySelector("input");
    tick.checked = r.id === S.teacherId;
    tl.classList.toggle("on", tick.checked);
    tl.onclick = (e) => e.stopPropagation(); // ticking must not also select the run
    tick.onchange = async () => { await setTeacher(tick.checked ? r.id : null); };
    li.querySelector(".del").onclick = async (e) => {
      e.stopPropagation();
      if (!confirm(`「${r.name}」を削除しますか？（バックアップが無いと戻せません）`)) return;
      await delRun(r.id);
      if (S.teacherId === r.id) await setMeta("teacherId", null);
      if (S.selId === r.id) S.selId = null;
      await touch();
      await refreshRuns();
    };
    li.onclick = () => selectRun(r.id);
    ul.appendChild(li);
  }
  // built-in teacher laps (teachers/): always listed, only as a teacher (they are one lap, not a ride to analyse)
  for (const b of S.teachers) {
    const id = `builtin:${b.id}`;
    const veh = S.vehicles.find((x) => x.id === b.vehicle);
    const li = document.createElement("li");
    li.className = "builtin";
    li.innerHTML = '<span class="name"></span><span class="badge">組み込み</span>'
      + '<label class="tick teacher"><input type="checkbox"><span>教師データ</span></label>';
    li.querySelector(".name").textContent = `${b.name}（${veh ? veh.name : b.vehicle}）`;
    const tl = li.querySelector(".teacher");
    const tick = tl.querySelector("input");
    tick.checked = S.teacherId === id;
    tl.classList.toggle("on", tick.checked);
    tick.onchange = async () => { await setTeacher(tick.checked ? id : null); };
    ul.appendChild(li);
  }
  await refreshRunListOnly();
  $("settingsBox").hidden = !S.selId;
  await backupStatus();
}
async function setTeacher(id) {
  await setMeta("teacherId", id);
  await touch();
  await refreshRuns();
  if (S.selId) {
    // ticking a teacher means "compare with it": back to automatic, then the list says so
    const run = cur();
    if (id != null && run && run.settings.cmpLap != null) { run.settings = { ...run.settings, cmpLap: null }; await putRun(run); }
    if (S.info) renderCmpOptions(id != null ? "" : $("cmpSel").value);
    renderCompareNote();
    renderTeacherVehicle();
    await updateTeacherKappaNote();
  }
}
async function addRun(name, csv) {
  if (!csv || csv.split("\n").length < 5) throw new Error("CSV として読めませんでした");
  const run = { name, addedAt: Date.now(), csv, settings: {} };
  const id = await tx("runs", "readwrite", (s) => s.add(run));
  await touch();
  await askPersist();
  S.selId = id;
  await refreshRuns();
  await selectRun(id);
}
async function handleFiles(files) {
  for (const f of files) {
    try { await addRun(f.name, await f.text()); } catch (e) { alert(`${f.name}: ${e.message}`); }
  }
}

// ---------- settings ----------
const cur = () => S.runs.find((r) => r.id === S.selId);
async function selectRun(id) {
  S.selId = id;
  $("settingsBox").hidden = false;
  $("resultBox").hidden = true;
  $("textBox").hidden = true;
  await refreshRunListOnly();
  const run = cur();
  if (!run) return;
  if (!S.vehicles.length) return;
  const st = run.settings;
  // only YZ250F and WR250X for the analysed run; a teacher-only vehicle (the built-in teachers' bikes) saved
  // on an older run shows the default instead, and is replaced when the run is analysed or its settings change
  const own = analysisVehicles();
  const sv = vehicleId(st.vehicle);
  fillSelect($("vehicleSel"), own.map((v) => [v.id, v.name]), sv || own[0].id);
  const old = sv && !own.some((v) => v.id === sv) ? S.vehicles.find((v) => v.id === sv) : null;
  $("vehNote").textContent = old ? `保存されていた車種 ${old.name} は解析する走行には選べないため、${own[0].name} にしています` : "";
  await renderRiders(st.rider || "");
  S.info = null;
  if (S.ready) {
    $("runMsg").textContent = "周を調べています…";
    await tick();
    try { S.info = py("webapi.inspect", run.csv); } catch (e) { $("runMsg").textContent = "このCSVを読めませんでした: " + e.message; $("runBtn").disabled = true; return; }
  } else {
    $("runMsg").textContent = "解析エンジンの準備が終わるまでお待ちください…";
  }
  renderLapOptions();
  renderRunMsg();
  renderCompareNote();
  renderTeacherVehicle();
  $("runBtn").disabled = !S.ready || !S.info;
  await updateKappaNote();
  await updateTeacherKappaNote();
}
async function refreshRunListOnly() {
  document.querySelectorAll("#runList li:not(.builtin)").forEach((li, i) => {
    const on = !!S.runs[i] && S.runs[i].id === S.selId;
    li.classList.toggle("sel", on);
    li.querySelector(".pick input").checked = on;
    li.querySelector(".pick").classList.toggle("on", on);
  });
  // the teacher is another run's best lap: it is not offered when the run being analysed is the teacher itself
  $("runWarn").innerHTML = S.selId && S.selId === S.teacherId
    ? '<div class="banner warn">「解析する」と「教師データ」が同じ走行です。教師データとは比べず、同じ走行の2番目に速い周と比べます。教師データは別の走行にチェックしてください。</div>'
    : "";
}
async function unselectRun() {
  S.selId = null;
  $("settingsBox").hidden = true;
  $("resultBox").hidden = true;
  $("textBox").hidden = true;
  await refreshRunListOnly();
}
// vehicles for the analysed run (all of them stay available for a teacher)
const analysisVehicles = () => S.vehicles.filter((v) => !v.teacher_only);
// a vehicle id saved on a run, as an id of today's list: a renamed vehicle file (its id changed but for the
// digits, e.g. the displacement taken out of the name) is found by the letters; an unknown id gives ""
const vehicleId = (id) => {
  if (!id) return "";
  if (S.vehicles.some((v) => v.id === id)) return id;
  const key = (x) => x.replace(/[0-9]/g, "");
  const hit = S.vehicles.filter((v) => key(v.id) === key(id));
  return hit.length === 1 ? hit[0].id : "";
};
function fillSelect(sel, items, value) {
  sel.innerHTML = "";
  // items: [value, text, disabled?]; a disabled item is shown but cannot be chosen (nor restored from settings)
  for (const [v, t, off] of items) {
    const o = document.createElement("option");
    o.value = v; o.textContent = t; o.disabled = !!off;
    sel.appendChild(o);
  }
  if ([...sel.options].some((o) => o.value === String(value) && !o.disabled)) sel.value = String(value);
}
async function renderRiders(value) {
  const veh = $("vehicleSel").value;
  const items = [["", "設定なし（車種の初期値を使う）"]];
  for (const r of S.riders) if (!r.vehicle || r.vehicle === veh) items.push([r.id, r.name]);
  fillSelect($("riderSel"), items, value);
}
// ---------- which laps ----------
// run.settings.lap: the lap to analyse (null = the best lap). run.settings.cmpLap: what to compare it with
// (null = automatic: the ticked teacher, else the fastest other lap; a lap number; or "none").
const lapItem = (l) => `周 ${l.no}　${l.text}${l.valid ? "" : `（除外した周${l.reason_text ? `: ${l.reason_text}` : ""}）`}`;
const pickedLap = () => (S.info && $("lapSel").value !== "" ? Number($("lapSel").value) : null);
const mainLapNo = () => pickedLap() ?? (S.info ? S.info.best_no : null);
function renderLapOptions() {
  const run = cur();
  const laps = S.info && S.info.best_no != null ? S.info.laps : [];
  const best = laps.find((l) => l.no === (S.info && S.info.best_no));
  fillSelect($("lapSel"), [["", best ? `ベストラップ（周 ${best.no}　${best.text}）` : "ベストラップ"],
    ...laps.filter((l) => l !== best).map((l) => [String(l.no), lapItem(l)])], (run && run.settings.lap) ?? "");
  applyBestOnly(run ? run.settings.bestOnly ?? run.settings.lap == null : true);
  renderCmpOptions((run && run.settings.cmpLap) ?? "");
}
// 「ベストラップ」 ticked: the analysed lap is the best lap, and the lap list is greyed out
function applyBestOnly(on) {
  $("bestOnly").checked = on;
  if (on) $("lapSel").value = "";
  $("lapSel").disabled = on;
}
// the compare list follows the analysed lap: that lap itself is not offered, and "automatic" says what it will be
function renderCmpOptions(value) {
  const laps = S.info && S.info.best_no != null ? S.info.laps : [];
  const main = mainLapNo();
  const other = laps.filter((l) => l.valid && l.no !== main).sort((a, b) => a.time - b.time)[0];
  const b = builtinTeacher(), t = teacherRun();
  const auto = b ? `教師データ ${b.name}` : t && t.id !== S.selId ? `教師データ ${t.name} のベストラップ`
    : other ? `${main === S.info.best_no ? "2番目に速い周" : "最速の周"}（周 ${other.no}　${other.text}）` : "比較できる周がありません";
  fillSelect($("cmpSel"), [["", `自動: ${auto}`], ...laps.filter((l) => l.no !== main).map((l) => [String(l.no), lapItem(l)]),
    ["none", "比較しない"]], value);
}
function renderRunMsg() {
  if (!S.info) return;
  const l = S.info.laps.find((x) => x.no === mainLapNo());
  $("runMsg").textContent = `${S.info.rows} 点 / ${S.info.laps.length} 周${S.info.has_rpm ? " / 回転数あり" : ""}`
    + (l && S.info.best_no != null ? ` / ${l.no === S.info.best_no ? "ベストラップ " : ""}周 ${l.no}（${l.text}）を解析します` : " / 有効な周が見つかりません");
}

// what the analysed lap is compared with: the lap chosen in the list, nothing, or (automatic) the ticked
// teacher's best lap (an uploaded run other than the one analysed, or a built-in teacher), else another lap
function compareTarget() {
  const picked = S.info ? $("cmpSel").value : "";
  if (picked === "none") return { kind: "none" };
  if (picked !== "") return { kind: "lap", no: Number(picked) };
  const b = builtinTeacher();
  if (b) return { kind: "builtin", b };
  const t = teacherRun();
  if (t && t.id !== S.selId) return { kind: "teacher", t };
  return { kind: "auto" };
}
function renderCompareNote() {
  const c = compareTarget();
  if (c.kind === "lap" || c.kind === "none") {
    $("cmpNote").textContent = builtinTeacher() || teacherRun() ? "教師データとは比べません（「自動」にすると教師データと比べます）" : "";
    return;
  }
  $("cmpNote").textContent = c.kind === "builtin" ? `教師データ ${c.b.name} と比べます`
    : c.kind === "teacher" ? `教師データ ${c.t.name} のベストラップと比べます`
    : teacherRun() ? "同じ走行の周と比べます（教師データが解析する走行と同じため）"
    : "教師データにチェックを入れると、「自動」はその走行のベストラップと比べます";
}
// the teacher's vehicle is kept on the teacher run itself (its settings.vehicle), so it follows that run
// to every analysis it is compared with, and is the same choice as when that run is analysed on its own
const teacherRun = () => S.runs.find((r) => r.id === S.teacherId);  // an uploaded teacher run, or undefined
// a built-in teacher (teachers/) comes with its own vehicle, which cannot be changed
const builtinTeacher = () => typeof S.teacherId === "string" && S.teacherId.startsWith("builtin:")
  ? S.teachers.find((b) => b.id === S.teacherId.slice(8)) || null : null;
function renderTeacherVehicle() {
  const t = teacherRun();
  const b = builtinTeacher();
  const kind = compareTarget().kind;
  const on = S.vehicles.length > 0 && (kind === "teacher" || kind === "builtin");
  $("teacherVehBox").hidden = !on;
  if (!on) return;
  fillSelect($("teacherVehicleSel"), S.vehicles.map((v) => [v.id, v.name]), b ? b.vehicle : vehicleId(t.settings.vehicle) || $("vehicleSel").value);
  $("teacherVehicleSel").disabled = !!b;
}
async function teacherRider(t, veh) {
  // the teacher run's own rider setting, only when it was made for this vehicle
  const rid = t.settings.rider;
  const r = rid ? S.riders.find((x) => x.id === rid) : null;
  return r && (!r.vehicle || r.vehicle === veh) ? await riderData(rid) : null;
}
async function updateTeacherKappaNote() {
  if ($("teacherVehBox").hidden) return;
  const b = builtinTeacher();
  if (b) {
    const v = await vehicleData(b.vehicle);
    const lack = [b.no_throttle && "アクセル開度", b.no_lat_g && "横G"].filter(Boolean);
    $("teacherKappaNote").textContent = `組み込みデータの車種（変えられません）。教師の κ = ${v.lean_kappa}（車種の初期値）`
      + (lack.length ? `。${b.name} は車載動画の音から作ったデータで、${lack.join("・")}はありません` : "");
    return;
  }
  const t = teacherRun();
  if (!t) return;
  const veh = $("teacherVehicleSel").value;
  const v = await vehicleData(veh);
  const r = await teacherRider(t, veh);
  const own = r && r.lean_kappa != null;
  $("teacherKappaNote").textContent = `教師の κ = ${own ? r.lean_kappa : v.lean_kappa}（${own ? "ライダー設定" : "車種の初期値"}）`;
}
async function saveTeacherVehicle() {
  const t = teacherRun();
  if (!t || $("teacherVehBox").hidden || t.id === S.selId) return;
  const veh = $("teacherVehicleSel").value;
  if (t.settings.vehicle !== veh) {
    t.settings = { ...t.settings, vehicle: veh };
    await putRun(t);
  }
}
async function updateKappaNote() {
  const veh = $("vehicleSel").value;
  if (!veh) return;
  const v = await vehicleData(veh);
  const rid = $("riderSel").value;
  const r = rid ? await riderData(rid) : null;
  const k = r && r.lean_kappa != null ? r.lean_kappa : v.lean_kappa;
  $("kappaNote").textContent = `κ = ${k}（${r && r.lean_kappa != null ? "ライダー設定" : "車種の初期値"}）`;
}
async function saveSettings() {
  const run = cur();
  if (!run) return;
  run.settings = {
    vehicle: $("vehicleSel").value,
    rider: $("riderSel").value,
    // the lap lists are filled only once the log has been read: keep what was saved until then
    bestOnly: $("bestOnly").checked,
    lap: S.info ? pickedLap() : run.settings.lap ?? null,
    cmpLap: S.info ? $("cmpSel").value || null : run.settings.cmpLap ?? null,
  };
  await putRun(run);
  renderCompareNote();
  renderTeacherVehicle();
  await saveTeacherVehicle();
  await touch();
  await backupStatus();
  await updateKappaNote();
  await updateTeacherKappaNote();
}

// ---------- aerial photo of the course (corner pages) ----------
// The stored picture of this course goes into Python's file area once; without it (offline the first time) the
// report is drawn as before. It comes from this site (ride_report/aerial/), not from the map service.
const AERIAL_DIR = "/home/pyodide/ride_report/aerial";
const aerialLoaded = new Set();
async function loadAerialIndex(py) {   // small; at start, so inspect can name the course before its picture is loaded
  try {
    py.FS.mkdirTree(AERIAL_DIR);
    py.FS.writeFile(`${AERIAL_DIR}/index.json`, new Uint8Array(await (await fetch(v("ride_report/aerial/index.json"))).arrayBuffer()));
  } catch (e) { /* no photos: reports are drawn without */ }
}
async function ensureAerial(photo) {
  if (!photo || aerialLoaded.has(photo.file) || !S.py) return;
  try {
    const res = await fetch(v(`ride_report/aerial/${photo.file}`));
    if (!res.ok) return;
    S.py.FS.writeFile(`${AERIAL_DIR}/${photo.file}`, new Uint8Array(await res.arrayBuffer()));
    aerialLoaded.add(photo.file);
  } catch (e) { /* no photo: the report is drawn without it */ }
}

// ---------- analysis ----------
async function runAnalysis(withPdf) {
  const run = cur();
  if (!run || !S.ready) return;
  await saveSettings();
  await ensureAerial(S.info && S.info.aerial);
  const st = run.settings;
  const c = compareTarget();
  const opts = { lang: "ja", vehicle: await vehicleData(st.vehicle), rider: st.rider ? await riderData(st.rider) : null, main_no: pickedLap(), compare: c.kind === "lap" ? { kind: "lap", no: c.no } : { kind: c.kind === "builtin" ? "teacher" : c.kind }, pdf: !!withPdf, image_format: "svg" };
  if (c.kind === "teacher") {
    const t = c.t;
    const tv = vehicleId(t.settings.vehicle) || st.vehicle;
    opts.teacher = { csv: t.csv, label: t.name.replace(/\.[^.]+$/, ""), vehicle: await vehicleData(tv), rider: await teacherRider(t, tv) };
  } else if (c.kind === "builtin") {
    const b = c.b;
    const res = await fetch(v(`teachers/${b.id}.csv`));
    if (!res.ok) { alert("組み込みの教師データを読めませんでした"); return; }
    opts.teacher = { csv: await res.text(), label: b.name, vehicle: await vehicleData(b.vehicle), rider: null,
                     no_throttle: !!b.no_throttle, no_lat_g: !!b.no_lat_g };
  }
  $("runBtn").disabled = true;
  $("runMsg").textContent = "解析しています…（数秒〜十数秒）";
  await tick();
  try {
    S.py.globals.set("_opts", JSON.stringify(opts));
    S.py.globals.set("_csv", run.csv);
    const res = JSON.parse(S.py.runPython("webapi.analyze(_csv, _opts)"));
    S.last = res;
    if (window.rideCoachCount) window.rideCoachCount("analysis-run");   // 回数だけ（中身なし）。web/analytics.js
    showResult(res);
    $("runMsg").textContent = "できました";
    showMetrics();
    if (withPdf && res.pdf) downloadBlob(b64ToBlob(res.pdf, "application/pdf"), `${run.name.replace(/\.[^.]+$/, "")}_report.pdf`);
  } catch (e) {
    $("runMsg").textContent = "解析に失敗しました: " + String(e.message).split("\n").filter(Boolean).slice(-1)[0].replace(/^\w+Error: /, "");
  } finally {
    $("runBtn").disabled = false;
  }
}
function showResult(res) {
  const box = $("pages");
  box.innerHTML = "";
  // the seek bar (lap time) over the SVG pages; no bar for a PNG page set or a log with no lap
  RideScrub.reset(res.image_format === "svg" ? res.scrub : null);
  const host = $("scrubHost");
  host.querySelectorAll(".scrubbar").forEach((b) => b.remove());
  host.hidden = !RideScrub.active();
  if (RideScrub.active()) host.appendChild(RideScrub.makeBar());
  res.pages.forEach((b64, i) => {
    const page = document.createElement("div");
    page.dataset.idx = i;
    page.className = "page";
    page.setAttribute("role", "img");
    page.setAttribute("aria-label", `レポート ${i + 1} ページ`);
    if (res.image_format === "svg") {
      // Put the SVG into the page itself (not <img>): text then uses the page's fonts, which an
      // SVG inside <img> could not do on iPhone. The SVG is made here from the log, not fetched.
      const doc = new DOMParser().parseFromString(new TextDecoder().decode(b64ToBytes(b64)), "image/svg+xml");
      const svg = doc.documentElement;
      svg.removeAttribute("width");
      svg.removeAttribute("height");
      const shown = page.appendChild(document.importNode(svg, true));
      RideScrub.attachPage(shown, i);
    } else {
      const img = document.createElement("img");
      img.src = "data:image/png;base64," + b64;
      page.appendChild(img);
    }
    page.onclick = () => openViewer(page);
    box.appendChild(page);
  });
  $("resultBox").hidden = false;
  $("summaryText").value = res.text;
  $("textBox").hidden = false;
  $("resultBox").scrollIntoView({ behavior: "smooth" });
}
function openViewer(page) {
  const box = $("viewerBody");
  const copy = page.firstChild.cloneNode(true);
  copy.querySelectorAll(".scrub-layer").forEach((g) => g.remove());   // the copy gets its own layer, kept in step by RideScrub
  box.replaceChildren(copy);
  const bar = $("viewerBar");
  bar.replaceChildren();
  if (RideScrub.active()) {
    RideScrub.attachPage(copy, Number(page.dataset.idx));
    bar.appendChild(RideScrub.makeBar());
  }
  $("viewer").style.display = "block";
}

// ---------- files / backup ----------
function b64ToBytes(b64) {
  const bin = atob(b64);
  const u = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
  return u;
}
const b64ToBlob = (b64, type) => new Blob([b64ToBytes(b64)], { type });
function downloadBlob(blob, name) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 2000);
}
async function exportBackup() {
  const data = { format: "ride-coach-backup", version: 1, exportedAt: new Date().toISOString(), teacher: S.teacherId, runs: S.runs };
  downloadBlob(new Blob([JSON.stringify(data)], { type: "application/json" }), `ride-coach-backup-${new Date().toISOString().slice(0, 10)}.json`);
  await setMeta("exportedAt", Date.now());
  $("backupMsg").textContent = `${S.runs.length} 件を書き出しました`;
  await backupStatus();
}
async function importBackup(file) {
  try {
    const data = JSON.parse(await file.text());
    if (data.format !== "ride-coach-backup" || !Array.isArray(data.runs)) throw new Error("ride-coach のバックアップではありません");
    const have = new Set(S.runs.map((r) => `${r.name}|${r.addedAt}`));
    let added = 0, teacherNew = null;
    for (const r of data.runs) {
      if (have.has(`${r.name}|${r.addedAt}`)) continue;
      const { id, ...rest } = r;
      const newId = await tx("runs", "readwrite", (s) => s.add(rest));
      if (id === data.teacher) teacherNew = newId;
      added++;
    }
    if (teacherNew && !S.teacherId) await setMeta("teacherId", teacherNew);
    await touch();
    await refreshRuns();
    $("backupMsg").textContent = `${added} 件を読み込みました（同じ走行は重ねません）`;
  } catch (e) { $("backupMsg").textContent = "読み込めませんでした: " + e.message; }
}

// ---------- shared file (Android "share" -> this app) ----------
async function takeShared() {
  if (!location.search.includes("shared=1")) return;
  history.replaceState(null, "", location.pathname);
  try {
    const cache = await caches.open("ride-coach-shared");
    const res = await cache.match("incoming");
    if (res) {
      const name = decodeURIComponent(res.headers.get("X-File-Name") || "shared.csv");
      const text = await res.text();
      await cache.delete("incoming");
      await addRun(name, text);
    }
  } catch (e) { alert("共有されたファイルを開けませんでした: " + e.message); }
}

// ---------- start ----------
async function boot() {
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js", { updateViaCache: "none" }).catch(() => {});
  $("buildInfo").textContent = `版: ${BUILD}`;
  try {
    S.vehicles = await fetchJson("vehicles/index.json");
    S.riders = await fetchJson("riders/index.json");
    S.teachers = await fetchJson("teachers/index.json").catch(() => []);
  } catch (e) { $("engineMsg").textContent = "車種の一覧を読めませんでした: " + e.message; }
  await refreshRuns();
  await persistStatus();
  $("fileInput").onchange = async (e) => { await handleFiles([...e.target.files]); e.target.value = ""; };
  $("vehicleSel").onchange = async () => { $("vehNote").textContent = ""; await renderRiders(""); await saveSettings(); };
  $("riderSel").onchange = saveSettings;
  $("lapSel").onchange = async () => { renderCmpOptions($("cmpSel").value); renderRunMsg(); await saveSettings(); };
  $("cmpSel").onchange = saveSettings;
  $("bestOnly").onchange = async () => { applyBestOnly($("bestOnly").checked); renderCmpOptions($("cmpSel").value); renderRunMsg(); await saveSettings(); };
  $("teacherVehicleSel").onchange = async () => { await saveTeacherVehicle(); await updateTeacherKappaNote(); await touch(); await backupStatus(); };
  $("runBtn").onclick = () => runAnalysis(false);
  $("pdfBtn").onclick = () => runAnalysis(true);
  $("exportBtn").onclick = exportBackup;
  $("importInput").onchange = async (e) => { if (e.target.files[0]) await importBackup(e.target.files[0]); e.target.value = ""; };
  $("copyBtn").onclick = async () => {
    const ta = $("summaryText");
    try { await navigator.clipboard.writeText(ta.value); $("copyMsg").textContent = "コピーしました"; }
    catch (e) { ta.select(); $("copyMsg").textContent = "選択しました。長押しでコピーしてください"; }
  };
  $("viewerClose").onclick = () => { $("viewer").style.display = "none"; };
  initEngine();
  await takeShared();
  if (!S.selId && S.runs.length) await selectRun(S.runs[S.runs.length - 1].id);
}
boot();
