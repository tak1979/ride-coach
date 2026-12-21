# web/ — スマホ用の解析ページ（GitHub Pages）

Drogger の `*_dlogLap.dat.csv` を選ぶと、ブラウザの中だけで解析して 4 ページのレポートを出す PWA。
サーバーはなく、CSV は外に送らない。解析は `analysis/ride_report/` の Python をそのまま Pyodide（ブラウザ内の Python）で動かす。

| ファイル | 役割 |
| --- | --- |
| `index.html` / `app.js` | 画面と動き。走行の保存（IndexedDB）、設定、結果表示、コピー用テキスト、バックアップ |
| `scrub.js` | 結果ページのシークバー（周内の時間）。図の上の時刻カーソルと、その時刻の値の表示 |
| `sw.js` | オフライン用のキャッシュと、Android の共有（Web Share Target）の受け口 |
| `manifest.webmanifest` | ホーム画面に追加するための設定。CSV の共有先として出る |
| `build_site.py` | Pages に載せる一式（`_site/`）を組み立てる。`analysis/ride_report/*.py`・`vehicles/`・`riders/`・`teachers/`（組み込みの教師データ）・アイコン・日本語フォント（M PLUS 1p、OFL。ビルド時にダウンロードしリポジトリには入れない）を集める |

## 使い方（利用者）
1. ページを開き、ホーム画面に追加する（バックアップの書き出しをこまめに）。
2. 「走行を選ぶ」で CSV を選ぶ。Android では CSV を共有 → ride-coach でも渡せる（ホーム画面に追加した後）。
   一覧の「解析する」にチェックした走行（行をタップしても同じ）が解析の対象になる。
3. 車種・ライダー・見る周・比較先を選んで「解析する」。結果の下に ChatGPT へ貼るテキストが出る。

## シークバー（周内の時間）
- 解析結果の上に出るバーを動かすと、**解析した周のスタートからの時間**に合わせて、地図・速度・アクセル・横G・G-G・コーナーの各ページに時刻カーソルが出る（縦線＝距離の図、丸＝地図とG-G）。同じ時間の速度・回転数（ログにあるとき）・アクセル・横G・前後G・走行距離を、バーの下に出す。▶再生・±0.1秒ボタンもある。画像をタップした大きい表示にも同じバーが出る。
- 比較周（教師データ・同じ走行の別の周）は**同じ周内の時間**で読む（点線・白抜きの丸）。距離の図では、図が比較周を解析した周の長さに伸縮して描くのと同じ位置に出る。バーの下の「走行距離の差」は実際に走った距離の差（＋＝比較周のほうが先）。比較周のほうが短い周のとき、その周が終わった後は終わりの位置に薄く残る。
- 仕組み: `webapi.analyze` が、周の時刻ごとの値と、各ページの図の位置（SVG 上の枠・軸の範囲。`report._scrub`）を `scrub` として返し、`scrub.js` が SVG に重ねる。SVG 表示のときだけ（PNG・PDF には出ない）。ブラウザの外には何も送らず、計測（GoatCounter）にも載せない。
- 動画ページ（`video.html`）には「周内の時間」のバーがあり、動画の再生位置のバーと連動する（動く・動かす、どちらも）。対象は 4. で選んだ周（「動画の全部」のときは、いま動画が映している周）。

## 仕様の要点
- 車種は `vehicles/*.json`、ライダーは `riders/*.json`。ファイルを足して push すれば選択肢が増える。κ はライダー → 車種の順。
- 解析する走行は 1 本（走行の行の「解析する」チェックボックス、または行のタップ）。教師データも 1 本（「教師データ」チェックボックス）。どちらも別の走行にチェックすると前のチェックは外れる。比較先は「同じ走行の周」「教師データのベスト」「比較しない」から走行ごとに選ぶ。同じ走行に両方チェックすると比較先に教師データは出ず、画面に注意が出る。
- 走行データはブラウザ内に保存。永続化を要求し、バックアップ（JSON）の書き出し・読み込みと、未書き出しの警告がある。
- 外部に出る通信は、Pyodide の配信元（cdn.jsdelivr.net）の読み込みと、アクセス計測（GoatCounter、下記）だけ。走行データ・CSV は送らない。

## アクセス計測（GoatCounter）
- `analytics.js` の `GOATCOUNTER_CODE`（1 か所、現在 `takt1979`）が空なら、計測スクリプトを読み込まず、何も送らない。止めたいときは空にして push する。
- コードが入っていると、公式 `https://gc.zgo.at/count.js`（SRI 付き）を読み込み、`https://<コード>.goatcounter.com/count` へ送る。**外部の通信先が gc.zgo.at と goatcounter.com の 2 つ増える**。
- 数えるのは次の 2 つだけ。
  - ページを開いた回数（解析ページ・動画ページ。count.js の標準の動作）
  - 「解析する」を実行した回数（`analysis-run` という名前のイベント。中身なし）
