// node --test web/tests
// web/replay-gl.js: the matrix of the picture, against points projected in Python for made-up cameras
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";

const window = {};
vm.runInContext(fs.readFileSync(new URL("../replay-gl.js", import.meta.url), "utf8"), vm.createContext({ window, atob }));
const { matrix } = window.RideGL;
const ref = JSON.parse(fs.readFileSync(new URL("replay_camera_ref.json", import.meta.url), "utf8"));

// where the matrix puts a world point, in the pixels of a width x height canvas
function pixel(m, p, width, height) {
  const c = [0, 1, 3].map((r) => m[r] * p[0] + m[4 + r] * p[1] + m[8 + r] * p[2] + m[12 + r]);
  return [((c[0] / c[2] + 1) / 2) * width, ((1 - c[1] / c[2]) / 2) * height];
}

for (const [width, height] of [[1280, 720], [2556, 1179], [1024, 768]]) {
  test(`same pixels as Python on a ${width} x ${height} canvas`, () => {
    const s = Math.min(width / 1280, height / 720);
    for (const c of ref.cases) {
      const { m } = matrix(c.R, c.pos, c.K, width, height);
      c.points.forEach((p, i) => {
        const [u, v] = pixel(m, p, width, height), [u0, v0] = c.pixels[i];
        // the 1280 x 720 picture sits in the middle of the canvas
        const want = [(width - 1280 * s) / 2 + u0 * s, (height - 720 * s) / 2 + v0 * s];
        assert.ok(Math.hypot(u - want[0], v - want[1]) < 0.1, `${[u, v]} vs ${want}`);
      });
    }
  });
}
