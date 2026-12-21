// node --test web/tests
import test from "node:test";
import assert from "node:assert/strict";
import { syncByEngineSound, toMono16k, Telemetry, defaultLap, fmtLap, lapForBar, lapTimeAtVideo, videoTimeAtLap, SYNC_RATE } from "../videolib.js";

// a made-up ride: 50 Hz rows from log time 100 s, the rpm rises and falls like laps
function makeLog(seconds = 150, t0 = 100) {
  const n = seconds * 50, rt = new Float64Array(n), rpm = new Float64Array(n);
  for (let i = 0; i < n; i++) {
    rt[i] = t0 + i / 50;
    const t = i / 50;
    rpm[i] = 8000 + 3500 * Math.sin(t / 3.1) + 1200 * Math.sin(t / 0.9 + 1);
  }
  return { rt, rpm };
}
// engine sound that follows the log's rpm: 4-stroke single, strongest at rpm/60 (the author's finding), weaker overtones
function engineSound(log, videoStartOnLogClock, seconds, rate = SYNC_RATE, noise = 0.3, seed = 7) {
  let s = seed;
  const rnd = () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296) - 0.5;
  const out = new Float32Array(Math.floor(seconds * rate));
  let phase = 0;
  for (let i = 0; i < out.length; i++) {
    const T = videoStartOnLogClock + i / rate;
    const j = Math.min(log.rt.length - 1, Math.max(0, Math.round((T - log.rt[0]) * 50)));
    const f = log.rpm[j] / 60;
    phase += 2 * Math.PI * f / rate;
    let v = 0;
    for (let k = 1; k <= 6; k++) v += Math.sin(k * phase + k) / k;
    out[i] = 0.15 * v + noise * rnd();
  }
  return out;
}

test("the offset is found within 0.05 s from the engine sound alone", async () => {
  const log = makeLog();
  const truth = 37.3 + 100;  // video time 0 is log time 137.3
  const audio = engineSound(log, truth, 40);
  const r = await syncByEngineSound(audio, log.rt, log.rpm);
  assert.ok(Math.abs(r.offset - truth) <= 0.05, `offset ${r.offset} vs ${truth}`);
  assert.equal(r.confidence, "high");
  assert.ok(r.candidates.length >= 2 && r.candidates[0].score >= r.candidates[1].score);
});

test("an audio window that starts later in the clip gives the same offset", async () => {
  const log = makeLog();
  const truth = 112.8;
  const audio = engineSound(log, truth + 20, 30);   // the window starts 20 s into the video
  const r = await syncByEngineSound(audio, log.rt, log.rpm, { audioStart: 20 });
  assert.ok(Math.abs(r.offset - truth) <= 0.05, `offset ${r.offset} vs ${truth}`);
});

test("48 kHz stereo is brought to 16 kHz mono before the search", async () => {
  const log = makeLog();
  const truth = 150.4;
  const a48 = engineSound(log, truth, 30, 48000);
  const mono = toMono16k([a48, a48.map((v) => v * 0.8)], 48000);
  assert.ok(Math.abs(mono.length - 30 * SYNC_RATE) <= 2);
  const r = await syncByEngineSound(mono, log.rt, log.rpm);
  assert.ok(Math.abs(r.offset - truth) <= 0.06, `offset ${r.offset} vs ${truth}`);
});

test("noise alone is not called a sure match", async () => {
  const log = makeLog();
  let s = 3;
  const rnd = () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296) - 0.5;
  const audio = Float32Array.from({ length: 30 * SYNC_RATE }, () => 0.3 * rnd());
  const r = await syncByEngineSound(audio, log.rt, log.rpm);
  assert.notEqual(r.confidence, "high");
});

test("a sound of an engine that does not match this log is not called a sure match", async () => {
  const log = makeLog();
  const other = { rt: log.rt, rpm: log.rpm.map((v, i) => 8000 + 3500 * Math.sin(i / 50 / 2.3 + 2)) };
  const audio = engineSound(other, 120, 30);
  const r = await syncByEngineSound(audio, log.rt, log.rpm);
  assert.notEqual(r.confidence, "high");
});

test("too short a sound and a log shorter than the sound are reported in words", async () => {
  const log = makeLog(20);
  await assert.rejects(() => syncByEngineSound(new Float32Array(SYNC_RATE * 2), log.rt, log.rpm), /5秒以上/);
  await assert.rejects(() => syncByEngineSound(new Float32Array(SYNC_RATE * 40), log.rt, log.rpm), /短い/);
});

