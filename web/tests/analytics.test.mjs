// node --test web/tests
// web/analytics.js: コード未設定なら何も読み込まない／設定すれば SRI 付きで count.js を読む／イベントは中身を持たない
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";

const SRC = fs.readFileSync(new URL("../analytics.js", import.meta.url), "utf8");

function run(code) {
  const appended = [], counted = [];
  const window = { goatcounter: { count: (v) => counted.push(v) } };
  const document = {
    head: { appendChild: (el) => appended.push(el) },
    createElement: () => ({ attrs: {}, setAttribute(k, v) { this.attrs[k] = v; } }),
  };
  const ctx = vm.createContext({ window, document, encodeURIComponent });
  // const は context のグローバルにならないので、コードだけ差し替えて実行する
  vm.runInContext(SRC.replace(/const GOATCOUNTER_CODE = "[^"]*";/, `const GOATCOUNTER_CODE = ${JSON.stringify(code)};`), ctx);
  return { appended, counted, window };
}

test("コード未設定なら計測スクリプトを読み込まない", () => {
  assert.match(SRC, /const GOATCOUNTER_CODE = "takt1979";/, "公開しているコード");
  assert.equal(run("").appended.length, 0);
});

test("設定すると公式 count.js を SRI 付きで 1 つだけ読み込む", () => {
  const { appended } = run("ride-coach");
  assert.equal(appended.length, 1);
  const s = appended[0];
  assert.equal(s.src, "https://gc.zgo.at/count.js");
  assert.match(s.integrity, /^sha384-[A-Za-z0-9+/]{64}$/);
  assert.equal(s.crossOrigin, "anonymous");
  assert.equal(s.attrs["data-goatcounter"], "https://ride-coach.goatcounter.com/count");
});

test("コードに変な文字があっても別のホストには送られない", () => {
  const { appended } = run("evil.com/x#");
  assert.match(appended[0].attrs["data-goatcounter"], /^https:\/\/evil\.com%2Fx%23\.goatcounter\.com\/count$/);
});

test("イベントは名前だけで、他の情報を載せない", () => {
  const { window, counted } = run("ride-coach");
  window.rideCoachCount("analysis-run");
  window.rideCoachCount("analysis-run", { lap: 61.2, file: "x.csv" });  // 余計な引数は無視される
  const one = { path: "analysis-run", title: "analysis-run", event: true };
  assert.equal(JSON.stringify(counted), JSON.stringify([one, one]));  // vm 内のオブジェクトは JSON で比べる
});

test("計測が無い・失敗しても例外を出さない", () => {
  const { window } = run("");
  window.goatcounter = undefined;
  window.rideCoachCount("analysis-run");
  window.goatcounter = { count() { throw new Error("blocked"); } };
  window.rideCoachCount("analysis-run");
});

test("app.js が数えるのは固定名 1 種類だけ", () => {
  const app = fs.readFileSync(new URL("../app.js", import.meta.url), "utf8");
  const calls = app.match(/rideCoachCount\(([^)]*)\)/g) || [];
  assert.deepEqual(calls, ['rideCoachCount("analysis-run")']);
});