- 送られる情報は GoatCounter が標準で集めるもの: 開いたページのアドレス（`?` 以降を含む）、ページ名、参照元、画面幅、ブラウザ・OS の種類。Cookie は使わない。走行データ・ラップタイム・ファイル名・車種などは載せない。
- GoatCounter の更新で `count.js` のハッシュが変わると、SRI のため読み込みが止まる（計測が止まるだけで、解析は動く）。`analytics.js` の中に更新手順がある。
- 動作確認: `node --test web/tests/analytics.test.mjs`

### 計測を始めた手順（記録。サイトコード `takt1979` は設定済み）
1. https://www.goatcounter.com/signup でサインアップ。**Site code**（例: `ride-coach`）がそのまま `https://ride-coach.goatcounter.com` の名前になる。小文字・数字・ハイフンだけ。メールアドレスとパスワードを決めて、届いた確認メールのリンクを開く。
2. `web/analytics.js` の `GOATCOUNTER_CODE = ""` にそのコードを入れて push（main への push で Pages が更新される）。
3. 自分の端末を数えたくない場合は、GoatCounter の Settings → Ignore IPs か、自分の端末のブラウザで `https://<サイト>/#toggle-goatcounter` を開く。

## ローカルで確かめる
```
python web/build_site.py _site       # フォントのダウンロードにネットワークが要る
python -m http.server -d _site 8000  # http://localhost:8000 を開く
```
`_site/` は Git に入れない。公開は `.github/workflows/pages.yml`（main への push で更新）。

## 公開の設定（一度だけ）
リポジトリの Settings → Pages → Build and deployment → Source を **GitHub Actions** にする。

# 動画ページ（video.html）— メーターを重ねた動画を作る

Insta360 GO 3 などの動画に、Drogger のログから速度・回転数・アクセル開度・横 G・コース図・周タイムを重ねた MP4 を、**パソコンの Chrome / Edge の中だけで**作る。動画もログも外には送らない。

| ファイル | 役割 |
| --- | --- |
| `video.html` / `video.js` | 画面と流れ（ログ選択 → 動画選択 → 時刻合わせ → 書き出し）。解析は Pyodide で `analysis/ride_report/video.py` を動かす |
| `videolib.js` | エンジン音と回転数での時刻合わせ（`syncByEngineSound`）と、時刻から値を引く `Telemetry` |
| `videodraw.js` | 画面の描画（`Overlay`）。レイアウトは作者の手元のオーバーレイ動画ツール（2082×1180）を 1920×1080 に合わせたもの |
| `vendor/` | 動画の読み書きに使う Mediabunny 1.66.8（MPL-2.0、改変なし。版・SHA-256・更新手順は `vendor/README.md`） |
| `tests/` | `videolib.test.mjs`（node）、`make_testdata.py` と `e2e_video.mjs`（実ブラウザの通し試験） |

## よっちさんの手順
1. GO 3 の動画をパソコンにコピーする（`DCIM/Camera01` の `.mp4`）。
2. Chrome か Edge で ride-coach を開き、上の「動画にメーターを重ねたオーバーレイ動画を作る」を押す（初回は準備に数十秒）。
3. 「① 走行ログ」で、保存済みの走行を選ぶか `…dlogLap.dat.csv` を選ぶ。車種を選ぶ。
4. 「② 動画」で動画を選ぶ。エンジン音と回転数で時刻合わせが自動で始まる。
5. 「③ 時刻合わせ」で、確かさの表示（高い／中／低い）を見る。再生して、メーターが音・走りに合っているか確かめる。ずれていたら「先へ／戻す」ボタンで直す。「低い」のときは音が入っている場所から合わせ直す。
6. 「④ 書き出す」で周を選び（前後に足す秒数・画質も選べる）「書き出す」。終わったら「動画を保存する」。

## 仕組みの要点
- 時刻合わせは 作者の手元の時刻合わせツールと同じ方法（16 kHz・スペクトログラムを周波数方向に白色化・回転数の 1〜8 次成分の和で採点、粗く 0.1 秒刻み→細かく 0.02 秒刻み）。ログの時刻 = 動画の時刻 + offset。GPS から出す値は 0.3 秒先を読む。
- 書き出しは Mediabunny の `Conversion`（WebCodecs で H.264、使えなければ VP9 / AV1）。音声は元のまま通す。
- 通し試験: `python web/tests/make_testdata.py DATA` → `python web/build_site.py SITE` → `node web/tests/e2e_video.mjs SITE DATA`（Playwright と ffmpeg が要る。Pyodide の読み込みにネットワークが要る）。
- コーナー番号: 登録したコース（桶川フルコース＝公式番号 1〜10、トミン A＝コントロールラインから順の暫定 1〜4）は、GPS の位置で自動的に見つけ、動画の地図に番号の箱を出す。PDF・AI 用テキストのコーナー番号も、速度が下がりきった点に一番近い登録コーナーの番号になる（45 m 以内。近くに無い点は「?」）。登録は `analysis/ride_report/courses.py` の `COURSES` に足す。コースが見つからないログは、従来どおり走った順の番号。
- できていないこと: 教師との差の表示、Rpm 列が無いログでの時刻合わせ。
