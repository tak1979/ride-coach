// node --test web/tests
// web/scrub.js: the lap read by lap time, and where the cursor goes on each graph
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";

const window = {};
vm.runInContext(fs.readFileSync(new URL("../scrub.js", import.meta.url), "utf8"), vm.createContext({ window, document: {}, cancelAnimationFrame() {} }));
const S = window.RideScrub;

// a made-up lap: 10 s, 100 m/s ... 1000 m; the comparison lap takes 8 s for 800 m (same speed, shorter distance)
const lap = (T, len, n = 101) => {
  const t = Array.from({ length: n }, (_, i) => (T * i) / (n - 1));
  return { t, s: t.map((v) => (v / T) * len), x: t.map((v) => (v / T) * len), y: t.map(() => 50), speed: t.map((v) => 60 + v),
           rpm: null, throttle: t.map(() => 80), ay: t.map((v) => v / 10), ax: t.map(() => -0.5), len };
};
const data = {
  ref: { ...lap(10, 1000), label: "Lap 4 (0:10.000)" }, cmp: { ...lap(8, 800), label: "Teacher X (0:08.000)" },
  colors: { ref: "#E8590C", cmp: "#1F4E9E" },
  pages: [[], [{ kind: "map", bbox: [100, 100, 300, 200], xlim: [0, 1000], ylim: [0, 100] }],
          [{ kind: "dist", off: 0, bbox: [100, 50, 500, 150], xlim: [0, 1000], ylim: [0, 1] },
           { kind: "dist", off: 400, bbox: [100, 50, 500, 150], xlim: [-100, 200], ylim: [0, 1] }],
          [{ kind: "gg", bbox: [10, 10, 110, 110], xlim: [-1, 1], ylim: [-1, 1] }]],
};
const close = (a, b, eps = 1e-6) => assert.ok(Math.abs(a - b) < eps, `${a} vs ${b}`);

test("at(): values are read between rows and past the end stay at the last row", () => {
  const v = S.at(data.ref, 2.5);
  close(v.s, 250); close(v.speed, 62.5); assert.equal(v.rpm, null); assert.equal(v.ended, false);
  const e = S.at(data.cmp, 9);
  close(e.s, 800); assert.equal(e.ended, true);
});

test("the comparison lap is read at the same lap time, its distance scaled to the analysed lap", () => {
  const st = S.state(data, 4);
  close(st.ref.s, 400); close(st.cmp.s, 400);          // 4 s into each lap: the 8 s lap has done half of its 800 m...
  close(st.cmp.sScaled, 500);                            // ...which is half of 1000 m on the analysed lap's axis
});

test("positions: a distance axis puts the line at the lap distance, a map at x/y, a G-G at lateral/long G", () => {
  S.reset(data);
  const st = S.state(data, 5);
  const [map] = S.positions(data.pages[1], st);
  close(map.ref.x, 100 + 0.5 * 200); close(map.ref.y, 200 - 0.5 * 100);   // x 500 m of 1000, y 50 of 100 (SVG y runs down)
  const [d0, d1] = S.positions(data.pages[2], st);
  close(d0.ref.x, 100 + 0.5 * 400);                       // 500 m
  close(d0.cmp.x, 100 + 0.625 * 400);                     // the compared lap: 500 m of 800 -> 625 m on the analysed axis
  close(d1.ref.x, 100 + ((500 - 400 + 100) / 300) * 400);  // off = 400: x is the distance from the slowest point
  const [gg] = S.positions(data.pages[3], st);
  close(gg.ref.x, 10 + ((0.5 + 1) / 2) * 100); close(gg.ref.y, 110 - ((-0.5 + 1) / 2) * 100);
});

test("a cursor outside the graph's range is hidden, and a lap with no lateral G has no G-G dot", () => {
  const st = S.state(data, 0.5);   // 50 m
  const d1 = S.positions(data.pages[2], st)[1];
  assert.equal(d1.ref, null);      // 50 - 400 = -350, left of the window (-100..200)
  const noG = { ...data, ref: { ...data.ref, ay: null } };
  assert.equal(S.positions(data.pages[3], S.state(noG, 3))[0].ref, null);
});

test("a finished comparison lap stays at its end and is marked ended", () => {
  const st = S.state(data, 9);
  const [d0] = S.positions(data.pages[2], st);
  assert.equal(d0.cmpEnded, true);
  close(d0.cmp.x, 100 + 0.4 * 1000);   // the end of the lap: 1000 m on the analysed axis
});

test("readout: speed, throttle, G for each lap; rpm only when the log has it", () => {
  const rows = S.readout(data, 4);
  assert.equal(rows.length, 2);
  assert.match(rows[0].label, /^Lap 4$/);
  assert.match(rows[0].text, /速度 64 km\/h/);
  assert.match(rows[0].text, /アクセル 80%/);
  assert.match(rows[0].text, /横G 0\.40/);
  assert.match(rows[0].text, /前後G −0\.50/);
  assert.doesNotMatch(rows[0].text, /回転/);
  assert.match(rows[1].dist, /走行距離の差 \+0 m/);   // 4 s in: 400 m ridden on both laps
  const withRpm = S.readout({ ...data, ref: { ...data.ref, rpm: data.ref.t.map(() => 9000) } }, 4);
  assert.match(withRpm[0].text, /回転 9000 rpm/);
  assert.equal(S.readout({ ...data, cmp: null }, 4).length, 1);
  assert.match(S.readout(data, 9)[1].dist, /周回済み/);
});

