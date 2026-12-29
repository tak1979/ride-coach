// node --test web/tests
// web/replay-hud.js: the values behind the meters, and one frame drawn on a stand-in canvas
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";

const window = {};
vm.runInContext(fs.readFileSync(new URL("../replay-hud.js", import.meta.url), "utf8"), vm.createContext({ window }));
const { Hud, mapPoint, throttleParts, gearText, lapClock, layout, gapText, waitSign, MAP_PX_M } = window.RideHud;
const close = (a, b) => assert.ok(Math.hypot(a[0] - b[0], a[1] - b[1]) < 1e-9, `${a} vs ${b}`);
const plain = (v) => JSON.parse(JSON.stringify(v)); // values of the other context

test("the map turns so that the heading points up", () => {
  for (const heading of [0, Math.PI / 2, 2.5, -1.1]) {
    const ahead = mapPoint(3 + 10 * Math.cos(heading), 4 + 10 * Math.sin(heading), [3, 4], heading);
    close(ahead, [0, -10 * MAP_PX_M]); // 10 m ahead is straight up
    const left = mapPoint(3 - Math.sin(heading), 4 + Math.cos(heading), [3, 4], heading);
    close(left, [-MAP_PX_M, 0]);
  }
});

test("the throttle bar stacks the colours of the line", () => {
  assert.deepEqual(plain(throttleParts(0, 10, 64)), []);
  assert.deepEqual(plain(throttleParts(8, 10, 64)), [[0, 8, "#fff"]]);
  assert.deepEqual(plain(throttleParts(70, 10, 64)).map(([a, b]) => [a, b]), [[0, 10], [10, 64], [64, 70]]);
});

test("gear, lap clock and layout", () => {
  assert.equal(gearText(3, 1), "3");
  assert.equal(gearText(3, 2), "3");
  assert.equal(gearText(0, 0), "－");
  assert.equal(lapClock(5.5), "0:05.50");
  assert.equal(lapClock(75), "1:15.00");
  const v = layout(2556, 1179);
  assert.ok(Math.abs(v.s - 1179 / 720) < 1e-9 && v.dy === 0 && v.dx > 0);
});

test("a frame is drawn with its values, on a wide canvas and on the 16:9 one", () => {
  const texts = [];
  const g = new Proxy({}, { get: (o, k) => (k in o ? o[k] : (o[k] = k === "fillText" ? (s) => texts.push(s) : () => {})) });
  const canvas = (width, height) => ({ width, height, getContext: () => g, ownerDocument: { createElement: () => ({ getContext: () => g }) } });
  const one = (v) => ({ data: new Float32Array(v) });
  const ride = {
    "bikes.0.pos": one([0, 0, 1, 0]), "hud.rpm": one([11000, 11000]), "hud.spd": one([83.4, 83.4]), "hud.thr": one([70, 70]),
    "hud.ax": one([-0.5, -0.5]), "hud.ay": one([0.8, 0.8]), "hud.heading": one([0, 0]), "hud.gear": one([3, 3]), "hud.gear_state": one([1, 1]),
  };
  const meta = { start: 0, dt: 1, n: 2, lap: 12, laptime: 1, thr_lo: 10, thr_hi: 64, rpm_max: 14000, rpm_red: 13700 };
  for (const [w, h] of [[1280, 720], [2556, 1179]]) {
    texts.length = 0;
    const hud = new Hud(canvas(w, h));
    hud.setScene({ left: one([0, 2, 5, 2]), right: one([0, -2, 5, -2]) });
    hud.setRide(ride, meta);
    hud.draw(1);
    for (const want of ["3", "83", "11000 rpm", "G 0.80", "G 0.00", "70%", "0.50", "LAP 12", "0:01.00", "ACCEL", "DECEL G"]) {
      assert.ok(texts.includes(want), `${want} is not among ${texts}`);
    }
  }
});

test("the gap to the teacher names the section, and only the section after the finish", () => {
  const names = ["S1", "S2"];
  assert.deepEqual(plain(gapText(names, 1, 0.253, false)), ["区間 S2", "+0.25 秒"]);
  assert.deepEqual(plain(gapText(names, 1, -0.4, true)), ["S2", "-0.40 秒"]);
  assert.deepEqual(plain(gapText(names, -1, -0.001, false)), ["差", "+0.00 秒"]);
});

test("a short wait keeps its sign for a while", () => {
  assert.deepEqual(plain(Array.from(waitSign(Uint8Array.of(0, 1, 0, 0, 0, 1, 1, 1, 1, 0), 3))), [0, 1, 1, 1, 0, 1, 1, 1, 1, 0]);
});
