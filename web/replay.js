// The chase view page: pick a ride stored by the analysis page and a course file, then play one lap,
// with a lap of another stored ride as the teacher if wanted.
(() => {
  "use strict";
  const BUILD = "__BUILD__";
  const $ = (id) => document.getElementById(id);
  const S = { runs: [], course: null, meta: null, i: 0, playing: false, clock: 0, seq: 0, lapJob: 0, loading: 0, worker: null, gl: null, hud: null, waiting: new Map(), picked: null, ghost: null, ghostJob: 0, ghostBusy: 0, exporting: null, file: null };
  const say = (text) => { $("status").textContent = text; };

  // ---------- stored data ----------
  const done = (req) => new Promise((resolve, reject) => { req.onsuccess = () => resolve(req.result); req.onerror = () => reject(req.error); });

  // The rides of the analysis page, read only. Opening without a version never upgrades; a missing database is not made.
  async function readRuns() {
    const req = indexedDB.open("ride-coach");
    req.onupgradeneeded = () => req.transaction.abort();
    let db;
    try { db = await done(req); } catch (err) { if (err && err.name === "AbortError") return []; throw err; }
    try {
      if (!db.objectStoreNames.contains("runs")) return [];
      return await done(db.transaction("runs", "readonly").objectStore("runs").getAll());
    } finally { db.close(); }
  }

  // the course file is kept in a database of its own
  async function courseStore(mode, fn) {
    const req = indexedDB.open("ride-replay", 1);
    req.onupgradeneeded = () => req.result.createObjectStore("course");
    const db = await done(req);
    try { return await done(fn(db.transaction("course", mode).objectStore("course"))); } finally { db.close(); }
  }

  // ---------- the worker ----------
  function startWorker() {
    if (S.worker) S.worker.terminate();
    S.waiting.clear(); // what the old worker was asked never comes back
    S.ghostBusy = 0;
    S.worker = new Worker(`replay-worker.js?v=${BUILD}`);
    S.worker.onmessage = (e) => {
      const m = e.data, wait = S.waiting.get(m.id);
      if (!wait) return;
      if (m.type === "progress") {
        if (m.id === S.ghostJob) sayGhost(m.text);
        else if (m.id === S.lapJob || S.loading) say(m.text);
        return;
      }
      S.waiting.delete(m.id);
      if (m.type === "error") wait.reject(Object.assign(new Error(m.text), { stage: m.stage }));
      else wait.resolve(m);
    };
    S.worker.onerror = (e) => {
      const err = Object.assign(new Error(e.message || "計算の処理が止まりました"), { stage: "load" });
      for (const w of S.waiting.values()) w.reject(err);
      S.waiting.clear();
    };
  }
  function ask(id, message) {
    return new Promise((resolve, reject) => {
      S.waiting.set(id, { resolve, reject });
      S.worker.postMessage({ ...message, id });
    });
  }

  // ---------- playing ----------
  function resize() {
    if (S.exporting) return; // the canvases are 1280 x 720 while a video is made
    const cv = $("view"), r = cv.getBoundingClientRect(), k = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.max(1, Math.round(r.width * k)), h = Math.max(1, Math.round(r.height * k));
    if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
    const hud = $("hud"), q = hud.getBoundingClientRect(); // hidden until a ride is ready
    const hw = Math.round(q.width * k), hh = Math.round(q.height * k);
    if (q.width && (hud.width !== hw || hud.height !== hh)) { hud.width = hw; hud.height = hh; }
    show();
  }

  function show() {
    if (!S.meta || !S.gl || S.exporting) return;
    const i = Math.round(S.i);
    S.gl.draw(i);
    S.hud.draw(i);
    $("seek").value = String(i);
  }

  function setPlaying(on) {
    S.playing = on && !!S.meta;
    $("play").textContent = S.playing ? "⏸ 一時停止" : "▶ 再生";
    if (S.playing) { S.clock = performance.now(); requestAnimationFrame(tick); }
  }

  function tick(now) {
    if (!S.playing) return;
    const passed = Math.min(Math.max((now - S.clock) / 1000, 0), 0.25); // a sleeping tab does not jump ahead
    S.clock = now;
    S.i = Math.min(S.i + passed / S.meta.dt, S.meta.n - 1);
    show();
    if (S.i >= S.meta.n - 1) setPlaying(false);
    else requestAnimationFrame(tick);
  }

  const sayGhost = (text) => { $("ghostStatus").textContent = text; };

  function clearRide() {
    if (S.exporting) S.exporting.stop = true;
    dropVideo();
    $("exportBtn").disabled = true;
    dropGhost();
    setPlaying(false);
    S.meta = null;
    $("play").disabled = $("seek").disabled = true;
    $("hud").hidden = true;
    $("warnings").textContent = "";
  }

  // ---------- loading ----------
  function fail(err) {
    console.error(err);
    say(err.message);
    $("retry").hidden = err.stage !== "load";
  }

  const YZ = /yz250f/i;
  const fits = (run) => !(run.settings && run.settings.vehicle) || YZ.test(run.settings.vehicle);

  // the chosen teacher lap; lap 0 is a lap like any other
  const teacherLap = () => ($("ghostLapSel").value === "" ? undefined : Number($("ghostLapSel").value));

  // ---------- the teacher ----------
  // every stored ride but the one on screen
  function fillTeachers() {
    const sel = $("ghostSel"), chosen = sel.value;
    while (sel.options.length > 1) sel.remove(1);
    for (const r of S.runs) {
      if (String(r.id) === $("runSel").value) continue;
      const o = document.createElement("option");
      o.value = String(r.id);
      o.textContent = `教師データ：${r.name}`;
      sel.appendChild(o);
    }
    sel.value = [...sel.options].some((o) => o.value === chosen) ? chosen : "";
    sel.disabled = sel.options.length < 2;
    if (!sel.value) forgetTeacherLaps();
  }

  function forgetTeacherLaps() {
    $("ghostLapSel").textContent = "";
    $("ghostLapSel").disabled = true;
  }

  function dropGhost() {
    dropVideo(); // a video made before no longer matches the screen
    S.ghostJob = 0; // a teacher still being made is thrown away
    S.ghost = null;
    if (S.gl) S.gl.setGhost(null);
    if (S.hud) S.hud.setGhost(null);
    sayGhost("");
    $("ghostRows").hidden = !$("ghostSel").value;
    $("ghostNote").hidden = true;
  }

  function showGhost() {
    dropVideo();
    const g = $("ghostShow").checked ? S.ghost : null;
    S.gl.setGhost(g && g.arrays);
    S.hud.setGhost(g && g.arrays, g && g.meta, g && g.name);
    $("ghostNote").hidden = !g;
    show();
  }

  async function prepareGhost(lap) {
    dropGhost();
    show();
    const run = S.runs.find((r) => String(r.id) === $("ghostSel").value);
    if (!run || !S.meta) return;
    if (!fits(run)) { sayGhost("この走行の車両は YZ250F ではないので、教師データにできません。"); return; }
    const id = S.ghostJob = ++S.seq;
    S.ghostBusy++; // no video is made while the teacher is still on its way
    $("exportBtn").disabled = true;
    try {
      const m = await ask(id, { cmd: "ghost", csv: run.csv, lap, align: $("alignSel").value });
      if (id !== S.ghostJob) return;
      S.ghost = { arrays: m.arrays, meta: m.meta, name: run.name };
      fillLaps($("ghostLapSel"), m.meta);
      const notes = [...m.meta.warnings, `教師：${m.meta.lap} 周目（${m.meta.laptime.toFixed(3)} 秒）`];
      const shift = Math.hypot(...m.meta.shift);
      if (shift > 0) notes.push(`GPS のずれ ${shift.toFixed(1)}m を平行移動`);
      if (m.meta.correction_max_m > 0.005) notes.push(`横の補正 最大 ${m.meta.correction_max_m.toFixed(1)}m`);
      sayGhost(notes.join("・"));
      showGhost();
    } catch (err) {
      if (id !== S.ghostJob) return;
      if (err.stage === "load") { sayGhost(""); fail(err); }
      else { console.error(err); sayGhost(err.message); }
    } finally {
      if (!--S.ghostBusy) $("exportBtn").disabled = !S.meta;
    }
  }

  // ---------- the video ----------
  const sayVideo = (text) => { $("expMsg").textContent = text; };

  function dropVideo() {
    if (S.file) URL.revokeObjectURL($("saveLink").href);
    S.file = null;
    $("saveLink").removeAttribute("href");
    $("result").hidden = true;
    sayVideo("");
  }

  // what has to stay with the picture when the video is passed on
  function videoNotes() {
    const helmet = S.gl.view === "helmet", ghost = !!S.gl.ghost;
    const lines = [...S.meta.warnings,
      `バンクは横Gからの理論値・ライダーの姿勢${helmet ? "・頭の向き・画角" : ""}は推定。G・ギヤは推定`,
      `路面の線の色＝アクセル開度：赤＝全開付近・緑＝パーシャル・白＝閉${ghost ? "。点線＝教師データ" : ""}`];
    if (Math.hypot(...S.meta.shift) > 0 || S.meta.correction_max_m > 0.005) lines.push("走行ラインは路面に合わせて位置を補正");
    if (S.course.attribution) lines.push(S.course.attribution);
    return lines;
  }

  const LOCKED = ["play", "seek", "viewSel", "runSel", "lapSel", "ghostSel", "ghostLapSel", "alignSel", "ghostShow", "courseFile", "exportBtn", "retry"];

  async function saveVideo() {
    if (!S.meta || S.exporting || S.ghostBusy) return;
    setPlaying(false);
    dropVideo();
    const job = S.exporting = { stop: false }, at = S.i, meta = S.meta;
    const was = LOCKED.map((id) => [$(id), $(id).disabled]);
    for (const [el] of was) el.disabled = true;
    $("cancelBtn").hidden = false;
    $("expBar").hidden = false;
    $("expBar").value = 0;
    $("stage").classList.add("exporting");
    sayVideo("書き出しの準備をしています…");
    for (const id of ["view", "hud"]) { $(id).width = 1280; $(id).height = 720; }
    let lock = null;
    const awake = async () => { // the screen stays on; the lock is lost whenever the page is hidden
      if (!document.hidden) lock = (await navigator.wakeLock?.request("screen").catch(() => null)) ?? null;
    };
    document.addEventListener("visibilitychange", awake);
    try {
      await awake();
      const t0 = performance.now();
      const made = await window.RideExport.record({
        gl: S.gl, hud: S.hud, meta, notes: videoNotes(), stopped: () => job.stop,
        progress: (p) => {
          $("expBar").value = Math.round(p * 100);
          sayVideo(`書き出し中 ${Math.round(p * 100)}%。画面を開いたままにしてください。`);
        },
      });
      if (!made || job.stop) sayVideo("書き出しをやめました。");
      else {
        const name = `replay-lap${meta.lap}-${S.gl.view}.mp4`;
        S.file = new File([made.blob], name, { type: "video/mp4" });
        $("saveLink").href = URL.createObjectURL(made.blob);
        $("saveLink").download = name;
        $("shareBtn").hidden = !(navigator.canShare && navigator.canShare({ files: [S.file] }));
        $("result").hidden = false;
        sayVideo(`${made.seconds.toFixed(0)} 秒の動画ができました（${(made.blob.size / 1e6).toFixed(0)} MB・${((performance.now() - t0) / 1000).toFixed(0)} 秒で書き出し）。`
          + (made.codec === "avc" ? "" : "H.264 で作れなかったので、写真アプリに保存できないことがあります。"));
      }
    } catch (err) {
      console.error(err);
      sayVideo(`書き出せませんでした：${err.message || err}`);
    } finally {
      document.removeEventListener("visibilitychange", awake);
      if (lock) lock.release().catch(() => {});
      for (const [el, disabled] of was) el.disabled = disabled;
      $("cancelBtn").hidden = true;
      $("expBar").hidden = true;
      $("stage").classList.remove("exporting");
      S.exporting = null;
      S.i = at;
      resize();
    }
  }

  async function prepare(lap) {
    if (S.loading) return; // the course reader calls this again when it is done
    const id = S.lapJob = ++S.seq; // results of an earlier choice are thrown away
    clearRide();
    $("retry").hidden = true;
    const run = S.runs.find((r) => String(r.id) === $("runSel").value);
    if (!run || !S.course) {
      say(!S.runs.length ? "保存した走行がありません。走行解析のページで走行ログを読み込んでください。"
        : !S.course ? "コースファイルを選んでください。" : "走行を選んでください。");
      return;
    }
    if (!fits(run)) { say("この走行の車両は YZ250F ではないので、追走映像は作れません。"); return; }
    try {
      const m = await ask(id, { cmd: "lap", csv: run.csv, lap });
      if (id !== S.lapJob) return;
      S.meta = m.meta;
      S.gl.setRide(m.arrays, m.meta);
      S.hud.setRide(m.arrays, m.meta);
      S.i = 0;
      fillLaps($("lapSel"), m.meta);
      $("seek").max = String(m.meta.n - 1);
      $("play").disabled = $("seek").disabled = false;
      $("exportBtn").disabled = S.ghostBusy > 0;
      $("hud").hidden = false;
      const notes = [...m.meta.warnings];
      const shift = Math.hypot(...m.meta.shift);
      if (shift > 0) notes.push(`走行ログは GPS のずれ ${shift.toFixed(1)}m を平行移動して路面に合わせています`);
      if (m.meta.correction_max_m > 0.005) notes.push(`路面の外に出る区間は走行ラインを横に補正しています（最大 ${m.meta.correction_max_m.toFixed(1)}m）`);
      for (const text of notes) {
        const d = document.createElement("div");
        d.className = "warn";
        d.textContent = text;
        $("warnings").appendChild(d);
      }
      say(`${m.meta.lap} 周目（${m.meta.laptime.toFixed(3)} 秒）`);
      resize();
      prepareGhost(teacherLap());
    } catch (err) {
      if (id === S.lapJob) fail(err);
    }
  }

  function fillLaps(sel, meta) {
    sel.textContent = "";
    for (const [no, l] of Object.entries(meta.laps)) {
      const o = document.createElement("option");
      o.value = no;
      o.textContent = `周 ${no}　${l.time.toFixed(3)} 秒${l.full ? "" : "（1 周を走っていない）"}`;
      sel.appendChild(o);
    }
    sel.value = String(meta.lap);
    sel.disabled = false;
  }

  // bytes: ArrayBuffer of a course file. It is stored only after it has been read and drawn from.
  async function useCourse(bytes, keep) {
    const id = ++S.seq;
    S.lapJob = 0;
    S.loading++;
    clearRide();
    $("retry").hidden = true;
    let error = null;
    try {
      S.picked = keep ? bytes : null; // for the retry button
      const m = await ask(id, { cmd: "course", bytes });
      S.gl.setScene(m.arrays);
      S.hud.setScene(m.arrays);
      S.course = m.info;
      $("courseName").textContent = m.info.name;
      let note = $("attribution");
      if (!note) { note = document.createElement("li"); note.id = "attribution"; $("notes").appendChild(note); }
      note.textContent = m.info.attribution || "";
      note.hidden = !m.info.attribution;
      if (keep) await courseStore("readwrite", (s) => s.put(bytes, "current")).catch((err) => console.error(err));
    } catch (err) {
      error = err;
    }
    if (--S.loading) return; // a later choice is still being read: it has the last word
    if (error) fail(error);
    else prepare();
  }

  async function begin() {
    $("retry").hidden = true;
    startWorker();
    $("courseFile").disabled = false; // a file chosen before there is a worker would be lost
    if (S.picked) return useCourse(S.picked, true); // the file chosen when the loading failed
    const before = S.seq;
    const stored = await courseStore("readonly", (s) => s.get("current")).catch(() => null);
    if (S.seq !== before) return; // something was chosen meanwhile
    if (stored) await useCourse(stored, false);
    else prepare();
  }

  // What is loaded before the service worker takes over is not stored, so fetch the page's own files once more
  // afterwards. Without a service worker (or if it is slow) the page works all the same.
  async function offline() {
    if (!("serviceWorker" in navigator)) return;
    try {
      await navigator.serviceWorker.register("sw.js", { updateViaCache: "none" });
      if (!navigator.serviceWorker.controller) {
        await new Promise((resolve) => {
          navigator.serviceWorker.addEventListener("controllerchange", resolve, { once: true });
          setTimeout(resolve, 3000);
        });
      }
      const own = ["replay.js", "replay-gl.js", "replay-pose.js", "replay-hud.js", "replay-export.js", "vendor/mediabunny.min.mjs", "update.js"].map((f) => `${f}?v=${BUILD}`);
      for (const url of ["replay.html", "manifest.webmanifest", "icon-192.png", ...own]) fetch(url).catch(() => {});
    } catch (err) { console.warn(err); }
  }

  async function init() {
    const model = await fetch(`replay-model.json?v=${BUILD}`).then((r) => (r.ok ? r.json() : null)).catch(() => null);
    if (!model) throw Object.assign(new Error("車体のデータを読み込めません。通信を確かめて、もう一度読み込んでください"), { stage: "load" });
    S.gl = new window.RideGL.Renderer($("view"), model);
    S.hud = new window.RideHud.Hud($("hud"));
    S.runs = (await readRuns()).sort((a, b) => b.addedAt - a.addedAt);
    for (const r of S.runs) {
      const o = document.createElement("option");
      o.value = String(r.id);
      o.textContent = r.name;
      $("runSel").appendChild(o);
    }
    $("runSel").disabled = !S.runs.length;
    $("runSel").onchange = () => { $("lapSel").textContent = ""; $("lapSel").disabled = true; fillTeachers(); prepare(); };
    fillTeachers();
    $("ghostSel").onchange = () => { forgetTeacherLaps(); prepareGhost(); };
    $("ghostLapSel").onchange = () => prepareGhost(Number($("ghostLapSel").value));
    $("alignSel").onchange = () => prepareGhost(teacherLap());
    $("ghostShow").onchange = () => showGhost();
    $("lapSel").onchange = () => prepare(Number($("lapSel").value));
    const pickView = () => { // the same frame from the other place; nothing is calculated again
      S.gl.view = $("viewSel").value;
      $("helmetNote").hidden = S.gl.view !== "helmet";
      dropVideo();
      show();
    };
    $("viewSel").onchange = pickView;
    pickView(); // a browser may keep the choice over a reload
    $("courseFile").onchange = async () => {
      const f = $("courseFile").files[0];
      if (!f) return;
      const bytes = await f.arrayBuffer();
      $("courseFile").value = ""; // so that choosing the same file again counts
      await useCourse(bytes, true);
    };
    $("exportBtn").onclick = saveVideo;
    $("cancelBtn").onclick = () => { if (S.exporting) S.exporting.stop = true; };
    $("shareBtn").onclick = async () => { // the share sheet of the phone: "save video" puts it into the album
      try { await navigator.share({ files: [S.file] }); } catch (err) { if (err.name !== "AbortError") sayVideo(`共有できませんでした：${err.message || err}`); }
    };
    $("play").onclick = () => {
      if (!S.playing && S.i >= S.meta.n - 1) S.i = 0;
      setPlaying(!S.playing);
    };
    $("seek").oninput = () => { S.i = Number($("seek").value); S.clock = performance.now(); show(); };
    const cv = $("view");
    cv.addEventListener("webglcontextlost", (e) => { e.preventDefault(); setPlaying(false); say("描画が中断されました。戻るのを待っています。"); });
    cv.addEventListener("webglcontextrestored", () => {
      try { S.gl.build(); say(""); show(); } catch (err) { fail(err); }
    });
    document.addEventListener("visibilitychange", () => { if (document.hidden) setPlaying(false); });
    const seen = new ResizeObserver(resize);
    seen.observe(cv);
    seen.observe($("hud"));
    await offline();
    await begin();
  }

  $("retry").onclick = () => (S.gl ? begin().catch(fail) : location.reload());
  // for the check against the Python projection (not used by the page)
  window.RideReplay = { state: S, seek: (i) => { setPlaying(false); S.i = i; show(); } };
  init().catch(fail);
})();