// ---------------------------------------------------------------- Telemetry
function makeData() {
  const n = 50 * 60, rt = [], rpm = [], thr = [], gear = [];
  for (let i = 0; i < n; i++) { rt.push(10 + i / 50); rpm.push(6000 + i); thr.push(i < 1500 ? 80 : 0); gear.push(i < 1000 ? 2 : 3); }
  const gt = [], x = [], y = [], speed = [], ay = [], ax = [], h = [];
  for (let i = 0; i < 600; i++) {
    gt.push(10 + i / 10); x.push(i * 1.0); y.push(0); speed.push(50 + i / 10); ay.push(0.2); ax.push(-0.1);
    h.push(i < 300 ? 3.1 : -3.1);   // across the +-pi seam
  }
  return {
    rt, rpm, thr, gear, gps: { t: gt, x, y, speed, ay, ax, h }, gps_lead: 0.3, best_no: 2, road: [],
    laps: [{ no: 1, start: 10, end: 30, time: 20.5, valid: true }, { no: 2, start: 30, end: 49.7, time: 19.7, valid: true },
           { no: 3, start: 49.7, end: 60, time: 10.3, valid: false }],
  };
}

test("telemetry reads the rows at log time = video time + offset, GPS values 0.3 s later", () => {
  const tel = new Telemetry(makeData());
  const d = tel.at(5.0, 20.0);      // log time 25 -> row 750
  assert.ok(Math.abs(d.rpm - (6000 + 750)) < 1);
  assert.equal(d.thr, 80);
  assert.ok(Math.abs(d.speed - (50 + (25.3 - 10) * 10 / 10)) < 0.01);   // the GPS row at 25.3 s
  assert.equal(d.gear, 2);
  assert.equal(d.lapNo, 1);
  assert.ok(Math.abs(d.lapTime - 15) < 1e-9);
  assert.equal(d.prev, null);
  assert.equal(d.trail.length, 11);
  assert.equal(d.path.length, 26);
});

test("the heading is averaged as a direction, so it does not swing round at +-pi", () => {
  const tel = new Telemetry(makeData());
  const d = tel.atLog(10 + 30 - 0.3);   // the GPS clock sits on the seam
  assert.ok(Math.abs(Math.abs(d.h) - Math.PI) < 0.2, `h=${d.h}`);
});

test("the gear-up mark shows for half a second after the shift", () => {
  const tel = new Telemetry(makeData());
  const t = 10 + 1000 / 50;
  assert.equal(tel.atLog(t + 0.1).up, true);
  assert.equal(tel.atLog(t + 0.6).up, false);
  assert.equal(tel.atLog(t - 0.1).up, false);
});

test("outside the log the values hold the edge and no lap is named", () => {
  const tel = new Telemetry(makeData());
  const d = tel.atLog(5);
  assert.equal(d.lapNo, null);
  assert.equal(d.lapTime, null);
  assert.ok(Number.isFinite(d.rpm) && Number.isFinite(d.speed));
});

test("the lap offered first is the fastest valid one that fits in the video, else the best-covered", () => {
  const tel = new Telemetry(makeData());
  assert.equal(defaultLap(tel.lapsInVideo(60, 5)).no, 2);          // laps 1 and 2 fit; 2 is faster
  assert.equal(defaultLap(tel.lapsInVideo(25, 15)).no, 1);         // video 15..40: lap 1 mostly (15 s) vs lap 2 (10 s); none fits whole
  assert.equal(defaultLap(tel.lapsInVideo(5, 200)), null);         // video outside every lap
});

test("time within a lap <-> video time: log time = video time + offset, 0 at the lap's start", () => {
  const tel = new Telemetry(makeData());
  const lap2 = tel.laps[1];                                          // log 30 .. 49.7
  assert.ok(Math.abs(lapTimeAtVideo(lap2, 5, 27) - 2) < 1e-9);       // video 27 s = log 32 s = 2 s into lap 2
  assert.ok(Math.abs(videoTimeAtLap(lap2, 5, 2) - 27) < 1e-9);
  assert.ok(lapTimeAtVideo(lap2, 5, 20) < 0);                        // before the lap's start
  for (const t of [0, 3.3, 19.7]) assert.ok(Math.abs(lapTimeAtVideo(lap2, -2.5, videoTimeAtLap(lap2, -2.5, t)) - t) < 1e-9);
});

test("the lap the in-lap bar follows: the picked lap, else the lap the video is in", () => {
  const tel = new Telemetry(makeData());
  assert.equal(lapForBar(tel.laps, "2", 5, 0).no, 2);                // picked: wherever the video is
  assert.equal(lapForBar(tel.laps, 1, 5, 99).no, 1);
  assert.equal(lapForBar(tel.laps, "all", 5, 27).no, 2);             // video 27 s = log 32 s
  assert.equal(lapForBar(tel.laps, "all", 5, 100), null);            // outside every lap
  assert.equal(lapForBar(tel.laps, "9", 5, 27), null);               // a lap that does not exist
});

test("lap times are written m:ss.mmm", () => {
  assert.equal(fmtLap(45.658), "0:45.658");
  assert.equal(fmtLap(61.5, 1), "1:01.5");
  assert.equal(fmtLap(null), "-");
});
