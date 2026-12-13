# riders/

ライダーごとの上書き設定。ファイルが無い、または `lean_kappa` が無いライダーは、車種ファイル (`vehicles/*.json`) の `lean_kappa` (YZ250F 2020 は 0.48) を使う。

| キー | 意味 |
| --- | --- |
| name | 識別名 (実名・個人情報は入れない) |
| vehicle | 車種ファイルの名前 (拡張子なし) |
| lean_kappa | このライダーの κ。省略すると車種の値 |

参照の順は ライダー → 車種 (`analysis/ride_report/gearing.py` の `resolve_kappa`)。
実際のログ・住所・座標はここに置かない。
