// Saves the lap on screen as an MP4: every frame is drawn at 1280 x 720 by the page's own renderers,
// put together on one canvas with the notes of the page, and encoded in the browser (WebCodecs through Mediabunny).
// Nothing is uploaded and there is no sound.
(() => {
  "use strict";
  const BUILD = "__BUILD__";
  const W = 1280, H = 720, FPS = 30;
  const STALL_MS = 30000, STEP_MS = 200;

  const library = () => import(`./vendor/mediabunny.min.mjs?v=${BUILD}`);

  // the frames of the ride (every meta.dt seconds) that make a video of FPS frames a second
  function frames(n, dt) {
    const count = Math.max(1, Math.floor((n - 1) * dt * FPS + 1e-6) + 1);
    return Array.from({ length: count }, (_, k) => Math.min(n - 1, Math.round(k / FPS / dt)));
  }

  // An encoder that fails in the middle can leave its promise waiting for ever (the phone went to another app, say).
  // true: done. false: stopped by the button. Throws when nothing moves for `limit` while the page is on screen.
  function guard(promise, stopped, { limit = STALL_MS, step = STEP_MS, hidden = () => document.hidden } = {}) {
    let timer;
    const watch = new Promise((resolve, reject) => {
      let idle = 0;
      timer = setInterval(() => {
        if (stopped()) resolve(false);
        else if (!hidden() && (idle += step) >= limit) reject(new Error("動画の圧縮が進まなくなりました。もう一度書き出してください"));
      }, step);
    });
    return Promise.race([promise.then(() => true), watch]).finally(() => clearInterval(timer));
  }

  // bottom left, beside the tachometer
  function drawNotes(g, lines) {
    g.font = "600 12px system-ui, 'Hiragino Sans', 'Noto Sans JP', sans-serif";
    g.textAlign = "left";
    g.textBaseline = "alphabetic";
    g.lineJoin = "round";
    g.lineWidth = 3;
    g.strokeStyle = "rgba(0,0,0,.75)";
    g.fillStyle = "#fff";
    lines.forEach((text, k) => {
      const y = H - 6 - 15 * (lines.length - 1 - k);
      g.strokeText(text, 8, y, 540);
      g.fillText(text, 8, y, 540);
    });
  }

  // gl, hud: the renderers of the page, their canvases already 1280 x 720. Returns a Blob, or null when stopped.
  async function record({ gl, hud, meta, notes, stopped, progress }) {
    if (typeof VideoEncoder === "undefined") throw new Error("このブラウザは動画を作る機能（WebCodecs）に対応していません");
    const { BufferTarget, CanvasSource, Mp4OutputFormat, Output, QUALITY_HIGH, getFirstEncodableVideoCodec } = await library();
    const codec = await getFirstEncodableVideoCodec(["avc", "vp9", "av1"], { width: W, height: H });
    if (!codec) throw new Error("この端末のブラウザでは動画を書き出せません");
    const canvas = document.createElement("canvas");
    canvas.width = W;
    canvas.height = H;
    const g = canvas.getContext("2d");
    const output = new Output({ format: new Mp4OutputFormat({ fastStart: "in-memory" }), target: new BufferTarget() });
    const source = new CanvasSource(canvas, { codec, quality: QUALITY_HIGH });
    output.addVideoTrack(source, { frameRate: FPS });
    await output.start();
    let finished = false;
    try {
      const list = frames(meta.n, meta.dt);
      for (let k = 0; k < list.length; k++) {
        if (stopped()) return null;
        if (gl.gl.isContextLost()) throw new Error("描画が中断されました。もう一度書き出してください");
        gl.draw(list[k]); // drawn and copied in the same task, so the WebGL picture is still there
        hud.draw(list[k]);
        g.drawImage(gl.canvas, 0, 0);
        g.drawImage(hud.canvas, 0, 0);
        drawNotes(g, notes);
        if (!(await guard(source.add(k / FPS, 1 / FPS), stopped))) return null;
        if (k % 15 === 0) {
          progress(k / list.length);
          await new Promise((r) => setTimeout(r, 0)); // the stop button and the progress bar stay alive
        }
      }
      if (!(await guard(output.finalize(), stopped))) return null;
      finished = true;
      return { blob: new Blob([output.target.buffer], { type: "video/mp4" }), codec, seconds: list.length / FPS };
    } finally {
      if (!finished) await output.cancel().catch((err) => console.error(err));
    }
  }

  window.RideExport = { record, frames, guard };
})();
