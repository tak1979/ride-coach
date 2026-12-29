// node --test web/tests
// web/replay-export.js: which frames of the ride go into the video
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";

const window = {};
vm.runInContext(fs.readFileSync(new URL("../replay-export.js", import.meta.url), "utf8"), vm.createContext({ window, setInterval, clearInterval }));
const { frames, guard } = window.RideExport;

test("60 frames a second become 30, from the first to the last", () => {
  assert.deepEqual([...frames(7, 1 / 60)], [0, 2, 4, 6]);
  assert.equal(frames(2817, 1 / 60).length, 1409);
  assert.equal(frames(2817, 1 / 60).at(-1), 2816);
  assert.deepEqual([...frames(1, 1 / 60)], [0]);
});

const never = () => new Promise(() => {});
const fast = { limit: 40, step: 5, hidden: () => false };

test("an encoder that never answers: the stop button gets out, and so does the time limit", async () => {
  assert.equal(await guard(Promise.resolve(), () => false, fast), true);
  assert.equal(await guard(never(), () => true, fast), false);
  await assert.rejects(guard(never(), () => false, fast), /進まなく/);
  await assert.rejects(guard(Promise.reject(new Error("boom")), () => false, fast), /boom/);
});

test("time with the page hidden does not count", async () => {
  let hidden = true, done = false;
  const waiting = guard(never(), () => false, { ...fast, hidden: () => hidden });
  waiting.catch(() => { done = true; });
  await new Promise((r) => setTimeout(r, 100));
  assert.equal(done, false);
  hidden = false;
  await assert.rejects(waiting, /進まなく/);
});
