// Runs Pyodide away from the page: course file -> things to draw, ride log + lap -> values of every frame
// (and those of a teacher lap matched to it).
"use strict";
const BUILD = "__BUILD__";
const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.27.7/full/";
const PYODIDE_SRI = "sha384-90so5tCKvl0xs9agU29IMKlAVzhfzFX7QO//YxQkRhJG58bBZrFN+2ZTRB026X5X"; // the same as index.html
const v = (path) => `${path}?v=${BUILD}`;

let ready = null, course = null;

async function start(say) {
  say("計算の準備をしています（Pyodide の読み込み）");
  // importScripts has no integrity check, so fetch with one and run that copy
  const src = await (await fetch(PYODIDE + "pyodide.js", { integrity: PYODIDE_SRI })).blob();
  const url = URL.createObjectURL(new Blob([src], { type: "text/javascript" }));
  importScripts(url);
  URL.revokeObjectURL(url);
  // In this kind of worker Pyodide loads pyodide.asm.js with importScripts, whose opaque answer the service worker
  // cannot keep. Fetch it normally first so it is stored and the page also starts without a signal.
  await (await fetch(PYODIDE + "pyodide.asm.js")).arrayBuffer();
  const py = await loadPyodide({ indexURL: PYODIDE });
  say("計算の準備をしています（numpy・pandas・scipy）");
  await py.loadPackage(["numpy", "pandas", "scipy"], { messageCallback: () => {} });
  const file = async (name) => {
    const res = await fetch(v(`replay3d/${name}`));
    if (!res.ok) throw new Error(`${name} を読み込めません（${res.status}）`);
    return res.text();
  };
  const [coreText, bridgeText, settings, pose] = await Promise.all(
    ["replay_core.py", "bridge.py", "web_settings.json", "pose.json"].map(file));
  py.FS.mkdirTree("/home/pyodide/replay3d");
  py.FS.writeFile("/home/pyodide/replay3d/replay_core.py", coreText);
  py.FS.writeFile("/home/pyodide/replay3d/bridge.py", bridgeText);
  py.runPython("import sys\nsys.path.insert(0, '/home/pyodide/replay3d')");
  return { py, bridge: py.pyimport("bridge"), settings, pose };
}

// {name: [dtype, shape, bytes]} -> {name: {data: TypedArray, shape}}
const TYPES = { float32: Float32Array, float64: Float64Array, uint8: Uint8Array, int8: Int8Array, uint16: Uint16Array, int32: Int32Array, int64: BigInt64Array };
function typed(arrays, transfer) {
  const out = {};
  for (const [name, [dtype, shape, bytes]] of Object.entries(arrays)) {
    const buf = bytes.slice().buffer;
    out[name] = { data: new TYPES[dtype](buf), shape };
    transfer.push(buf);
  }
  return out;
}

// The last line of a Python traceback without its class name: the message written for the user.
function reason(err) {
  const lines = String((err && err.message) || err).trim().split("\n");
  return lines[lines.length - 1].replace(/^(\w+\.)*\w*(Error|Exception):\s*/, "");
}

function take(result) {
  const out = result.toJs({ dict_converter: Object.fromEntries });
  result.destroy();
  return out;
}

onmessage = async (e) => {
  const { cmd, id } = e.data;
  const say = (text) => postMessage({ id, type: "progress", text });
  let stage = "load";
  try {
    if (!ready) ready = start(say);
    const { py, bridge, settings, pose } = await ready;
    // after a crash the course went with the old Python: ask for a retry, which reads it again
    if (cmd !== "course" && !course) throw new Error("コースを読み直す必要があります");
    const transfer = [];
    if (cmd === "course") {
      stage = "course";
      say("コースを読み込んでいます");
      const data = py.toPy(new Uint8Array(e.data.bytes));
      const res = take(bridge.course(data));
      if (course) course.destroy();
      course = data;
      postMessage({ id, type: "course", info: JSON.parse(res.info), arrays: typed(res.arrays, transfer) }, transfer);
    } else if (cmd === "lap") {
      stage = "lap";
      say("走行ログから映像の下ごしらえをしています");
      const res = take(bridge.lap(e.data.csv, course, settings, pose, e.data.lap ?? undefined));
      postMessage({ id, type: "lap", meta: JSON.parse(res.meta), arrays: typed(res.arrays, transfer) }, transfer);
    } else if (cmd === "ghost") {
      stage = "ghost";
      say("教師データの下ごしらえをしています");
      const res = take(bridge.ghost(e.data.csv, course, settings, pose, e.data.lap ?? undefined, e.data.align));
      postMessage({ id, type: "ghost", meta: JSON.parse(res.meta), arrays: typed(res.arrays, transfer) }, transfer);
    }
  } catch (err) {
    console.error(err);
    // anything but an ordinary Python exception (a crash, out of memory) leaves Pyodide unusable: start over
    if (!err || err.name !== "PythonError" || /MemoryError/.test(err.message)) stage = "load";
    if (stage === "load") { ready = null; course = null; }
    const text = stage === "load" ? `読み込みに失敗しました。通信を確かめて、もう一度読み込んでください（${reason(err)}）` : reason(err);
    postMessage({ id, type: "error", stage, text });
  }
};
