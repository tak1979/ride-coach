// Browser end-to-end test of video.html (real Chromium, real Pyodide, real WebCodecs).
//   python web/tests/make_testdata.py DATA_DIR            (made-up log + mp4)
//   python web/build_site.py SITE_DIR
//   node web/tests/e2e_video.mjs SITE_DIR DATA_DIR
// Needs: playwright (PLAYWRIGHT_PATH or normal resolution), ffprobe/ffmpeg, python3, internet for Pyodide (cdn.jsdelivr.net).
import { createRequire } from "node:module";
import { spawn, execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const require = createRequire(import.meta.url);
const pw = require(process.env.PLAYWRIGHT_PATH || "playwright");
const [site, data] = process.argv.slice(2, 4);
const out = path.join(data, "export");
fs.mkdirSync(out, { recursive: true });
const truth = JSON.parse(fs.readFileSync(path.join(data, "truth.json")));
const port = 8765 + Math.floor(Math.random() * 500);
const server = spawn("python3", ["-m", "http.server", String(port), "-d", site], { stdio: "ignore" });
let failed = 0;
const check = (ok, msg) => { console.log((ok ? "PASS " : "FAIL ") + msg); if (!ok) failed++; };

try {
  await new Promise((r) => setTimeout(r, 800));
  const browser = await pw.chromium.launch({ executablePath: process.env.CHROME_PATH || undefined, args: ["--no-sandbox"] });
  const page = await browser.newPage({ viewport: { width: 1300, height: 1000 } });
  page.on("pageerror", (e) => console.log("pageerror:", e.message));
  page.on("console", (m) => { if (m.type() === "error") console.log("console.error:", m.text()); });
  await page.goto(`http://localhost:${port}/video.html`);
  await page.waitForFunction(() => window.__rc && window.__rc.ready, null, { timeout: 240000 });
  check(true, "page + Pyodide ready");

  await page.setInputFiles("#csvInput", path.join(data, "ride_dlogLap.dat.csv"));
  await page.waitForFunction(() => window.__rc.tel, null, { timeout: 120000 });
  check(true, "log loaded, telemetry built");

  await page.setInputFiles("#videoInput", path.join(data, "engine.mp4"));
  await page.waitForFunction(() => window.__rc.sync, null, { timeout: 180000 });
  const sync = await page.evaluate(() => ({ off: window.__rc.offset, conf: window.__rc.sync.confidence, score: window.__rc.sync.score }));
  console.log("sync:", JSON.stringify(sync), "truth", truth.offset);
  check(Math.abs(sync.off - truth.offset) <= 0.1, `auto offset within 0.1 s (got ${sync.off.toFixed(3)}, truth ${truth.offset})`);
  check(sync.conf === "high", `confidence high (${sync.conf})`);

  if (truth.okegawa) {
    const c = await page.evaluate(() => window.__rc.tel.course && { short: window.__rc.tel.course.short, n: window.__rc.tel.course.corners.length });
    check(c && c.short === "桶川" && c.n === 10, `registered course found from the GPS position (${JSON.stringify(c)})`);
  }
  await page.waitForSelector("#pv");
  await page.evaluate(() => { document.getElementById("pv").currentTime = 20; });
  await page.waitForTimeout(1500);
  await page.screenshot({ path: path.join(out, "preview.png") });

  const opts = await page.$$eval("#lapSel option", (o) => o.map((x) => [x.value, x.textContent]));
  console.log("laps:", JSON.stringify(opts));
  const lapVal = "3";   // lap 3 lies completely inside the video, so the clip starts after 0
  await page.selectOption("#lapSel", lapVal);
  await page.click("#outMore > summary");
  await page.fill("#margin", "1");
  await page.click("#exportBtn");
  await page.waitForFunction(() => window.__rc.last || /書き出せません/.test(document.getElementById("expMsg").textContent), null, { timeout: 900000 });
  console.log("expMsg:", await page.textContent("#expMsg"));
  const last = await page.evaluate(() => window.__rc.last && { seconds: window.__rc.last.seconds, clip: window.__rc.last.clip, codec: window.__rc.last.codec, size: window.__rc.last.size, shift: window.__rc.last.shift });
  check(!!last, "export finished");
  if (last) {
    console.log("export:", JSON.stringify(last));
    const href = await page.getAttribute("#saveLink", "href");
    const b64 = await page.evaluate(async (u) => { const b = await (await fetch(u)).arrayBuffer(); let s = ""; const a = new Uint8Array(b); for (let i = 0; i < a.length; i += 0x8000) s += String.fromCharCode(...a.subarray(i, i + 0x8000)); return btoa(s); }, href);
    const mp4 = path.join(out, "overlay.mp4");
    fs.writeFileSync(mp4, Buffer.from(b64, "base64"));
    const pj = JSON.parse(execFileSync("ffprobe", ["-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height,duration", "-of", "json", mp4]).toString());
    console.log("ffprobe:", JSON.stringify(pj.streams));
    const v = pj.streams.find((s) => s.codec_type === "video"), a = pj.streams.find((s) => s.codec_type === "audio");
    check(!!v && !!a, "output has video and audio");
    check(v && Math.abs(parseFloat(v.duration) - last.clip) < 0.5, `output duration ${v && v.duration} ≈ clip ${last.clip.toFixed(2)}`);
    const tvs = await page.evaluate(() => window.__rc.tvs.slice(0, 3).concat(window.__rc.tvs.slice(-1)));
    console.log("timestamps [raw, used] first/last:", JSON.stringify(tvs));
    execFileSync("ffmpeg", ["-y", "-v", "error", "-ss", "5", "-i", mp4, "-frames:v", "1", path.join(out, "frame.png")]);
    check(fs.statSync(path.join(out, "frame.png")).size > 20000, "decoded frame at 5 s is not blank");
    console.log("export speed:", (last.clip / last.seconds).toFixed(2), "x realtime (headless, software encode: not representative)");
  }
  // choosing the same run and video again: the adjusted offset is used as it is, no sound search
  await page.click('[data-nudge="0.1"]');
  const kept = await page.evaluate(() => window.__rc.offset);
  await page.reload();
  await page.waitForFunction(() => window.__rc && window.__rc.ready && window.__rc.tel, null, { timeout: 240000 });
  await page.setInputFiles("#videoInput", path.join(data, "engine.mp4"));
  await page.waitForSelector("#againBtn", { timeout: 60000 });
  const again = await page.evaluate(() => ({ off: window.__rc.offset, sync: window.__rc.sync, lap: document.getElementById("lapSel").options.length, more: document.getElementById("outMore").open }));
  check(Math.abs(again.off - kept) < 1e-9 && again.sync === null && again.lap > 1 && !again.more, `kept offset reused (${again.off.toFixed(2)})`);
  await page.click("#againBtn");
  await page.waitForFunction(() => window.__rc.sync, null, { timeout: 180000 });
  check(Math.abs(await page.evaluate(() => window.__rc.offset) - truth.offset) <= 0.1, "and it can be searched for again");
  // opened inside LINE's own browser: the page must say it cannot save there
  const ctx2 = await browser.newContext({ userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari Line/14.0.0" });
  const p2 = await ctx2.newPage();
  await p2.goto(`http://localhost:${port}/video.html`);
  await p2.waitForSelector("#supportBanner .banner");
  check((await p2.textContent("#supportBanner")).includes("Safari で開く"), "LINE in-app browser gets the 'open in Safari' notice");
  await browser.close();
} finally {
  server.kill();
}
console.log(failed ? `${failed} FAILED` : "ALL PASSED");
process.exit(failed ? 1 : 0);
