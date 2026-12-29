// node --test web/tests
// web/replay-pose.js: the vertices of bike and rider, against reference values for made-up poses
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";

const window = {};
vm.runInContext(fs.readFileSync(new URL("../replay-pose.js", import.meta.url), "utf8"), vm.createContext({ window, atob }));
const P = window.RidePose;
const read = (p) => JSON.parse(fs.readFileSync(new URL(p, import.meta.url), "utf8"));
const model = read("../replay-model.json"), ref = read("replay_pose_ref.json");
const array = (s, T) => { const b = Buffer.from(s, "base64"); return new T(Uint8Array.from(b).buffer); };

for (const level of ["self", "ghost"]) {
  test(`${level}: same vertices as the reference, within 1 mm`, () => {
    const m = P.makeModel(model, level);
    const out = new Float32Array(m.nVerts * 3);
    let worst = 0;
    for (const c of ref.cases) {
      const { miss } = m.vertices(c.q, c.phi, c.pitch, c.x, c.y, c.yaw, out);
      const want = array(c.verts[level], Int16Array);
      assert.equal(want.length, out.length);
      for (let i = 0; i < m.nVerts; i++) {
        const d = Math.hypot(out[3 * i] - c.x - want[3 * i] * ref.unit, out[3 * i + 1] - c.y - want[3 * i + 1] * ref.unit,
          out[3 * i + 2] - want[3 * i + 2] * ref.unit);
        worst = Math.max(worst, d);
      }
      assert.ok(Math.abs(miss - c.miss) < 1e-6, `reach ${miss} vs ${c.miss}`);
    }
    assert.ok(worst < 0.001, `vertex off by ${(worst * 1000).toFixed(3)} mm`);
  });
}

for (const level of ["self", "ghost"]) {
  test(`${level}: same triangles and colours as the reference`, () => {
    const m = P.makeModel(model, level), f = ref.faces[level], c = ref.cases[f.case];
    const out = new Float32Array(m.nVerts * 3);
    m.vertices(c.q, c.phi, c.pitch, 0, 0, c.yaw, out);
    const want = array(f.corners, Int16Array), color = array(f.color, Uint8Array);
    assert.equal(want.length, m.faces.length * 3);
    for (let i = 0; i < m.faces.length; i++) {
      for (let k = 0; k < 3; k++) assert.ok(Math.abs(out[3 * m.faces[i] + k] - want[3 * i + k] * ref.unit) < 0.001, `corner ${i}`);
    }
    assert.deepEqual([...m.colors], [...color]);
    assert.equal(m.parts.length, m.faces.length / 3);
    assert.ok(m.parts.every((p) => p < m.partNames.length));
  });
}

test("helmet view: same triangles and colours as the reference (liner in, own head, body and legs out)", () => {
  const m = P.makeModel(model, "self").helmet, f = ref.faces.helmet, c = ref.cases[f.case];
  const out = new Float32Array(m.nVerts * 3);
  m.vertices(c.q, c.phi, c.pitch, 0, 0, c.yaw, out);
  const want = array(f.corners, Int16Array), color = array(f.color, Uint8Array);
  assert.equal(want.length, m.faces.length * 3);
  for (let i = 0; i < m.faces.length; i++) {
    for (let k = 0; k < 3; k++) assert.ok(Math.abs(out[3 * m.faces[i] + k] - want[3 * i + k] * ref.unit) < 0.0011, `corner ${i}`);
  }
  assert.deepEqual([...m.colors], [...color]);
});

test("helmet view: the camera is where Python puts it, within 1 mm", () => {
  const m = P.makeModel(model, "self");
  for (const c of ref.cases) {
    const got = m.eye(c.q, c.phi, c.pitch, c.x, c.y, c.yaw, ref.mount);
    assert.ok(Math.hypot(...got.map((v, k) => v - c.eye[k])) < 0.001, `${got} vs ${c.eye}`);
  }
});

test("the reference poses include ones the arms or legs cannot reach", () => {
  assert.ok(ref.cases.some((c) => c.miss > 0) && ref.cases.some((c) => c.miss === 0));
});
