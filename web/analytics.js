// アクセス計測（GoatCounter）。設定はこの 1 か所だけ。
// GOATCOUNTER_CODE が空なら、計測スクリプトは読み込まず、外へは何も送らない。
// 送るのは「ページを開いた回数」と「解析を実行した回数」だけ（走行データ・ラップタイム・ファイル名は一切載せない）。
const GOATCOUNTER_CODE = "takt1979";   // → https://takt1979.goatcounter.com/count に送る（空にすると計測を止める）

// 公式 count.js（https://gc.zgo.at/count.js）の SRI。count.js が更新されると読み込みが止まる（計測だけ止まり、解析は動く）。
// その場合は新しい count.js のハッシュに差し替える: curl -s https://gc.zgo.at/count.js | openssl dgst -sha384 -binary | openssl base64 -A
const COUNT_JS_SRC = "https://gc.zgo.at/count.js";
const COUNT_JS_SRI = "sha384-2UjvVpptg4JlEVgJI2PdscrjOjPcil/4F1ZvIMJ81CShQnEDSlPI+l4PfogvTLYi";

(function () {
  if (!GOATCOUNTER_CODE) return;
  // クリック計測（data-goatcounter-click）は使わない
  window.goatcounter = Object.assign(window.goatcounter || {}, { no_events: true });
  const s = document.createElement("script");
  s.async = true;
  s.src = COUNT_JS_SRC;
  s.integrity = COUNT_JS_SRI;
  s.crossOrigin = "anonymous";
  s.setAttribute("data-goatcounter", `https://${encodeURIComponent(GOATCOUNTER_CODE)}.goatcounter.com/count`);
  document.head.appendChild(s);
})();

// 回数だけ数えるイベント。名前は固定の短い文字列だけを渡すこと（データを載せない）。
window.rideCoachCount = function (name) {
  try {
    if (window.goatcounter && typeof window.goatcounter.count === "function") {
      window.goatcounter.count({ path: name, title: name, event: true });
    }
  } catch (e) { /* 計測の失敗で解析を止めない */ }
};
