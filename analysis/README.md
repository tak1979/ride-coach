# gps-ride-report

バイクの GPS 走行ログ（CSV）から、ラップタイム・走行ライン・速度比較・G-G ダイアグラムをまとめた PDF レポートを作る小さなツールです。Windows / macOS / Linux で動きます。

Turn a motorcycle GPS ride log (CSV) into a PDF report: lap times, riding line coloured by speed, speed comparison with time gap, and a G-G diagram. Works on Windows, macOS and Linux. (English summary at the bottom.)

## できること

- 周回の分割（スタート/フィニッシュ地点を指定、またはロガーの周番号を使う）
- 遅い周（アウトラップ・ピット）と途中から記録された周は自動で比較から外す
- Drogger のログは、ロガーが測った周タイム（LapTime 列、1/1000 秒。周 N のタイムは周 N+1 の行にある）をそのまま使う。列が無い・0 のときは行の時刻の差
- 走行距離が全周の中央値と 5% 以上違う周（コースの一部を通っていない周・周回の区切りずれ）も、タイムに関係なく外す（表に「距離不足 542 m」のように理由を表示）
- ベストラップの走行ライン（色＝速度）
- ベストラップと比較周の速度・タイム差・スロットル開度（ログにあれば）
- G-G ダイアグラムとラップタイムの推移
- 日本語 / 英語のレポート

サンプル: [docs/sample_report.pdf](docs/sample_report.pdf)（架空のコースで作ったデータ）

## 使い方

Python 3.10 以上が必要です。

```bash
python -m venv .venv      # python が見つからないとき（Ubuntu など）は python3 -m venv .venv
# Windows（PowerShell）: .venv\Scripts\Activate.ps1   コマンドプロンプト: .venv\Scripts\activate.bat   macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt

# サンプルで試す（架空コース。スタート/フィニッシュは緯度0・経度0）
python tools/make_sample.py
python -m ride_report sample/sample_ride.csv --gate 0,0
```

自分のログで:

```bash
python -m ride_report my_logs/ride.csv --gate <緯度>,<経度> --title "○月○日 走行"
# 例: --gate 0.0012,0.0034 （スタート/フィニッシュラインの上の1点。地図アプリで長押しすると出ます）
```

| オプション | 意味 |
|---|---|
| `--gate LAT,LON` | スタート/フィニッシュ地点。ここを通るたびに周を区切る（南半球・西半球の負の値もそのまま書けます） |
| `--radius 15` | 地点を通過したとみなす半径 [m] |
| `--compare N` | ベストと比べる周（省略時は2番目に速い周） |
| `--preset generic / drogger` | CSV の列の形式（省略時は自動判定） |
| `--lang ja / en` | レポートの言語 |
| `-o out.pdf` | 出力先 |
| `--show-source` | レポートにログのファイル名を載せる（既定では載せない） |

`pip` は `python -m pip` の形で呼んでいます。Windows 11 では、venv の中の `pip.exe` が Smart App Control に止められることがあるためです（下の「困ったとき」）。

`--gate` を付けず、ログに周番号の列もない場合は、ログ全体を1本として描きます。`--gate` を付けても周が見つからないときは、ログがその地点に最も近づいた距離を表示するので、座標か `--radius` を見直してください。

入力の誤り（ファイルがない、列が足りない、`--compare` の周がない など）は `error: …` と表示して終了コード 2 で終わります。

## 入力する CSV

**generic**（どのロガーでも、列名をこれに合わせれば読めます）

| 列 | 必須 | 内容 |
|---|---|---|
| `time` | ✓ | 秒（数値）または日時の文字列 |
| `lat`, `lon` | ✓ | 緯度・経度 [度] |
| `speed_kmh` | | 速度 [km/h]。なければ位置から計算 |
| `throttle` | | スロットル開度 [%] |
| `rpm` | | エンジン回転数 |
| `lap` | | 周番号 |

**drogger**: Drogger 系ラップタイマーの `dlogLap.dat.csv`（`RunTime`, `Latitude`, `Longitude`, `Speed`, `Rpm`, `ThrottolePos`, `Lap`）。

