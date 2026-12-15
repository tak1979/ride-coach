# ktm690smcr.json の値の出典

| 値 | 内容 | 出典 |
| --- | --- | --- |
| primary_ratio 2.194 | 一次減速比 79/36 | [bikez 2019 690 SMC R](https://bikez.com/motorcycles/ktm_690_smc_r_2019.php) (36:79)。過去の解析でも同じ |
| gear_ratios 2 速 1.75・3 速 1.333 | 28/16・28/21 | 過去の解析で 690 Duke の取扱説明書から取った値 (SMC R と同じ LC4 エンジンとみなした)。SMC R 自身の数字は Web で**見つからず** |
| gear_ratios 1 速 2.451・4 速 1.093・5 速 0.933・6 速 0.800 (**推定**) | | 過去の解析の仮の rpm_per_kmh から逆算しただけの値。根拠なし |
| final 15 / 42 (**推定**) | 前 15T・後 42T (2.8) | 過去に解析した車載動画の説明欄。公開の諸元は 16/40 (2.5) ([motorcyclespecs 2012](https://www.motorcyclespecs.co.za/model/ktm/ktm_690smc-r%2012.htm)・[MCNews 2019](https://www.mcnews.com.au/2019-ktm-690-smc-r/)) で食い違う |
| rear_tire 160/60-17 | 後輪タイヤサイズ | [bikez 2019](https://bikez.com/motorcycles/ktm_690_smc_r_2019.php)・[cyclechaos](https://cyclechaos.com/wiki/KTM_690_SMC_R) |
| rear_tire_circumference_m 1.93 (**推定**) | | 過去の解析の値。160/60-17 の公称の計算では 1.96m |
| rpm_per_kmh `[135.7, 96.9, 73.8, 60.5, 51.7, 44.3]` | 1000/60 × 2.194 × 変速比 × 42/15 ÷ 1.93 ÷ 0.9587 | 過去の解析と同じ値。**根拠があるのは 2・3 速だけ** (0.9587 は 1 周の距離に合わせる係数) |
| rev_limit 9,000 (**推定**) | レブリミット | 不明。回転計の目盛りは 10,000 まで (過去の解析)。最高出力 74PS / 8,000rpm ([MCNews 2019](https://www.mcnews.com.au/2019-ktm-690-smc-r/)、[1000PS](https://www.1000ps.com/en-us/model/6995/ktm-690-smc-r/2019) は 7,500rpm) |
| shift_rpm 8,000 / usable_rpm_range `[6500, 8500]` (**推定**) | | 最大トルク (約 6,500rpm)〜最高出力の回転に置いた仮の値 |
| lean_kappa 0.48 (**推定**) | κ の初期値 | YZ250F と同じ仮の値。過去の解析は車速を回転数から作っていたので κ を使っておらず、合わせた値はない。160/60-17 の断面の丸みから出す幾何の値は 約 0.26 |

## 公開の諸元 (16/40) の場合

16/40・外周 1.96m で計算すると 2 速が 約 82 rpm/(km/h) で、上の 96.9 より 約 16% 小さい。どちらが実車に合うかは、回転数のあるログ (直立の区間の 回転数÷車速) で確かめる。
