# web/ — スマホ用の解析ページ（GitHub Pages）

Drogger の `*_dlogLap.dat.csv` を選ぶと、ブラウザの中だけで解析して 4 ページのレポートを出す PWA。
サーバーはなく、CSV は外に送らない。解析は `analysis/ride_report/` の Python をそのまま Pyodide（ブラウザ内の Python）で動かす。

| ファイル | 役割 |
| --- | --- |
| `index.html` / `app.js` | 画面と動き。走行の保存（IndexedDB）、設定、結果表示、コピー用テキスト、バックアップ |
| `sw.js` | オフライン用のキャッシュと、Android の共有（Web Share Target）の受け口 |
| `manifest.webmanifest` | ホーム画面に追加するための設定。CSV の共有先として出る |
| `build_site.py` | Pages に載せる一式（`_site/`）を組み立てる。`analysis/ride_report/*.py`・`vehicles/`・`riders/`・`teachers/`（組み込みの教師データ）・アイコン・日本語フォント（M PLUS 1p、OFL。ビルド時にダウンロードしリポジトリには入れない）を集める |

## 使い方（利用者）
1. ページを開き、ホーム画面に追加する（バックアップの書き出しをこまめに）。
2. 「走行を選ぶ」で CSV を選ぶ。Android では CSV を共有 → ride-coach でも渡せる（ホーム画面に追加した後）。
   一覧の「解析する」にチェックした走行（行をタップしても同じ）が解析の対象になる。
3. 車種・ライダー・見る周・比較先を選んで「解析する」。結果の下に ChatGPT へ貼るテキストが出る。

## 仕様の要点
- 車種は `vehicles/*.json`、ライダーは `riders/*.json`。ファイルを足して push すれば選択肢が増える。κ はライダー → 車種の順。
- 解析する走行は 1 本（走行の行の「解析する」チェックボックス、または行のタップ）。教師データも 1 本（「教師データ」チェックボックス）。どちらも別の走行にチェックすると前のチェックは外れる。比較先は「同じ走行の周」「教師データのベスト」「比較しない」から走行ごとに選ぶ。同じ走行に両方チェックすると比較先に教師データは出ず、画面に注意が出る。
- 走行データはブラウザ内に保存。永続化を要求し、バックアップ（JSON）の書き出し・読み込みと、未書き出しの警告がある。
- 外部に出る通信は Pyodide の配信元（cdn.jsdelivr.net）の読み込みだけ。

## ローカルで確かめる
```
python web/build_site.py _site       # フォントのダウンロードにネットワークが要る
python -m http.server -d _site 8000  # http://localhost:8000 を開く
```
`_site/` は Git に入れない。公開は `.github/workflows/pages.yml`（main への push で更新）。

## 公開の設定（一度だけ）
リポジトリの Settings → Pages → Build and deployment → Source を **GitHub Actions** にする。