test("gauges: rpm and throttle only, one scale for both laps, rpm only when the log has it", () => {
  assert.equal(JSON.stringify(S.gaugeSpec(data).map((g) => g.key)), '["throttle"]');
  const withRpm = { ...data, ref: { ...data.ref, rpm: data.ref.t.map(() => 9000) }, cmp: { ...data.cmp, rpm: data.cmp.t.map(() => 4500) } };
  const spec = S.gaugeSpec(withRpm);
  assert.equal(JSON.stringify(spec.map((g) => g.key)), '["rpm","throttle"]');
  assert.equal(spec[0].max, 9000);
  const [rpm, thr] = S.gaugeValues(withRpm, 4, spec);
  close(rpm[0], 1); close(rpm[1], 0.5);          // the same scale for both laps, so the bars compare directly
  close(thr[0], 0.8);                              // throttle 80 % -> 0.8 of the track
  assert.equal(S.gaugeValues({ ...withRpm, cmp: null }, 4, spec)[0][1], null);
});

test("揃える: the comparison lap starts each sector with the analysed lap, at its own pace, waiting at its sector end", () => {
  const m = { ...data, marks: { ref: [2, 6], cmp: [1, 6] } };      // ref laps: 0-2-6-10, cmp: 0-1-6-8
  S.setAlign(false);
  close(S.cmpTime(m, 1.5), 1.5);                                     // off: the same lap time
  S.setAlign(true);
  close(S.cmpTime(m, 0.5), 0.5);                                     // sector 1 starts together
  close(S.cmpTime(m, 1.5), 1);                                       // the cmp lap's sector 1 is over: it waits at the gate
  close(S.cmpTime(m, 2), 1); close(S.cmpTime(m, 2.5), 1.5);          // sector 2 starts together, no stretching
  close(S.cmpTime(m, 6), 6);                                         // ref reaches sector 3 at 6: the cmp lap is at its own sector 3 start
  assert.ok(S.cmpTime(m, 5.99) <= 6);
  close(S.cmpTime(m, 6.5), 6.5);
  close(S.cmpTime(m, 10), 8);                                        // the cmp lap ends at its own end
  assert.equal(S.sectorNo(m, 1), 1); assert.equal(S.sectorNo(m, 2), 2); assert.equal(S.sectorNo(m, 7), 3);
  assert.equal(S.cmpTime({ ...data }, 4), 4);                        // no marks: unchanged
  S.setAlign(false);
});

test("accelerating: speed 0.15 s later against 0.15 s earlier", () => {
  assert.equal(S.accelerating(data.ref, 4), true);                       // the fixture's speed rises with time
  const slowing = { ...data.ref, speed: data.ref.t.map((v) => 100 - 5 * v) };
  assert.equal(S.accelerating(slowing, 4), false);
  assert.equal(S.state({ ...data, ref: slowing, cmp: null }, 4).ref.acc, false);
});

test("bike icon: heading from the track, lean from lateral G, filled when speeding up, tag only for the teacher", () => {
  close(S.heading(data.ref, 4), 0);                                   // the fixture runs due east
  const xs = (shapes) => shapes.filter(([n]) => n === "polygon").flatMap(([, a]) => a.points.split(" ").map((p) => p.split(",").map(Number)));
  const size = (p) => [Math.max(...p.map((q) => q[0])) - Math.min(...p.map((q) => q[0])), Math.max(...p.map((q) => q[1])) - Math.min(...p.map((q) => q[1]))];
  const upright = S.bikeShapes(0, 0, 0, 0, "#E8590C", true, 100, false);
  const [len] = size(xs(upright));
  assert.ok(len > 200 && len < 215, `length ${len}`);                // about 2.08 m at 100 units per metre
  const mid = (p) => (Math.max(...p.map((q) => q[1])) + Math.min(...p.map((q) => q[1]))) / 2;
  assert.ok(Math.abs(mid(xs(upright))) < 1);
  assert.ok(mid(xs(S.bikeShapes(0, 0, 0, 1, "#E8590C", true, 100, false))) > 20);    // left corner: the wheels stay outside (screen down)
  assert.ok(mid(xs(S.bikeShapes(0, 0, 0, -1, "#E8590C", true, 100, false))) < -20);
  assert.ok(upright.some(([, a]) => a.fill === "#E8590C"));
  assert.ok(!S.bikeShapes(0, 0, 0, 0, "#E8590C", false, 100, false).some(([, a]) => a.fill === "#E8590C"));
  assert.ok(!upright.some(([, a]) => a.text === "教"));
  assert.ok(S.bikeShapes(0, 0, 0, 0, "#1F4E9E", true, 100, true).some(([, a]) => a.text === "教"));
});

test("reset() with no usable data turns the bar off", () => {
  S.reset(null);
  assert.equal(S.active(), false);
  S.reset({ ref: { t: [0] } });
  assert.equal(S.active(), false);
  S.reset(data);
  assert.equal(S.active(), true);
});

test("timeAt: the lap time at a distance, clamped to the lap (the corner screen's stretch)", () => {
  close(S.timeAt(data.ref, 250), 2.5);
  close(S.timeAt(data.cmp, 400), 4);
  close(S.timeAt(data.ref, -30), 0);
  close(S.timeAt(data.ref, 5000), 10);
});