ほかのロガー（RaceChrono、Qstarz など）は、列名を generic に合わせた CSV に変換してください。AI に「この CSV を generic 形式に変換して」と頼むのが早いです。

## 日本語フォント

レポートは OS に入っている日本語フォントを探して使います（Windows: Yu Gothic / Meiryo、macOS: Hiragino、Linux: Noto Sans CJK JP など）。見つからないときはエラーになるので、Noto Sans CJK JP を入れるか `--lang en` を使ってください。

## 困ったとき

- **`python` が見つからない**（Ubuntu など）: `python3 -m venv .venv` で作ってください。venv を有効にしたあとは `python` で動きます。Debian / Ubuntu で venv が作れないときは、`python3-venv` パッケージが必要です。
- **Windows の PowerShell で `Activate.ps1` が「スクリプトの実行が無効」で止まる**: Windows の既定の実行ポリシーのためです。`Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` を実行してから、もう一度 `.venv\Scripts\Activate.ps1` を実行してください（そのウィンドウの中だけ有効で、閉じれば元に戻ります）。コマンドプロンプトなら `.venv\Scripts\activate.bat` で止まりません。
- **Windows 11 で `pip.exe` が「アプリケーション制御ポリシーによってブロック」される**: `pip install …` ではなく `python -m pip install …` を使ってください。
- **Windows 11 で `import` が失敗する／メッセージなしで終わる**: Smart App Control が、ダウンロードしたばかりのライブラリの DLL を止めることがあります（止めるかどうかは毎回の判定で変わります）。もう一度実行してください。続くときは「Windows セキュリティ」→「アプリとブラウザーの制御」の Smart App Control を確認してください。

## 精度と限界

- G は GPS の位置と速度から計算した**推定値**です。約0.5秒の平滑化をかけるので、瞬間的なピークは小さめに出ます。
- 周の区切りは GPS の更新間隔（10Hz なら0.1秒）単位です。ロガー自身のラップタイムと**±0.1秒程度**ずれることがあります。
- ブレーキ操作はログにないので、減速 G はエンジンブレーキとブレーキの合計です。
- 比較周の距離は、ベストラップの距離に合わせて伸び縮みさせています（走行ラインの違いによる距離差は無視）。

## 位置情報の扱い

- レポートの地図は**スタート地点からの相対距離（m）**で描き、緯度経度は載せません。
- ログのファイル名（日付や場所が入りがち）も、`--show-source` を付けない限り載せません。
- それでもコースの形からサーキットは分かります。公道のログは、自宅や勤務先が分かる始点・終点を削ってから使ってください。
- 走行ログそのものは公開リポジトリや SNS に上げないでください（`.gitignore` で `my_logs/` を除外しています）。

## AI と使う

このリポジトリは、AI（Claude など）にコードを読ませて、自分のロガーの形式に合わせて直しながら使うことを想定しています。外部との通信はせず、依存は numpy・pandas・matplotlib だけです。実行する前に、中身を確認してください。

## テスト

```bash
python -m pip install pytest
python -m pytest -q
```

## License

MIT（[LICENSE](LICENSE)）

---

### English summary

```bash
python -m pip install -r requirements.txt
python tools/make_sample.py                         # synthetic log on a made-up track at lat 0, lon 0
python -m ride_report sample/sample_ride.csv --gate 0,0 --lang en
```

On Windows 11, use `python -m pip` (Smart App Control may block the venv's `pip.exe`), and in PowerShell run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` if `.venv\Scripts\Activate.ps1` is refused. On Linux, use `python3 -m venv .venv` if there is no `python`.

Input: a CSV with `time` (seconds or datetime), `lat`, `lon`, and optionally `speed_kmh`, `throttle`, `rpm`, `lap`; or a Drogger `dlogLap.dat.csv`. Laps are split at a start/finish point (`--gate LAT,LON`) or by the logger's lap column. Slow laps (out-lap, pit) and partial laps are excluded from comparisons. The map shows metres from the start point, not latitude/longitude. G forces are estimates from GPS (smoothed, so peaks read low).
