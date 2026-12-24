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
const delRun = (id) => tx("runs", "readwrite", (s) => s.delete(id));
const updateRun = (id, patch) => tx("runs", "readwrite", (s) => {
  const g = s.get(id);
  g.onsuccess = () => { if (g.result) s.put({ ...g.result, ...patch }); };
});
async function getMeta(key, dflt = null) {
  const r = await tx("meta", "readonly", (s) => s.get(key));
  return r ? r.value : dflt;
}
const setMeta = (key, value) => tx("meta", "readwrite", (s) => s.put({ key, value }));
// "changedAt" moves when runs or settings are changed (not by an analysis); 「⋯」 is marked while it is newer than the last export.
const touch = () => setMeta("changedAt", Date.now());

// ---------- state ----------
const S = { runs: [], teachers: [], selId: null, info: null, vehicles: [], riders: [], vehCache: {}, ridCache: {}, py: null, ready: false, last: null,
  shown: null,      // the result on screen: { runId, key, mainNo, opts, csv, name }
  busy: false, drawing: null, error: "", engineFailed: false, openRow: null, jumpTo: null };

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
  } catch (e) {
    engineMsg("解析エンジンの読み込みに失敗しました: " + e.message + "（通信を確認して再読み込みしてください）", 0);
    $("engineBox").classList.add("banner", "err");
    S.engineFailed = true;
    update();
    return;
  }
  if (S.selId) await selectRun(S.selId);
  await fillRunMeta();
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
  const pending = S.runs.length > 0 && changed > exported;
  $("menuBtn").classList.toggle("dot", pending);
  $("menuBtn").setAttribute("aria-label", pending ? "バックアップ（書き出していない変更があります）" : "バックアップ");
  const text = !exported ? "まだ書き出していません"
    : `最後の書き出し: ${new Date(exported).toLocaleString("ja-JP")}` + (pending ? "。そのあとに変更があります" : "");
  for (const id of ["menuStatus", "backupState"]) { $(id).textContent = text; $(id).classList.toggle("warn", pending); }
}

// ---------- runs ----------
// the ride date and the number of the session, from the file name (2026-10-18_3_dlogLap.dat.csv, 20261018_...)
const RIDE_DATE = /(20\d\d)[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])(?:[-_](\d{1,3})(?!\d))?/;
// a run is called by its file name; the line under it says what is in it
function runLabel(r) {
  const meta = r.meta;
  return { title: r.name, sub: meta ? `${meta.laps}周　${meta.best ? `ベスト ${meta.best}` : "有効な周なし"}` : "" };
}
// the runs by circuit: the circuit ridden most recently first, the logs whose course is not known last
function runGroups() {
  const groups = new Map();
  for (const r of S.runs) {   // already newest first
    const key = (r.meta && r.meta.course) || "";
    if (!groups.has(key)) groups.set(key, { key, name: "", runs: [] });
    const g = groups.get(key);
    g.runs.push(r);
    if (key && r.meta.courseName) g.name = r.meta.courseName;
  }
  return [...groups.values()].sort((a, b) => !a.key - !b.key).map((g) => ({ ...g, name: g.name || g.key || "コース不明" }));
}
function sortKey(r) {
  const m = r.name.match(RIDE_DATE);
  if (m) return `${m[1]}${m[2]}${m[3]}${String(m[4] || 0).padStart(3, "0")}`;
  const d = new Date(r.addedAt);
  return `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, "0")}${String(d.getDate()).padStart(2, "0")}000`;
}
async function loadRuns() {
  S.runs = (await allRuns()).sort((a, b) => sortKey(b).localeCompare(sortKey(a)) || b.addedAt - a.addedAt);
}
const el = (tag, className, text) => {
  const e = document.createElement(tag);
  if (className) e.className = className;
  if (text != null) e.textContent = text;
  if (tag === "button") e.type = "button";
  return e;
};
function renderRunList() {
  const ul = $("runList");
  ul.innerHTML = "";
  // one circuit at a time: the one of the chosen run (or the one shown last, e.g. after a deletion)
  const groups = runGroups();
  const g = groups.find((x) => x.runs.some((r) => r.id === S.selId)) || groups.find((x) => x.key === S.course) || groups[0];
  $("courseBox").hidden = !g;
  if (g) {
    S.course = g.key;
    fillSelect($("courseSel"), groups.map((x) => [x.key, `${x.name}（${x.runs.length}本）`]), g.key);
    for (const r of g.runs) {
      const on = r.id === S.selId, open = r.id === S.openRow;
      const { title, sub } = runLabel(r);
      const li = el("li", on ? "sel" : "");
      const pick = el("button", "pickrun");
      pick.setAttribute("aria-pressed", String(on));
      const txt = el("span", "txt"), head = el("b", "", title);
      txt.append(head, el("small", "", sub));
      pick.append(el("span", "mark"), txt, el("em", "", on ? "選択中" : ""));
      pick.onclick = () => { if (r.id !== S.selId || (S.error && !S.info)) selectRun(r.id); };
      const more = el("button", "icon more", "⋯");
      more.setAttribute("aria-label", `${title} の操作`);
      more.setAttribute("aria-expanded", String(open));
      more.onclick = () => { S.openRow = open ? null : r.id; renderRunList(); };
      li.append(pick, more);
      if (open) {
        const box = el("div", "rowmenu");
        const del = el("button", "del danger", "削除");
        del.onclick = () => deleteRun(r);
        box.append(del);
        li.append(box);
      }
      ul.appendChild(li);
    }
  }
}
async function refreshRuns() {
  await loadRuns();
  renderRunList();
  if (cur() && S.info) renderCmpOptions();
  update();
  await backupStatus();
}
async function deleteRun(r) {
  if (!confirm(`「${r.name}」を削除しますか？（バックアップが無いと戻せません）`)) return;
  S.runs = S.runs.filter((x) => x.id !== r.id);
  if (S.shown && S.shown.runId === r.id) S.shown = null;
  await delRun(r.id);
  await dropResult(r.id);
  await tx("meta", "readwrite", (s) => s.delete(IDBKeyRange.bound(`voffset:${r.id}|`, `voffset:${r.id}|\uffff`)));
  if (S.selId === r.id) { S.selId = null; S.error = ""; }
  S.openRow = null;
  await touch();
  await refreshRuns();
}
// laps, best lap and course of each run, for the list (kept with the run; not a change to back up)
const metaOf = (info) => {
  const best = info.laps.find((l) => l.no === info.best_no);
  return { course: info.course, courseName: info.course_name, laps: info.laps.length, best: best ? best.text : null };
};
async function saveRunMeta(run, info) {
  run.meta = metaOf(info);
  await updateRun(run.id, { meta: run.meta });
  renderRunList();
  if (S.info) {   // another run of this course may have just become something to compare with
    renderCmpOptions();
    update();
  }
}
async function fillRunMeta() {
  for (const r of [...S.runs]) {
    if (r.meta && !(r.meta.course && !r.meta.courseName)) continue;   // or saved before groups had full names
    await tick();
    try { await saveRunMeta(r, py("webapi.inspect", r.csv)); } catch (e) { /* an unreadable log keeps its file name */ }
  }
}
// Before the compare list had it, one 教師データ was chosen for all runs: it becomes each run's default choice
// (used where it is in that run's list, i.e. the same course), and the old setting goes, in one transaction.
async function moveTeacherChoice() {
  const d = await db();
  await new Promise((resolve, reject) => {
    const t = d.transaction(["runs", "meta"], "readwrite");
    const runs = t.objectStore("runs"), meta = t.objectStore("meta");
    const got = meta.get("teacherId");
    got.onsuccess = () => {
      const old = got.result && got.result.value;
      if (old == null) return;
      const ref = typeof old === "number" ? `run:${old}` : old;
      runs.getAll().onsuccess = (e) => {
        for (const r of e.target.result) {
          if (ref === `run:${r.id}` || r.settings.cmp != null || r.settings.cmpLap != null) continue;
          runs.put({ ...r, settings: { ...r.settings, teacher: ref } });
        }
        meta.delete("teacherId");
      };
    };
    t.oncomplete = resolve;
    t.onerror = t.onabort = () => reject(t.error);
  });
}
async function addRun(name, csv) {
  if (!csv || csv.split("\n").length < 5) throw new Error("CSV として読めませんでした");
  const same = S.runs.find((r) => r.csv === csv);   // the same log twice stays one run
  if (same) {
    $("addMsg").textContent = `${name} は追加済みの走行と同じです（その走行を選びました）`;
    await selectRun(same.id);
    return;
  }
  $("addMsg").textContent = "";
  const run = { name, addedAt: Date.now(), csv, settings: {} };
  const id = await tx("runs", "readwrite", (s) => s.add(run));
  await touch();
  await askPersist();
  S.selId = null;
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
  if (id !== S.selId) { S.error = ""; showCondEdit(false); }
  S.selId = id;
  S.info = null;
  setMeta("lastSel", id).catch(() => {});   // the video page starts with it
  renderRunList();
  $("settingsBox").hidden = false;
  update();
  const run = cur();
  if (!run) return;
  if (!S.vehicles.length) return;
  await restoreResult(id);
  if (S.selId !== id) return;
  const st = run.settings;
  // only YZ250F and WR250X for the analysed run; a teacher-only vehicle (the built-in teachers' bikes) saved
  // on an older run shows the default instead, and is replaced when the run is analysed or its settings change.
  // A run with no vehicle yet takes the one used last.
  const own = analysisVehicles();
  const sv = vehicleId(st.vehicle);
  const veh = [sv, vehicleId(await lastVehicle())].find((x) => own.some((v) => v.id === x)) || own[0].id;
  fillSelect($("vehicleSel"), own.map((v) => [v.id, v.name]), veh);
  const old = sv && !own.some((v) => v.id === sv) ? S.vehicles.find((v) => v.id === sv) : null;
  $("vehNote").textContent = old ? `保存されていた車種 ${old.name} は解析する走行には選べないため、${$("vehicleSel").selectedOptions[0].textContent} にしています` : "";
  if (old) showCondEdit(true);
  await renderRiders(st.rider || "");
  if (S.selId !== id) return;   // another run was tapped meanwhile
  if (S.ready) {
    update();
    await tick();
    if (S.selId !== id) return;
    let info;
    try { info = py("webapi.inspect", run.csv); } catch (e) { S.error = `このCSVを読めませんでした: ${errText(e)}。別の走行を選ぶか、CSV を確かめて追加し直してください。`; renderLapOptions(); update(); return; }
    S.info = info;
    await saveRunMeta(run, info);
    if (S.selId !== id) return;
  }
  renderLapOptions();
  renderInfoNote();
  renderTeacherVehicle();
  await updateKappaNote();
  await updateTeacherKappaNote();
  update();
}
async function lastVehicle() {
  const v = await getMeta("lastVehicle");
  if (v) return v;
  const r = S.runs.filter((x) => x.settings.vehicle).sort((a, b) => b.addedAt - a.addedAt)[0];
  return r ? r.settings.vehicle : "";
}
function showCondEdit(on) {
  $("condEdit").hidden = !on;
  $("condBtn").setAttribute("aria-expanded", String(on));
  $("condBtn").textContent = on ? "閉じる" : "変更";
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
  // {group, items} puts its items under a heading
  const add = (to, [v, t, off]) => {
    const o = document.createElement("option");
    o.value = v; o.textContent = t; o.disabled = !!off;
    to.appendChild(o);
  };
  for (const it of items) {
    if (Array.isArray(it)) { add(sel, it); continue; }
    const g = document.createElement("optgroup");
    g.label = it.group;
    it.items.forEach((x) => add(g, x));
    sel.appendChild(g);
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
// run.settings.lap: the lap to analyse (null = the best lap). run.settings.cmp: what to compare it with: ""
// automatic (the fastest other lap), a lap number, "run:<id>" (that run's best lap, same course), "builtin:<id>"
// (a teacher lap of this course) or "none". It is written only when chosen on screen. Older records: cmpLap (a lap
// number or "none") and teacher (the 教師データ chosen before this list had it).
const cmpOf = (run) => String((run && (run.settings.cmp ?? run.settings.cmpLap ?? run.settings.teacher)) ?? "");
const courseOf = (run) => (run && run.meta && run.meta.course) || "";
// what can be compared with besides this run's own laps: only rides and teacher laps of the same course
const otherRuns = (run) => S.runs.filter((r) => r.id !== run.id && r.meta && r.meta.best && courseOf(r) === courseOf(run));
const courseTeachers = (run) => (courseOf(run) ? S.teachers.filter((b) => b.course === courseOf(run)) : []);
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
  renderCmpOptions();
}
// 「ベストラップ」 ticked: the analysed lap is the best lap, and the lap list is greyed out
function applyBestOnly(on) {
  $("bestOnly").checked = on;
  if (on) $("lapSel").value = "";
  $("lapSel").disabled = on;
}
// the compare list follows the analysed lap: that lap itself is not offered, and "automatic" says what it will be.
// A saved choice that is not in the list (yet) shows as automatic and stays saved.
function renderCmpOptions() {
  const run = cur();
  if (!run) return;
  const laps = S.info && S.info.best_no != null ? S.info.laps : [];
  const main = mainLapNo();
  const other = otherLap();
  const auto = other ? `${main === S.info.best_no ? "2番目に速い周" : "最速の周"}（周 ${other.no}　${other.text}）` : "比較できる周がありません";
  // other rides and teacher laps first: under this run's many laps they were not found
  const others = [...otherRuns(run).map((r) => [`run:${r.id}`, `別の走行 ${r.name} のベスト ${r.meta.best}`]),
    ...courseTeachers(run).map((b) => [`builtin:${b.id}`, `お手本 ${b.name}`])];
  fillSelect($("cmpSel"), [["", `自動: ${auto}`], ["none", "比較しない"],
    ...(others.length ? [{ group: "教師データ（同じコースの別の走行）", items: others }] : []),
    { group: "この走行の周", items: laps.filter((l) => l.no !== main).map((l) => [String(l.no), lapItem(l)]) }], cmpOf(run));
  renderTeacherVehicle();   // the box below follows the list: the result's key reads both
  updateTeacherKappaNote();
}
function renderInfoNote() {
  $("infoNote").textContent = S.info ? `${S.info.rows} 点 / ${S.info.laps.length} 周${S.info.has_rpm ? " / 回転数あり" : ""}` : "";
}
// the fastest valid lap other than the analysed one: what "automatic" compares with when there is no teacher
function otherLap() {
  const laps = S.info && S.info.best_no != null ? S.info.laps : [];
  const main = mainLapNo();
  return laps.filter((l) => l.valid && l.no !== main).sort((a, b) => a.time - b.time)[0];
}
// the conditions in a few lines (the choices themselves open with 「変更」)
function renderSummary() {
  const dl = $("condSummary");
  dl.innerHTML = "";
  if (!cur()) return;
  const row = (k, v) => dl.append(el("dt", "", k), el("dd", "", v));
  const lapText = (no) => {
    const l = S.info.laps.find((x) => x.no === no);
    return l ? `周 ${l.no}　${l.text}` : `周 ${no}`;
  };
  const wait = S.error ? "読めませんでした" : S.ready ? "周を調べています…" : "解析エンジンの準備中";
  const main = S.info ? mainLapNo() : null;
  row("解析する周", !S.info ? wait : main == null ? "有効な周が見つかりません" : lapText(main) + (main === S.info.best_no ? "（ベスト）" : ""));
  if (S.info && main != null) {
    const c = compareTarget(), other = otherLap();
    row("比べる相手", c.kind === "none" ? "比べない" : c.kind === "lap" ? lapText(c.no)
      : c.kind === "builtin" ? `お手本 ${c.b.name}` : c.kind === "teacher" ? `別の走行 ${runLabel(c.t).title} のベスト`
      : other ? `${lapText(other.no)}（${main === S.info.best_no ? "2番目に速い周" : "最速の周"}）` : "比べられる周がありません");
  }
  const opt = (id) => ($(id).selectedOptions[0] ? $(id).selectedOptions[0].textContent : "");
  row("車種", opt("vehicleSel"));
  if ($("riderSel").value) row("ライダー", opt("riderSel"));
}
// what the analysed lap is compared with, as the list shows it. "teacher" = another run's best lap (the report
// calls the compared lap of another log the teacher), "builtin" = a teacher lap that comes with the page
function compareTarget() {
  const picked = S.info ? $("cmpSel").value : "";
  if (picked === "none") return { kind: "none" };
  if (picked.startsWith("run:")) {
    const t = S.runs.find((r) => `run:${r.id}` === picked);
    return t ? { kind: "teacher", t } : { kind: "auto" };
  }
  if (picked.startsWith("builtin:")) {
    const b = S.teachers.find((x) => `builtin:${x.id}` === picked);
    return b ? { kind: "builtin", b } : { kind: "auto" };
  }
  return picked !== "" ? { kind: "lap", no: Number(picked) } : { kind: "auto" };
}
// the other run's vehicle is kept on that run itself (its settings.vehicle), so it follows the run to every
// analysis it is compared with, and is the same choice as when that run is analysed on its own.
// A built-in teacher (teachers/) comes with its own vehicle, which cannot be changed.
function renderTeacherVehicle() {
  const c = compareTarget();
  const on = S.vehicles.length > 0 && (c.kind === "teacher" || c.kind === "builtin");
  $("teacherVehBox").hidden = !on;
  if (!on) return;
  fillSelect($("teacherVehicleSel"), S.vehicles.map((v) => [v.id, v.name]), c.kind === "builtin" ? c.b.vehicle : vehicleId(c.t.settings.vehicle) || $("vehicleSel").value);
  $("teacherVehicleSel").disabled = c.kind === "builtin";
}
async function teacherRider(t, veh) {
  // the teacher run's own rider setting, only when it was made for this vehicle
  const rid = t.settings.rider;
  const r = rid ? S.riders.find((x) => x.id === rid) : null;
  return r && (!r.vehicle || r.vehicle === veh) ? await riderData(rid) : null;
}
async function updateTeacherKappaNote() {
  if ($("teacherVehBox").hidden) return;
  const c = compareTarget();
  if (c.kind === "builtin") {
    const b = c.b;
    let v;
    try { v = await vehicleData(b.vehicle); } catch (e) { $("teacherKappaNote").textContent = ""; return; }
    const lack = [b.no_throttle && "アクセル開度", b.no_lat_g && "横G"].filter(Boolean);
    $("teacherKappaNote").textContent = `お手本の車種（変えられません）。お手本の κ = ${v.lean_kappa}（車種の初期値）`
      + (lack.length ? `。${b.name} は車載動画の音から作ったデータで、${lack.join("・")}はありません` : "");
    return;
  }
  if (c.kind !== "teacher") return;
  const t = c.t;
  const veh = $("teacherVehicleSel").value;
  let v, r;
  try { v = await vehicleData(veh); r = await teacherRider(t, veh); } catch (e) { $("teacherKappaNote").textContent = ""; return; }
  const own = r && r.lean_kappa != null;
  $("teacherKappaNote").textContent = `比べる走行の κ = ${own ? r.lean_kappa : v.lean_kappa}（${own ? "ライダー設定" : "車種の初期値"}）`;
}
async function saveTeacherVehicle() {
  const c = compareTarget();
  if (c.kind !== "teacher" || $("teacherVehBox").hidden) return;
  const t = c.t;
  const veh = $("teacherVehicleSel").value;
  if (t.settings.vehicle !== veh) {
    t.settings = { ...t.settings, vehicle: veh };
    await updateRun(t.id, { settings: t.settings });
  }
}
async function updateKappaNote() {
  const veh = $("vehicleSel").value;
  if (!veh) return;
  const rid = $("riderSel").value;
  let v, r;
  try { v = await vehicleData(veh); r = rid ? await riderData(rid) : null; } catch (e) { $("kappaNote").textContent = ""; return; }
  const k = r && r.lean_kappa != null ? r.lean_kappa : v.lean_kappa;
  $("kappaNote").textContent = `κ = ${k}（${r && r.lean_kappa != null ? "ライダー設定" : "車種の初期値"}）`;
}
// byUser: a choice was changed on screen (marks the backup as out of date); an analysis only stores what it used
async function saveSettings(byUser) {
  const run = cur();
  if (!run) return;
  run.settings = {
    ...run.settings,   // the compare choice is written by its own list only
    vehicle: $("vehicleSel").value,
    rider: $("riderSel").value,
    // the lap lists are filled only once the log has been read: keep what was saved until then
    bestOnly: $("bestOnly").checked,
    lap: S.info ? pickedLap() : run.settings.lap ?? null,
  };
  await updateRun(run.id, { settings: run.settings });
  if (run.settings.vehicle) await setMeta("lastVehicle", run.settings.vehicle);
  renderTeacherVehicle();
  await saveTeacherVehicle();
  if (byUser) { if (S.info) S.error = ""; await touch(); }
  await backupStatus();
  await updateKappaNote();
  await updateTeacherKappaNote();
  update();
}

// ---------- what the screen shows now: conditions, the result (and whether it is out of date), the run button ----------
// everything that changes the result; compared with the same of the result on screen
function resultKey() {
  const run = cur();
  if (!run || !S.info) return null;
  const c = compareTarget();
  return JSON.stringify([run.id, mainLapNo(), $("vehicleSel").value, $("riderSel").value, c.kind,
    c.kind === "lap" ? c.no : c.kind === "builtin" ? c.b.id
      : c.kind === "teacher" ? [c.t.id, $("teacherVehicleSel").value, c.t.settings.rider || ""] : null]);
}
function update() {
  const run = cur();
  const mine = !!(S.shown && run && S.shown.runId === run.id);
  $("settingsBox").hidden = !run;
  $("resultBox").hidden = !mine;
  $("textBox").hidden = !mine;
  const key = mine ? resultKey() : null;
  const partial = mine && !!S.shown.partial && !S.busy;
  const stale = partial || (key != null && key !== S.shown.key);
  const unchecked = mine && !S.info && !S.ready && !stale;   // a kept result, before it can be compared with the conditions
  $("pages").classList.toggle("stale", stale);
  $("summaryText").classList.toggle("stale", stale);
  $("staleBar").hidden = !stale && !unchecked;
  $("staleBtn").hidden = !stale;
  if (unchecked) $("staleText").textContent = "前回の結果です（今の条件と同じかは、解析の準備ができてから確かめます）。";
  let action = "解析する";
  if (stale) {
    const now = mainLapNo();
    const otherLapNow = S.shown.mainNo != null && now !== S.shown.mainNo;
    $("staleText").textContent = partial ? "下は途中までの結果です。" : otherLapNow ? `下は周 ${S.shown.mainNo} の結果です。` : "下は条件を変える前の結果です。";
    action = otherLapNow ? `周 ${now} で作り直す` : "この条件で作り直す";
    $("staleBtn").textContent = action;
  }
  renderSummary();
  $("pdfBtn").disabled = S.busy || !S.ready;
  if (mine) measure();
  // the run button is there only while there is something to run
  const bar = $("runBar");
  bar.hidden = !run || (mine && !stale && !S.error && !S.busy);
  $("runBtn").textContent = action;
  $("runBtn").disabled = $("staleBtn").disabled = S.busy || !S.ready || !S.info;
  $("runErr").hidden = !S.error;
  $("runErr").textContent = S.error;
  $("resultBox").dataset.drawing = S.drawing ? "1" : "";
  $("runMsg").textContent = S.drawing ? `コーナーのページを作っています…（${S.drawing.pages.length - S.drawing.first_corner}/${S.drawing.corners.length}）`
    : S.busy ? "解析しています…（数秒〜十数秒）"
    : S.engineFailed ? "解析エンジンを読み込めませんでした（上の表示を確認してください）"
    : !S.ready ? "解析エンジンの準備が終わるまでお待ちください…"
    : !S.info && !S.error ? "周を調べています…" : "";
  const h = bar.hidden ? 0 : bar.offsetHeight;
  document.body.style.paddingBottom = h ? `${h}px` : "";
  document.documentElement.style.setProperty("--runbar", `${h}px`);
}
const errText = (e) => String(e.message).split("\n").filter(Boolean).slice(-1)[0].replace(/^\w+Error: /, "");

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
async function runAnalysis() {
  const run = cur();
  if (!run || !S.ready || !S.info || S.busy) return;
  S.busy = true;
  S.error = "";
  update();
  try {
    // what is analysed, taken before the first wait: a choice changed meanwhile then marks the result as old
    const c = compareTarget(), key = resultKey(), mainNo = mainLapNo(), picked = pickedLap(), aerial = S.info.aerial;
    const st = { vehicle: $("vehicleSel").value, rider: $("riderSel").value };
    const teacherVeh = $("teacherVehicleSel").value;
    await saveSettings(false);
    await ensureAerial(aerial);
    const opts = { lang: "ja", vehicle: await vehicleData(st.vehicle), rider: st.rider ? await riderData(st.rider) : null, main_no: picked, compare: c.kind === "lap" ? { kind: "lap", no: c.no } : { kind: c.kind === "builtin" ? "teacher" : c.kind }, image_format: "svg" };
    if (c.kind === "teacher") {
      const t = c.t;
      const tv = teacherVeh || vehicleId(t.settings.vehicle) || st.vehicle;
      opts.teacher = { csv: t.csv, label: t.name.replace(/\.[^.]+$/, ""), vehicle: await vehicleData(tv), rider: await teacherRider(t, tv) };
    } else if (c.kind === "builtin") {
      const b = c.b;
      const res = await fetch(v(`teachers/${b.id}.csv`));
      if (!res.ok) throw new Error("組み込みの教師データを読めませんでした");
      opts.teacher = { csv: await res.text(), label: b.name, vehicle: await vehicleData(b.vehicle), rider: null,
                       no_throttle: !!b.no_throttle, no_lat_g: !!b.no_lat_g };
    }
    await tick();
    if (S.selId !== run.id) return;   // another run was chosen meanwhile
    S.py.globals.set("_opts", JSON.stringify(opts));
    S.py.globals.set("_csv", run.csv);
    // the first pages now, the corner pages one at a time: the screen can be read while they are drawn
    const res = JSON.parse(S.py.runPython("webapi.analyze_begin(_csv, _opts)"));
    res.first_corner = res.total - res.corners.length;
    if (res.scrub) res.scrub.corners = res.corners.length > 0;
    S.last = res;
    // "partial" until every page is there: a result cut short is offered to be made again
    const shown = S.shown = { runId: run.id, key, mainNo, opts, csv: run.csv, name: run.name, partial: true };
    if (window.rideCoachCount) window.rideCoachCount("analysis-run");   // 回数だけ（中身なし）。web/analytics.js
    showResult(res);
    showMetrics();
    S.drawing = res;
    update();
    if (!$("resultBox").hidden) $("resultBox").scrollIntoView({ behavior: "smooth" });
    while (res.pages.length < res.total) {
      await tick();
      if (S.shown !== shown) return;   // the run was deleted meanwhile
      const step = JSON.parse(S.py.runPython("webapi.analyze_next()"));
      if (step.done) break;
      res.pages.push(step.page);
      res.views.push(step.view);
      if (res.scrub) res.scrub.pages.push(step.boxes);
      addPage(res, res.pages.length - 1);
      update();
    }
    if (res.pages.length < res.total) throw new Error("ページが足りません");
    shown.partial = false;
    await keepResult(res, shown);
  } catch (e) {
    const why = errText(e);   // the report's own messages already say what to do
    const what = S.drawing ? "残りのページを作れませんでした" : "解析に失敗しました";
    if (S.selId === run.id) S.error = `${what}: ${why}` + (why.endsWith("ください") ? "" : "。「変更」で条件を直すか、別の走行を選んで、もう一度押してください。");
  } finally {
    // Python may be dead by now (out of memory): the screen is freed all the same
    try { if (S.ready) S.py.runPython("webapi.analyze_end()"); } catch (e) { /* nothing to tidy then */ }
    S.drawing = null;
    S.busy = false;
    update();
    if (S.selId && S.selId !== run.id) restoreResult(S.selId);   // chosen while this one was being analysed
  }
}
// only the PDF, from the same log and conditions as the result on screen (the screen stays as it is)
let copyTimer = 0;
function endCopyNote() {
  clearTimeout(copyTimer);
  $("copyTop").textContent = "コピー";
  $("resultMsg").textContent = "";
}
async function makePdf() {
  const shown = S.shown;
  if (!shown || S.busy || !S.ready) return;
  const btn = $("pdfBtn");
  const say = (text, bad) => { $("resultMsg").textContent = text; $("resultMsg").classList.toggle("bad", !!bad); measure(); };
  S.busy = true;
  btn.disabled = true;
  endCopyNote();
  say("PDF を作っています…（数秒）");
  await tick();
  try {
    const res = py("webapi.report_pdf", shown.csv, JSON.stringify(shown.opts));
    downloadBlob(b64ToBlob(res.pdf, "application/pdf"), `${shown.name.replace(/\.[^.]+$/, "")}_report.pdf`);
    say("PDF を作りました");
  } catch (e) {
    say(`PDF を作れませんでした: ${errText(e)}`, true);
  } finally {
    S.busy = false;
    btn.disabled = false;
    update();
  }
}
async function copySummary(say) {
  const ta = $("summaryText");
  try { await navigator.clipboard.writeText(ta.value); say(true); }
  catch (e) { ta.scrollIntoView({ block: "center" }); ta.select(); say(false); }
}
// corner numbers at the top of the result: the corner pages are the last pages, in the order of the labels
function buildNav(res) {
  const nav = $("resultNav");
  nav.querySelectorAll(".chip").forEach((b) => b.remove());
  const corners = res.corners || [];
  for (const [text, i] of [["概要", 0], ...corners.map((label, k) => [label, res.first_corner + k])]) {
    const b = el("button", "chip", text);
    b.setAttribute("aria-label", i === 0 ? "概要のページへ" : `コーナー ${text} のページへ`);
    b.dataset.page = i;
    b.disabled = i >= res.pages.length;
    b.onclick = () => (!S.busy && RideCorner.has(res, i) ? openCorner(i) : $("pages").children[i].scrollIntoView({ behavior: "smooth", block: "start" }));
    nav.insertBefore(b, $("copyTop"));
  }
}
// the seek bar sticks under the corner numbers, and a jump lands below both
function measure() {
  if ($("resultBox").hidden) return;
  const head = $("resultHead");
  const h = getComputedStyle(head).position === "sticky" ? head.offsetHeight : 0;
  const bar = $("scrubHost").querySelector(".scrubbar");
  $("resultBox").style.setProperty("--navh", `${h}px`);
  $("resultBox").style.setProperty("--jump", `${h + (bar ? bar.offsetHeight : 0) + 8}px`);
}
// ---------- the last result of each run, kept on this device (not in backups) ----------
// meta "result:<run id>" = what is on screen for it; "resultIndex" = the ids, newest first. Only results made by
// this build are used: pages and scrub data belong to the code that made them.
const KEEP_RESULTS = 10;
async function editResults(change) {   // change(index, meta store) -> new index, all in one transaction
  const d = await db();
  return new Promise((resolve, reject) => {
    const t = d.transaction("meta", "readwrite"), meta = t.objectStore("meta");
    const got = meta.get("resultIndex");
    got.onsuccess = () => meta.put({ key: "resultIndex", value: change((got.result && got.result.value) || [], meta) });
    t.oncomplete = resolve;
    t.onerror = t.onabort = () => reject(t.error);
  });
}
const dropResult = (id) => editResults((index, meta) => { meta.delete(`result:${id}`); return index.filter((x) => x !== id); });
async function keepResult(res, shown) {
  if (!S.runs.some((r) => r.id === shown.runId)) return;
  const { csv, ...rest } = shown;   // the log itself is already stored with the run
  const value = { build: BUILD, res: { ...res, pdf: null }, shown: rest };
  const put = (keep) => editResults((index, meta) => {
    const next = [shown.runId, ...index.filter((x) => x !== shown.runId)];
    for (const old of next.slice(keep)) meta.delete(`result:${old}`);
    meta.put({ key: `result:${shown.runId}`, value });
    return next.slice(0, keep);
  });
  // no room: try once more keeping only this one; then go without (the result is on screen either way)
  try { await put(KEEP_RESULTS); } catch (e) { try { await put(1); } catch (e2) { /* not kept */ } }
}
async function dropOldResults() {
  for (const id of await getMeta("resultIndex", [])) {
    const saved = await getMeta(`result:${id}`);
    if (!saved || saved.build !== BUILD) await dropResult(id);
  }
}
// put the kept result of this run back on screen (works before the engine is ready; only the PDF needs it)
async function restoreResult(id) {
  if (S.busy || (S.shown && S.shown.runId === id)) return;
  let saved;
  try { saved = await getMeta(`result:${id}`); } catch (e) { return; }
  const run = cur();
  if (!saved || saved.build !== BUILD || S.busy || S.selId !== id || !run || (S.shown && S.shown.runId === id)) return;
  S.last = saved.res;
  S.shown = { ...saved.shown, csv: run.csv };
  update();   // the box is visible while the pages go in
  showResult(saved.res);
  update();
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
  res.pages.forEach((b64, i) => addPage(res, i));
  buildNav(res);
  $("resultMsg").textContent = "";
  $("summaryText").value = res.text;
  $("copyMsg").textContent = "";
}
function addPage(res, i) {
  const box = $("pages"), b64 = res.pages[i];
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
  page.onclick = () => (RideCorner.has(res, i) ? openCorner(i) : openViewer(page));
  box.appendChild(page);
  const chip = $("resultNav").querySelector(`.chip[data-page="${i}"]`);
  if (chip) chip.disabled = false;
}
function openViewer(page) {
  // a new analysis replaces the data under an open screen (while pages are only being added, looking is fine)
  if ((S.busy && !S.drawing) || leaving) return;
  const box = $("viewerBody");
  const copy = page.firstChild.cloneNode(true);
  copy.querySelectorAll(".scrub-layer").forEach((g) => g.remove());   // the copy gets its own layer, kept in step by RideScrub
  box.replaceChildren(copy);
  const bar = $("viewerBar");
  bar.replaceChildren();
  // the time layer only when it is visible: from the corner screen the bar keeps to that corner's stretch
  if (RideScrub.active()) {
    RideScrub.attachPage(copy, Number(page.dataset.idx));
    bar.appendChild(RideScrub.makeBar());
  }
  $("viewer").style.display = "block";
  history.pushState({ rc: "viewer" }, "");
  document.body.classList.add("layered");
  RideScrub.setT(RideScrub.active() ? RideScrub.time() : 0);
}
// the corner screen and the enlarged page are "one level down": the phone's back closes them instead of leaving the page
function openCorner(i) {
  if (S.busy || leaving) return;
  const sheets = [...$("pages").children].map((p) => p.querySelector("svg"));
  if (!RideCorner.isOpen()) history.pushState({ rc: "corner" }, "");
  RideCorner.open({ result: S.last, sheets, page: i, stale: !$("staleBar").hidden,
    toOverview: () => { S.jumpTo = 0; goBack(); } });
  document.body.style.overflow = "hidden";
  document.body.classList.add("layered");
}
// one step back at a time: a second tap before the popstate would leave the page
let leaving = false;
function goBack() {
  if (leaving) return;
  leaving = true;
  history.back();
}
function onBack() {
  leaving = false;
  const where = history.state && history.state.rc;
  // an entry with nothing open on it (forward, or after a reload): step back so history and screen agree
  if ((where === "viewer" && $("viewer").style.display !== "block") || (where === "corner" && !RideCorner.isOpen())) return goBack();
  if (where !== "viewer" && $("viewer").style.display === "block") {
    $("viewer").style.display = "none";
    $("viewerBody").replaceChildren();
    $("viewerBar").replaceChildren();
    if (where === "corner") RideCorner.resume();
    else document.body.classList.remove("layered");
  }
  if (where !== "viewer" && where !== "corner") {
    RideCorner.close();
    document.body.style.overflow = "";
    document.body.classList.remove("layered");
    if (S.jumpTo != null) { const p = $("pages").children[S.jumpTo]; S.jumpTo = null; if (p) p.scrollIntoView({ block: "start" }); }
  }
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
  setTimeout(() => a.remove(), 2000);
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);   // iOS asks before saving
}
async function exportBackup() {
  const data = { format: "ride-coach-backup", version: 1, exportedAt: new Date().toISOString(), runs: S.runs };
  downloadBlob(new Blob([JSON.stringify(data)], { type: "application/json" }), `ride-coach-backup-${new Date().toISOString().slice(0, 10)}.json`);
  await setMeta("exportedAt", Date.now());
  $("backupMsg").className = "dim";
  $("backupMsg").textContent = `${S.runs.length} 件を書き出しました`;
  await backupStatus();
}
async function importBackup(file) {
  try {
    const data = JSON.parse(await file.text());
    if (data.format !== "ride-coach-backup" || !Array.isArray(data.runs)) throw new Error("ride-coach のバックアップではありません");
    const have = new Map(S.runs.map((r) => [r.csv, r.id]));   // one log = one run
    const ids = new Map(), fresh = [];   // id in the file -> id here; what was added
    for (const r of data.runs) {
      const { id, ...rest } = r;
      let here = have.get(r.csv);
      if (here == null) {
        // references to other runs go in only once their ids here are known (below)
        const { cmp, teacher, ...plain } = r.settings || {};
        here = await tx("runs", "readwrite", (s) => s.add({ ...rest, settings: plain }));
        have.set(r.csv, here);
        fresh.push([here, r.settings || {}]);
      }
      ids.set(id, here);
    }
    const ref = (x) => (typeof x === "string" && x.startsWith("run:") ? (ids.has(Number(x.slice(4))) ? `run:${ids.get(Number(x.slice(4)))}` : "") : x);
    // a backup from before the compare list had the teacher: its choice goes to the runs added now only
    const old = typeof data.teacher === "number" ? ref(`run:${data.teacher}`) : data.teacher;
    for (const [here, st] of fresh) {
      const settings = { ...st };
      if (settings.cmp != null) settings.cmp = ref(settings.cmp);
      if (settings.teacher != null) settings.teacher = ref(settings.teacher);
      if (old && old !== `run:${here}` && settings.cmp == null && settings.cmpLap == null) settings.teacher = old;
      await updateRun(here, { settings });
    }
    const added = fresh.length;
    if (added) await touch();
    await refreshRuns();
    $("backupMsg").className = "dim";
    $("backupMsg").textContent = `${added} 件を読み込みました（同じ走行は重ねません）`;
    if (S.ready) await fillRunMeta();
  } catch (e) {
    $("backupMsg").className = "banner err"; $("backupMsg").textContent = "読み込めませんでした: " + e.message;
    await refreshRuns();   // some may have been added before it stopped
  }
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

// ---------- PC: keys and dropped files ----------
const viewerOpen = () => $("viewer").style.display === "block";
let byTab = false;   // the focus was moved with the Tab key, not by a click
function onKey(e) {
  if (e.key === "Tab") byTab = true;
  if (e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey) return;
  const layer = viewerOpen() ? $("viewer") : RideCorner.isOpen() ? $("corner") : null;
  if (e.key === "Escape") {
    if (!$("menu").hidden) { $("menu").hidden = true; $("menuBtn").setAttribute("aria-expanded", "false"); } else if (layer) goBack();
    return;
  }
  const step = { ArrowLeft: -0.1, ArrowRight: 0.1 }[e.key];
  if ((!step && e.key !== " ") || !RideScrub.active() || (!layer && $("resultBox").hidden)) return;
  const at = e.target.closest ? e.target : document.body;
  if (at.closest("select, textarea, input:not([type=range])")) return;   // these use the keys themselves
  if (e.key === " ") {
    // a button reached with the Tab key is pressed as usual; one that was only clicked before is not pressed again
    const button = at.closest("button, a, summary");
    if (button && byTab && (!layer || layer.contains(button))) return;
    if (button) button.blur();
    if (!e.repeat) RideScrub.toggle();
  } else RideScrub.nudge(step, viewerOpen());
  e.preventDefault();
}
function hookDrop() {
  const files = (e) => e.dataTransfer && [...e.dataTransfer.types].includes("Files");
  let off = 0;
  const mark = (on) => { clearTimeout(off); document.body.classList.toggle("dropping", on); };
  document.addEventListener("dragover", (e) => {
    if (!files(e)) return;
    e.preventDefault();   // otherwise the browser leaves the page for the file
    const free = !document.body.classList.contains("layered");
    e.dataTransfer.dropEffect = free ? "copy" : "none";
    mark(free);
  });
  document.addEventListener("dragleave", () => { clearTimeout(off); off = setTimeout(() => mark(false), 150); });
  document.addEventListener("drop", async (e) => {
    if (!files(e)) return;
    e.preventDefault();
    mark(false);
    if (document.body.classList.contains("layered")) return;
    // the file dialog filters by type, a drop does not: look at the name and size before reading (a video is several GB)
    const all = [...e.dataTransfer.files], good = all.filter((f) => /\.(csv|txt)$/i.test(f.name) && f.size < 100e6);
    await handleFiles(good);
    const bad = all.filter((f) => !good.includes(f)).map((f) => f.name);
    if (bad.length) $("addMsg").textContent = `CSV ではないか大きすぎるため追加していません: ${bad.join("、")}${bad.some((n) => /\.json$/i.test(n)) ? "（バックアップは「バックアップ」の「読み込む」から選んでください）" : ""}`;
  });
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
  try { await moveTeacherChoice(); } catch (e) { /* tried again at the next start */ }
  try { await dropOldResults(); } catch (e) { /* tried again at the next start */ }
  await refreshRuns();
  await persistStatus();
  $("addBtn").onclick = () => $("fileInput").click();
  $("fileInput").onchange = async (e) => { await handleFiles([...e.target.files]); e.target.value = ""; };
  const showMenu = (on) => { $("menu").hidden = !on; $("menuBtn").setAttribute("aria-expanded", String(on)); };
  $("menuBtn").onclick = () => showMenu($("menu").hidden);
  document.addEventListener("click", (e) => { if (!$("menu").hidden && !e.target.closest("#menu, #menuBtn")) showMenu(false); });
  $("menuExport").onclick = async () => { showMenu(false); await exportBackup(); };
  $("menuBackup").onclick = () => { showMenu(false); $("backupBox").scrollIntoView({ behavior: "smooth" }); };
  // choosing a circuit chooses its newest run, so the list and the conditions always belong together
  $("courseSel").onchange = () => {
    const g = runGroups().find((x) => x.key === $("courseSel").value);
    if (g) selectRun(g.runs[0].id);
  };
  $("condBtn").onclick = () => { showCondEdit($("condEdit").hidden); update(); };
  $("vehicleSel").onchange = async () => { $("vehNote").textContent = ""; await renderRiders(""); await saveSettings(true); };
  $("riderSel").onchange = () => saveSettings(true);
  $("lapSel").onchange = async () => { renderCmpOptions(); await saveSettings(true); };
  $("cmpSel").onchange = async () => {
    const run = cur();
    if (run) run.settings = { ...run.settings, cmp: $("cmpSel").value };
    await saveSettings(true);
  };
  $("bestOnly").onchange = async () => { applyBestOnly($("bestOnly").checked); renderCmpOptions(); await saveSettings(true); };
  $("teacherVehicleSel").onchange = async () => { await saveTeacherVehicle(); await updateTeacherKappaNote(); await touch(); await backupStatus(); update(); };
  $("runBtn").onclick = runAnalysis;
  $("staleBtn").onclick = runAnalysis;
  $("pdfBtn").onclick = makePdf;
  $("exportBtn").onclick = exportBackup;
  $("importInput").onchange = async (e) => { if (e.target.files[0]) await importBackup(e.target.files[0]); e.target.value = ""; };
  $("copyBtn").onclick = () => copySummary((ok) => { $("copyMsg").textContent = ok ? "コピーしました" : "選択しました。長押しでコピーしてください"; });
  $("copyTop").onclick = () => copySummary((ok) => {
    const b = $("copyTop");
    b.textContent = ok ? "済" : "コピー";
    $("resultMsg").classList.remove("bad");
    $("resultMsg").textContent = ok ? "テキストをコピーしました" : "下の欄を選びました。長押しでコピーしてください";
    measure();
    clearTimeout(copyTimer);
    copyTimer = setTimeout(() => { endCopyNote(); measure(); }, 2500);
  });
  window.addEventListener("resize", () => { measure(); update(); });
  $("viewerClose").onclick = goBack;
  $("cvBack").onclick = goBack;
  $("cvSheet").onclick = () => { RideScrub.stop(); openViewer($("pages").children[RideCorner.page()]); };
  if (history.state && history.state.rc) history.replaceState(null, "");   // reloaded while one was open
  history.scrollRestoration = "manual";   // back only closes what is on top; the list stays where it was (or goes to 概要)
  window.addEventListener("popstate", onBack);
  document.addEventListener("scrubsize", measure);
  document.addEventListener("keydown", onKey);
  document.addEventListener("pointerdown", () => { byTab = false; }, true);
  hookDrop();
  initEngine();
  await takeShared();
  if (!S.selId && S.runs.length) await selectRun(S.runs[0].id);
}
boot();
