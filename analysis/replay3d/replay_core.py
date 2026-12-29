"""追走映像の「下ごしらえ」の計算。PC の chase.py と、ブラウザ版（Pyodide）が同じこのファイルを使う。

- 依存は numpy・pandas・scipy だけ。cv2・個人の置き場所・人名は持ち込まない
- 依存の向きは「ほかのファイル → このファイル」の一方向。ファイルの読み込みは呼ぶ側がする（read_log を除く）
- 引数は表（DataFrame）と辞書。路面の距離の画像は呼ぶ側が作って渡す（PC は ghost.py・line_fix.py）

座標はコースの origin から東 x・北 y・上 z [m]。60Hz と書いた量は load_track の格子 tg に並ぶ。
"""
import json
import struct
import zlib

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.interpolate import CubicSpline, PchipInterpolator
from scipy.ndimage import gaussian_filter1d, maximum_filter1d
from scipy.sparse.linalg import spsolve

R0 = 6371000.0
G = 9.81
SPEED_LAG = 0.3    # [s] GPS 速度の遅れ
PACE_SIGMA = 0.7   # [s] ライン上の進み方を、位置に合わせ直すゆっくりさ
GPS_LAG = 0.3      # GPS（位置・速度）は ECU（回転数・開度）より約 0.3 秒遅れる（docs/ノウハウ.md）
THR_CLOSED, THR_FULL = 10, 0.8  # 閉じている：開度 10% 未満。全開付近：ログの最大値の 80% 以上
SENSOR = (0.26, 1.09)           # Drogger の位置（ハンドル中央）：前後の接地点の中央から前へ・路面から上へ [m]
PITCH_PER_G = 4.0               # 前後G 1 あたりの車体の前後の傾き [度]（見た目用の値。減速で前が沈む）
TYRE_CROWN = 0.065              # タイヤ断面の丸み。傾けても路面に沈まないように持ち上げる
SIGNED = ("pelvis_in", "pelvis_roll", "pelvis_yaw", "torso_roll", "torso_yaw", "head_yaw")
MIN_CORNER_GAP = 40.0  # [m] これより近いコーナーの間では区切らない
BLEND = 1.5            # [s] 区間の切り替えで、ゴーストを飛ばさずに寄せる時間
HALF = 36              # 横の補正をならす半幅（60Hz で 0.6 秒）
MAX_OUT = 2.5          # これ以上離れた点は GPS の乱れとみなし、この量までしか引き戻さない [m]
MAX_BANK = np.radians(60)



def rot(roll=0.0, pitch=0.0, yaw=0.0):
    """度。roll＋＝左へ傾く、pitch＋＝前へ倒れる、yaw＋＝左を向く。"""
    r, p, y = np.radians([-roll, pitch, yaw])
    cr, sr, cp, sp, cy, sy = np.cos(r), np.sin(r), np.cos(p), np.sin(p), np.cos(y), np.sin(y)
    return (np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]]) @ np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]])
            @ np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]]))


# ---------------------------------------------------------------- ヘルメット視点
# 頭の中心から見たカメラの位置 [前, 左, 上] m。あご付近と仮定（実測なし）。道路の縁だけでは決まらず、
# 自由にすると頭の後ろへ逃げるので、この値に固定する
MOUNT0 = np.array([0.16, 0.05, -0.07])

# 横向きのヘルメット視点（chase.py --view helmet --wide と、ブラウザ版）
WIDE_F = 400.0                 # 焦点距離 [px]（1280×720、横の画角 約 116°。歪みなし）
WIDE_MOUNT = (0.0, 30.0, 0.0)  # カメラの付き方：傾き・下向き・左向き [度]


# 2026-11-29 の車載映像（ヘルメットカメラ）の 1 周で決めた値。他の走行では未確認
SIMPLE = dict(ahead_s=3.0, gain=0.25,      # 本人の 3 秒先の位置の方へ、進行方向から 25% だけ首を向ける
              roll=0.4,                    # 頭の傾き＝車体のバンク角の 40%
              tau=0.4,                     # なめらかにする時定数 [s]
              mount=(2.0, 36.0, 20.0))     # カメラの付き方：傾き・下向き・左向き [度]。このカメラの値で、正面向きにするなら左向きを 0


def simple_head(t, tg, x, y, phi, p=SIMPLE):
    """時刻 t（等間隔）のカメラの回転（世界座標、camera と同じ流儀）。(tg, x, y) はログの走行位置、phi は t の車体バンク角 [rad]。"""
    xy = lambda tt: np.column_stack([np.interp(tt, tg, x), np.interp(tt, tg, y)])
    d = xy(t + 0.1) - xy(t - 0.1)
    head = np.arctan2(d[:, 1], d[:, 0])
    still = np.hypot(*d.T) < 0.4  # ほぼ停車（0.2 秒で 0.4m ＝ 2m/s 未満）
    if not still.all():  # 停車から始まる区間は、動き出した向きで埋める
        head[:np.argmin(still)] = head[np.argmin(still)]
    for j in range(1, len(t)):  # 途中で止まっている間は、直前の向きのまま
        if still[j]:
            head[j] = head[j - 1]
    ahead = xy(t + p["ahead_s"]) - xy(t)
    turn = np.angle(np.exp(1j * (np.arctan2(ahead[:, 1], ahead[:, 0]) - head)))
    turn[np.hypot(*ahead.T) < 3] = 0  # ログの末尾や停車中は、首を回さない

    def smooth(v):  # 一次遅れを前向きと後ろ向きにかけて、遅れを出さない
        a, v = 1 - np.exp(-(t[1] - t[0]) / p["tau"]), v.copy()
        for j in range(1, len(v)):
            v[j] = a * v[j] + (1 - a) * v[j - 1]
        for j in range(len(v) - 2, -1, -1):
            v[j] = a * v[j] + (1 - a) * v[j + 1]
        return v

    yaw, roll = smooth(np.unwrap(head + p["gain"] * turn)), smooth(p["roll"] * phi)
    M = rot(*p["mount"])
    out = []
    for yw, rl in zip(yaw, roll):
        A = rot(roll=np.degrees(rl), yaw=np.degrees(yw)) @ M
        out.append(np.stack([-A[:, 1], -A[:, 2], A[:, 0]]))
    return np.array(out)


# ---------------------------------------------------------------- ログ
def read_log(path):
    return pd.read_csv(path)


def lap_times(d):
    """周ごとのラップタイム [秒]。LapTime 列は「次の周の行」に前の周のタイムが入る形式なので 1 つずらす。"""
    lt = d.groupby("Lap").LapTime.max()
    return {int(l): float(lt.get(l + 1, np.nan)) / 1000 for l in lt.index if l >= 0 and lt.get(l + 1, 0) > 0}


def best_lap(d, exclude=()):
    lt = {l: t for l, t in lap_times(d).items() if l not in exclude}
    return min(lt, key=lt.get)


def smooth(v, w):
    return np.convolve(np.pad(np.asarray(v, dtype=float), w // 2, mode="edge"), np.ones(w) / w, mode="valid")


def to_xy(lat, lon, origin):
    lat0, lon0 = origin
    x = np.radians(np.asarray(lon) - lon0) * R0 * np.cos(np.radians(lat0))
    y = np.radians(np.asarray(lat) - lat0) * R0
    return x, y


def load_lap(d, lap):
    """1 周分の行（50Hz）と、GPS が更新された行（10Hz）を返す。t は周の先頭からの秒。"""
    g = d[d.Lap == lap].copy().reset_index(drop=True)
    g["t"] = g.RunTime - g.RunTime.iloc[0]
    pos = g[g.Latitude != 0]
    upd = pos[(pos[["Latitude", "Longitude"]].diff().abs().sum(axis=1) > 0) | (pos.index == pos.index[0])]
    return g, upd


def build_reference(upd, origin):
    """基準周の GPS 軌跡を 0.5m 間隔の走行ラインにする。"""
    x, y = to_xy(upd.Latitude.values, upd.Longitude.values, origin)
    s = np.concatenate([[0], np.cumsum(np.hypot(np.diff(x), np.diff(y)))])
    grid = np.arange(0, s[-1], 0.5)
    return {"x": np.interp(grid, s, x), "y": np.interp(grid, s, y), "s": grid, "L": float(s[-1])}


def project(upd, ref, origin):
    """GPS 点を基準ライン上の距離 s に写す（周の始点・終点の折り返しを補正）。"""
    x, y = to_xy(upd.Latitude.values, upd.Longitude.values, origin)
    s = np.array([ref["s"][np.argmin((ref["x"] - px) ** 2 + (ref["y"] - py) ** 2)] for px, py in zip(x, y)])
    n, L = len(s), ref["L"]
    s[: n // 4][s[: n // 4] > 0.75 * L] -= L
    s[3 * n // 4:][s[3 * n // 4:] < 0.25 * L] += L
    return np.maximum.accumulate(s)


def corner_s(course, ref, origin):
    """コース定義のコーナー（緯度経度）を基準ライン上の距離に直す。"""
    out = []
    for c in course["corners"]:
        x, y = to_xy(c["lat"], c["lon"], origin)
        i = int(np.argmin((ref["x"] - x) ** 2 + (ref["y"] - y) ** 2))
        out.append((c["no"], float(ref["s"][i])))
    return out


def sector_bounds(cs, L):
    """セクター境界：隣り合うコーナーの中間点。S<n> は n コーナーを含む。"""
    s = [v for _, v in cs]
    return [0] + [int(round((s[i] + s[i + 1]) / 2)) for i in range(len(s) - 1)] + [int(L)]


def lateral_g(upd, origin, pos_w=7, yaw_w=5):
    """横G＝速度 × 進行方向の変化率。位置を 0.7 秒（7 点）、ヨーレートを 0.5 秒で平滑化。＋左／−右。"""
    t = upd.t.values if "t" in upd else upd.RunTime.values
    x, y = to_xy(upd.Latitude.values, upd.Longitude.values, origin)
    xs, ys = smooth(x, pos_w), smooth(y, pos_w)
    vx, vy = np.gradient(xs, t), np.gradient(ys, t)
    yaw = smooth(np.gradient(np.unwrap(np.arctan2(vy, vx)), t), yaw_w)
    return np.hypot(vx, vy) * yaw / G


def long_g(speed_kmh, t):
    """前後G。GPS 速度を 0.5 秒で平滑化して時間微分（減速はエンブレ＋ブレーキの合計）。"""
    vs = smooth(np.asarray(speed_kmh) / 3.6, 5)
    return smooth(np.gradient(vs, t), 3) / G


def align_lap(d, lap, ref, origin, grid):
    """1 周を基準ラインの距離 grid（1m）にそろえ、時刻・速度・開度・回転数・横G・前後G を返す。"""
    g, upd = load_lap(d, lap)
    s_gps = project(upd, ref, origin)
    t = upd.t.values
    ay = lateral_g(upd, origin)
    ax = long_g(upd.Speed.values, t)
    s_all = np.interp(g.t.values, t, s_gps)
    keep = np.concatenate([[True], np.diff(s_all) > 1e-6])
    return {
        "t": np.interp(grid, s_all[keep], g.t.values[keep]),
        "speed": np.interp(grid, s_gps, upd.Speed.values),
        "thr": np.interp(grid, s_all[keep], g.ThrottolePos.values[keep]),
        "rpm": np.interp(grid, s_all[keep], g.Rpm.values[keep]),
        "ay": np.interp(grid, s_gps, ay),
        "ax": np.interp(grid, s_gps, ax),
    }


def bank_angle(ay):
    """推定バンク角 [rad]＝atan(|横G|)。車体＋ライダーの重心を結ぶ線の傾き。タイヤ幅やライダーの姿勢（モタードの
    車体の押し下げ・ハングオフ）による車体そのものの傾きとの差は含まない。"""
    return np.arctan(np.abs(np.asarray(ay, dtype=float)))


def radius_factor(ay, kappa):
    """バンクしたときの後輪の転がり半径の比 r(φ)/r0 ＝ 1 − κ(1 − cosφ)。
    タイヤの断面を半径 ρ の円弧とみなすと、接地点が肩へ移った分だけ半径が ρ(1 − cosφ) 小さくなる（κ＝ρ/r0）。"""
    return 1 - kappa * (1 - np.cos(bank_angle(ay)))


def estimate_gear(rpm, speed_kmh, ay, rpm_per_kmh, kappa=0.0):
    """回転数 ÷ 車速から変速段を推定する。バンク中は転がり半径が小さくなり、同じ車速でも回転数が上がるので、
    比に r(φ)/r0 を掛けて直立相当に戻してから最も近い段を選ぶ。戻り値は (段 1〜, 最も近い段とのずれ)。"""
    k = np.asarray(rpm_per_kmh, dtype=float)
    ratio = np.asarray(rpm, dtype=float) / np.maximum(np.asarray(speed_kmh, dtype=float), 1) * radius_factor(ay, kappa)
    gi = np.argmin(np.abs(np.log(np.maximum(ratio, 1e-3)[:, None] / k[None, :])), axis=1)
    return gi + 1, ratio / k[gi] - 1


def throttle_class(thr, full):
    """開度の区分（uint8）：0 閉じている・1 パーシャル・2 全開付近。
    開度の読みは車両ごとに違う（最大 95〜104）ので、全開付近はそのログの最大値 full に対する割合で決める。"""
    thr = np.asarray(thr, float)
    c = np.ones(len(thr), np.uint8)
    c[thr >= THR_FULL * full] = 2
    c[thr < THR_CLOSED] = 0
    return c


def _thr_full(d):
    """そのログの開度の最大値（外れを除く）。回転数が記録されていないログは、全部の行から取る。"""
    on = d.ThrottolePos[d.Rpm > 0]
    return float(np.percentile(on if len(on) else d.ThrottolePos, 99.5))


def line_class(tr):
    """走行ラインの色の区分（60Hz の格子 tg 上）。開度は ECU、位置は GPS なので時刻をずらす。"""
    return throttle_class(np.interp(tr["tg"] - GPS_LAG, tr["ecu_t"], tr["thr"]), tr["thr_full"])


def load_track(d, origin, lap, pre, post, exclude=(), default_lap=None):
    """走行ログの表から 1 周（前後の余白つき）を 60Hz の走行ラインにする。lap が None なら default_lap か、ベストラップ。"""
    lt = lap_times(d)
    if not set(lt) - set(exclude):
        raise ValueError("周がありません（最初から最後まで記録した周が必要です）")
    if lap is None:
        lap = default_lap or best_lap(d, exclude)
    if lap not in lt:
        raise ValueError(f"{lap} 周目はありません")
    t0 = float(d.loc[d.Lap == lap, "RunTime"].iloc[0])
    t1 = t0 + lt[lap]

    pos = d[d.Latitude != 0]
    upd = pos[(pos[["Latitude", "Longitude"]].diff().abs().sum(axis=1) > 0)]
    upd = upd[(upd.RunTime > t0 - pre - 15) & (upd.RunTime < t1 + post + 5)]  # 追走カメラの助走ぶん前を含める
    t = upd.RunTime.values
    x, y = to_xy(upd.Latitude.values, upd.Longitude.values, origin)
    x, y = smooth(x, 3), smooth(y, 3)
    sx, sy = CubicSpline(t, x), CubicSpline(t, y)

    # 60Hz の細かい格子で弧長を作る（カメラを「走行ラインに沿って手前」に置くため）
    tg = np.arange(t[0], t[-1], 1 / 60)
    xg, yg = sx(tg), sy(tg)
    sg = np.concatenate([[0], np.cumsum(np.hypot(np.diff(xg), np.diff(yg)))])
    # GPS の位置と時刻のばらつきで、ラインに沿った速さが細かく揺れる（±20〜30 km/h。ゴーストとの距離が伸び縮みして見える）。
    # ラインの形は変えず、進み方は GPS 速度（約 0.3 秒遅れを戻す）の積分にして、位置とのずれは約 1 秒以上のゆっくりした分だけ合わせる
    v = np.interp(tg + SPEED_LAG, t, upd.Speed.values.astype(float)) / 3.6
    si = np.concatenate([[0], np.cumsum((v[1:] + v[:-1]) / 2 / 60)])
    sn = np.maximum.accumulate(si + gaussian_filter1d(sg - si, PACE_SIGMA * 60))
    xg, yg = np.interp(sn, sg, xg), np.interp(sn, sg, yg)
    sg = np.concatenate([[0], np.cumsum(np.hypot(np.diff(xg), np.diff(yg)))])
    vx, vy = np.gradient(xg, tg), np.gradient(yg, tg)
    yaw = np.unwrap(np.arctan2(vy, vx))
    ay = np.hypot(vx, vy) * gaussian_filter1d(np.gradient(yaw, tg), 0.25 * 60) / G  # 横G（＋左）

    ecu = d[(d.RunTime > tg[0] - 1) & (d.RunTime < tg[-1] + 1)]
    ax = np.interp(tg, t, long_g(upd.Speed.values, t))  # 前後G（GPS 速度から。位置と同じ GPS なので時刻ずらし不要）
    return dict(lap=lap, t0=t0, t1=t1, laptime=lt[lap], tg=tg, x=xg, y=yg, s=sg, yaw=yaw, ay=ay, ax=ax,
                ecu_t=ecu.RunTime.values, rpm=ecu.Rpm.values.astype(float), thr=ecu.ThrottolePos.values.astype(float),
                spd_t=ecu.RunTime.values, spd=ecu.Speed.values.astype(float),
                thr_full=_thr_full(d))


# ---------------------------------------------------------------- 車体と姿勢の動き
def heavy_smooth(v, dt, hz):
    """重い物の動きにする：3 階微分（急な力の変化）を抑える前後対称の平滑化。hz より速い揺れは付いてこない。遅れは出ない。"""
    v = np.asarray(v, float)
    n = len(v)
    if hz <= 0 or n < 8:
        return v.copy()
    D = sparse.eye(n, format="csc")
    for _ in range(3):
        D = D[1:] - D[:-1]
    return spsolve((sparse.eye(n) + D.T @ D / (2 * np.pi * hz * dt) ** 6).tocsc(), v)


def spring(target, dt, hz, zeta):
    """ばね・ダンパーで目標を追う（質量のある体の遅れ）。"""
    w, sub = 2 * np.pi * hz, 4
    h = dt / sub
    x, v, out = target[0], 0.0, np.empty(len(target))
    for i, u in enumerate(target):
        for _ in range(sub):
            v += h * (w * w * (u - x) - 2 * zeta * w * v)
            x += h * v
        out[i] = x
    return out


def tyre_paths(x, y, phi, dt, wheelbase=1.475, sensor=SENSOR, pitch=None):
    """ログの軌跡（＝ハンドル中央のセンサーが通った線）→ 車体の置き場所と、前後タイヤの接地点の軌跡。

    傾いた車体ではセンサーが接地点より内側にあるので、接地点は軌跡より (高さ−タイヤの丸み)×sin(バンク) だけ外側。
    車体の向きは「後輪は向いている方へ転がる」（滑りなし）で決める。x, y [m]・phi [rad、左が正]・pitch [rad、前下がりが正]。
    """
    xs, h = sensor
    pitch = np.zeros_like(phi) if pitch is None else pitch
    fwd_s, up_s = xs * np.cos(pitch) + h * np.sin(pitch), h * np.cos(pitch) - xs * np.sin(pitch)
    off, d = (up_s - TYRE_CROWN) * np.sin(phi), fwd_s + wheelbase / 2  # 横のずれ、後輪からセンサーまでの前後距離
    vx, vy = np.gradient(x, dt), np.gradient(y, dt)
    yaw = np.unwrap(np.arctan2(vy, vx))
    for _ in range(3):  # 横のずれの向きは車体の向きで決まるので、数回くり返して合わせる
        qx, qy = x + off * np.sin(yaw), y - off * np.cos(yaw)  # センサーの真横の、接地線上の点
        ux, uy = np.gradient(qx, dt), np.gradient(qy, dt)
        th, v = np.unwrap(np.arctan2(uy, ux)), np.hypot(ux, uy)
        yaw = np.empty_like(th)
        p = th[0]
        for i in range(len(th)):
            p = th[i] + (p - th[i]) * np.exp(-v[i] * dt / d[i])
            yaw[i] = p
    c, s = np.cos(yaw), np.sin(yaw)
    qx, qy = x + off * s, y - off * c
    rear = np.column_stack([qx - d * c, qy - d * s])
    front = rear + wheelbase * np.column_stack([c, s])
    mid, e = (rear + front) / 2, TYRE_CROWN * np.sin(phi)  # 車体の原点（傾ける軸）は、丸みのぶん接地点よりさらに外側
    return dict(x=mid[:, 0] + e * s, y=mid[:, 1] - e * c, yaw=yaw, rear=rear, front=front)


class PoseTable:
    """姿勢の表（poses/<名前>.json の中身 cfg）。"""

    def __init__(self, cfg):
        self.cfg = c = cfg
        self.bank = {k: PchipInterpolator(c["bank_deg"], v) for k, v in c["bank"].items()}
        self.acc = {k: PchipInterpolator(c["accel_g"], v) for k, v in c["accel"].items()}
        self.bmax, self.arange = c["bank_deg"][-1], (c["accel_g"][0], c["accel_g"][-1])

    def static(self, phi_deg, ax):
        """バンク角 [度]・前後G → 姿勢の値（配列可）。膝・肘は左右（_l/_r）に割り当て済み。"""
        phi_deg, ax = np.asarray(phi_deg, float), np.clip(ax, *self.arange)
        b, s = np.minimum(np.abs(phi_deg), self.bmax), np.sign(phi_deg)
        q = {k: f(b) + (self.acc[k](ax) if k in self.acc else 0.0) for k, f in self.bank.items()}
        for k in SIGNED:
            q[k] = q[k] * s
        for k in ("knee", "elbow"):
            i, o = q.pop(k + "_in"), q.pop(k + "_out")
            q[k + "_l"], q[k + "_r"] = np.where(s >= 0, i, o), np.where(s >= 0, o, i)
        return q

    def animate(self, phi_deg, ax, dt):
        """時系列 → 慣性付きの姿勢。部位ごとに、少し先のバンク角を目標にしてばねで追う。"""
        n, t = len(phi_deg), np.arange(len(phi_deg)) * dt
        out = {}
        for part, m in self.cfg["inertia"].items():
            if part == "説明":
                continue
            tgt = self.static(np.interp(t + m["lead_s"], t, phi_deg), np.interp(t + m["zeta"] / (np.pi * m["hz"]), t, ax))  # 前後G にはばねの遅れぶんだけ先読みして、G と同時に動かす
            for k, v in tgt.items():
                if k.startswith(part + "_"):
                    out[k] = spring(np.broadcast_to(v, n), dt, m["hz"], m["zeta"])
        return out


PATH_HZ = 1.0  # 通り道の平滑化 [Hz]。2Hz では GPS の細かい蛇行で車体の向きが震えた（ユーザー指摘 2026-12-29）


def motion(tr, cfg, wb, sensor, rider_on):
    """車体の動き（60Hz）。本人とゴーストで共通。cfg は roll_hz・bank_gain を持つ辞書。
    重い車体の慣性：GPS のノイズで傾きが細かく揺れないよう、全区間で平滑化する。0.8Hz は実動画（地平線の傾き）
    との相関が最大だった値。遅れは出ない（前後対称）。
    車体はセンサー（ハンドル中央）が軌跡を通るように置き、タイヤの接地点を求める"""
    phi60 = heavy_smooth(np.arctan(tr["ay"]), 1 / 60, cfg["roll_hz"])
    ax60 = heavy_smooth(tr["ax"], 1 / 60, 1.5)
    pitch60 = -PITCH_PER_G * ax60 if rider_on else 0 * ax60  # 加速で後ろ・減速で前が沈む
    ph = np.clip(cfg["bank_gain"] * phi60, -MAX_BANK, MAX_BANK)
    sx60, sy60 = (heavy_smooth(tr[k], 1 / 60, PATH_HZ) for k in ("x", "y"))
    tp = tyre_paths(sx60, sy60, ph, 1 / 60, wb, sensor, np.radians(pitch60))
    return dict(phi60=phi60, ax60=ax60, pitch60=pitch60, ph=ph, sx60=sx60, sy60=sy60, tp=tp)


# ---------------------------------------------------------------- 路面に合わせる
def road_shift(field, x, y, reach=4.0, step=0.25):
    """走行ログ（x, y [m]）を、路面に一番収まるように平行移動する量 [東, 北]。形は変えず、全体を動かすだけ。
    field は (路面からの距離の 2 乗の画像, 左下の座標, 1 画素 [m])。"""
    out2, lo, res = field
    h, w = out2.shape

    def cost(d):
        i = np.clip(((x + d[0] - lo[0]) / res).astype(int), 0, w - 1)
        j = np.clip(((y + d[1] - lo[1]) / res).astype(int), 0, h - 1)
        return out2[j, i].mean() + 1e-4 * (d[0] ** 2 + d[1] ** 2)  # 同じなら動かさない方を選ぶ

    g = np.arange(-reach, reach + 1e-6, step)
    return np.array(min(((dx, dy) for dx in g for dy in g), key=cost))


class RoadField:
    """横の補正で使う、路面の外にいる距離 dist と、ならした距離の傾き gx・gy の画像。"""

    def __init__(self, dist, gx, gy, lo, res):
        self.dist, self.gx, self.gy, self.lo, self.res = dist, gx, gy, lo, res

    def _cell(self, p):
        h, w = self.dist.shape
        i = np.clip(((p[:, 0] - self.lo[0]) / self.res).astype(int), 0, w - 1)
        j = np.clip(((p[:, 1] - self.lo[1]) / self.res).astype(int), 0, h - 1)
        return i, j

    def _dist(self, i, j):
        return self.dist[j, i]

    def _grad(self, i, j):
        return np.column_stack([self.gx[j, i], self.gy[j, i]])

    def raw(self, p):
        """点 p の、路面の外にいる距離 [m]（頭打ちにしない値）。"""
        return self._dist(*self._cell(p))

    def back(self, p):
        """点 p (n, 2) を路面へ戻すベクトル (n, 2)。路面の上なら 0。"""
        i, j = self._cell(p)
        g = self._grad(i, j)
        g /= np.maximum(np.linalg.norm(g, axis=1, keepdims=True), 1e-9)
        return -g * np.minimum(self._dist(i, j), MAX_OUT)[:, None]


DIR_STEPS = 65535  # 向きの刻み数。値 DIR_STEPS は「向きなし」


def pack_direction(gx, gy):
    """傾き (gx, gy) の画像 → 向きの番号（uint16）。大きさは要らない（back は向きだけ使う）。"""
    a = np.round((np.arctan2(gy, gx) + np.pi) / (2 * np.pi) * DIR_STEPS).astype(np.int64) % DIR_STEPS
    a[(gx == 0) & (gy == 0)] = DIR_STEPS
    return a.astype(np.uint16)


class QuantRoadField(RoadField):
    """コースファイルの距離場（uint16）をそのまま持つ RoadField。dist は unit [m] 単位、direction は
    pack_direction の番号。画像全体を実数に広げないので、iPhone でもメモリに入る。
    ならした距離を丸めて持つ形は、縁のすぐ外で向きがずれる（量子化の丸めが傾きより大きい）ので使わない。"""

    def __init__(self, dist, direction, unit, lo, res):
        self.dist, self.direction, self.unit, self.lo, self.res = dist, direction, unit, lo, res

    def _dist(self, i, j):
        return (self.dist[j, i] * self.unit).astype(np.float32)

    def _grad(self, i, j):
        d = self.direction[j, i]
        a = d * (2 * np.pi / DIR_STEPS) - np.pi
        return np.where((d == DIR_STEPS)[:, None], 0.0, np.column_stack([np.cos(a), np.sin(a)])).astype(np.float32)


def smooth_cover(v):
    """v（符号つきの必要量）を覆う、滑らかな補正量。片側だけなら必ず |v| 以上になる。"""
    sigma = HALF / 2.0
    pos, neg = (maximum_filter1d(np.maximum(sg * v, 0), 2 * HALF + 1) for sg in (1, -1))
    return gaussian_filter1d(pos - neg, sigma, truncate=HALF / sigma)


def fix_line(road, tr, tyres, iterations=6, tol=0.03):
    """タイヤが路面の外に出る区間だけ、tr（load_track の戻り値）を横に引き戻した複製と、要約を返す。
    tyres(tr) は {"rear": (n, 2), "front": (n, 2)} を返す関数（車体の置き方は呼ぶ側が決める）。"""
    yaw = gaussian_filter1d(tr["yaw"], 0.25 * 60)
    n = np.column_stack([-np.sin(yaw), np.cos(yaw)])  # 進行方向の左向き。補正はこの向きだけ
    delta = np.zeros(len(yaw))
    out = tr
    first = tyres(tr)
    on = (tr["tg"] >= tr["t0"]) & (tr["tg"] <= tr["t1"])
    raw_max = float(max(road.raw(first[k])[on].max() for k in ("rear", "front")))  # 補正前の一番大きい外れ（頭打ちにしない）
    for k in range(iterations):
        tp = first if k == 0 else tyres(out)
        br, bf = road.back(tp["rear"]), road.back(tp["front"])
        v = np.where((np.linalg.norm(br, axis=1) >= np.linalg.norm(bf, axis=1))[:, None], br, bf)
        need = (v * n).sum(1)
        need[np.abs(need) < tol] = 0
        if not need.any():
            break
        delta = np.clip(delta + smooth_cover(need), -MAX_OUT, MAX_OUT)  # 反復の合計で上限をかける
        x, y = tr["x"] + delta * n[:, 0], tr["y"] + delta * n[:, 1]
        s = np.concatenate([[0], np.cumsum(np.hypot(np.diff(x), np.diff(y)))])
        out = dict(tr, x=x, y=y, s=s, yaw=np.unwrap(np.arctan2(np.gradient(y), np.gradient(x))))
    tp = tyres(out)
    left = np.maximum(*(np.linalg.norm(road.back(tp[k]), axis=1) for k in ("rear", "front")))
    info = dict(raw_max_m=raw_max, max_m=float(np.abs(delta[on]).max()), moved=float((np.abs(delta[on]) > 0.2).mean()),
                left_max_m=float(left[on].max()), left=float((left[on] > 0.2).mean()))
    return out, info


# ---------------------------------------------------------------- 教師データ（ゴースト）のそろえ方
def gps_shift(ref, upd, origin):
    """ghost の周（upd）が基準ライン ref から平行にずれている量 (東, 北) [m]。
    横方向のずれだけを使い、外れ（実際のライン差）の影響を弱めた当てはめ。向きがいろいろなので 2 成分とも決まる"""
    s = project(upd, ref, origin)
    x, y = to_xy(upd.Latitude.values, upd.Longitude.values, origin)
    g = np.arange(0, ref["L"], 2.0)
    tx, ty = (np.gradient(ref[k]) for k in ("x", "y"))
    h = np.hypot(tx, ty)
    N = np.column_stack([np.interp(g, ref["s"], -ty / h), np.interp(g, ref["s"], tx / h)])
    lat = sum((np.interp(g, s, v) - np.interp(g, ref["s"], ref[k])) * N[:, i] for i, (v, k) in enumerate(((x, "x"), (y, "y"))))
    T = np.zeros(2)
    for _ in range(30):
        w = np.sqrt(1 / np.maximum(np.abs(lat - N @ T), 0.3))
        T = np.linalg.lstsq(N * w[:, None], lat * w, rcond=None)[0]
    return T


def gate_s(gates, ref, origin):
    """セクターの点（緯度・経度と通過する向き）が、基準ライン上の何 m 地点かを返す。
    向きが 60°以上違う所（隣を逆向きに走る区間）は除いて、一番近い点を取る。"""
    tx, ty = np.gradient(ref["x"]), np.gradient(ref["y"])
    heading = np.degrees(np.arctan2(tx, ty))
    out = []
    for g in gates:
        px, py = to_xy(np.array([g["lat"]]), np.array([g["lon"]]), origin)
        same = np.abs((heading - g["heading_deg"] + 180) % 360 - 180) < 60
        dist = np.where(same, np.hypot(ref["x"] - px, ref["y"] - py), np.inf)
        out.append(float(ref["s"][np.argmin(dist)]))
    return out


class Sync:
    """教師の走りを、本人の周のどの時刻で描くか。d・gd は走行ログの表、tr・gtr は load_track の戻り値、
    course はコース定義の辞書。align="lap" は周の先頭、"sector" は区間の入口ごとにそろえる。"""

    def __init__(self, d, tr, gd, gtr, align, course, origin):
        ref = build_reference(load_lap(d, tr["lap"])[1], origin)
        grid = np.arange(0, ref["L"], 1.0)
        self.s = np.append(grid, ref["L"])

        gd = gd.copy()
        self.shift = gps_shift(ref, load_lap(gd, gtr["lap"])[1], origin)  # GPS の位置はログごとに数 m ずれる
        east, north = self.shift
        on = gd.Latitude != 0
        gd.loc[on, "Longitude"] -= np.degrees(east / (R0 * np.cos(np.radians(origin[0]))))
        gd.loc[on, "Latitude"] -= np.degrees(north / R0)

        def times(data, t):
            a = align_lap(data, t["lap"], ref, origin, grid)
            return np.append(np.minimum(a["t"], t["laptime"]), t["laptime"])  # 終点はロガーのラップタイム
        self.ts, self.tg = times(d, tr), times(gd, gtr)
        if course.get("sector_gates"):
            self.bounds = np.array([0, *gate_s(course["sector_gates"], ref, origin), ref["L"]], float)
            assert align == "lap" or (np.diff(self.bounds) > 0).all(), f"sector_gates が周の順に並びません：{self.bounds}"
            self.names = [f"S{i + 1}" for i in range(len(self.bounds) - 1)]
        else:
            cs = corner_s(course, ref, origin)
            b = sector_bounds(cs, ref["L"])
            keep = [i for i in range(len(b)) if i in (0, len(b) - 1) or cs[i][1] - cs[i - 1][1] >= MIN_CORNER_GAP]
            self.bounds = np.array([b[i] for i in keep], float)
            self.bounds[-1] = ref["L"]
            self.names = [f"S{cs[i][0]}" if j - i == 1 else f"S{cs[i][0]}-{cs[j - 1][0]}" for i, j in zip(keep[:-1], keep[1:])]
        self.ts_b, self.tg_b = (np.interp(self.bounds, self.s, t) for t in (self.ts, self.tg))
        self.laptime, self.align = tr["laptime"], align

    def waiting(self, tau):
        """区間の境目で、ゴーストが先に着いて本人を待っている時刻かどうか（wait=True のとき）。"""
        return self._raw(tau) >= self._end(tau)

    def _section(self, tau):
        return np.clip(np.searchsorted(self.ts_b, tau, side="right") - 1, 0, len(self.ts_b) - 1)

    def _raw(self, tau):
        return tau + (self.tg_b - self.ts_b)[self._section(tau)]

    def _end(self, tau):
        """いまの区間の終わりにゴーストが着く時刻（ゴールのあとは無し）。"""
        return np.append(self.tg_b[1:], np.inf)[self._section(tau)]

    def ghost_time(self, tau, wait=False):
        """本人の周の経過時間 tau（60Hz の等間隔）→ ゴーストの周の経過時間。
        wait＝区間の境目で待つ（先に着いたら止まり、本人が着いた瞬間に並んで再出発する。
        遅れていたら、その瞬間に本人の位置へ進む）。False は区間の切り替えを BLEND 秒かけて寄せる。"""
        if self.align == "lap":
            return tau.copy()
        if wait:
            return np.minimum(self._raw(tau), self._end(tau))
        k = np.searchsorted(self.ts_b, tau, side="right") - 1
        # 周の前の助走にも最初の区間の量を使う（0 から始めると、スタート直後にゴーストが前へ飛び出す）
        off = (self.tg_b - self.ts_b)[np.clip(k, 0, len(self.tg_b) - 1)]
        n = max(int(round(BLEND / (tau[1] - tau[0]))), 1)
        return tau + np.convolve(np.pad(off, (n - 1, 0), mode="edge"), np.ones(n) / n, mode="valid")

    def gap(self, tau):
        """時刻 tau の差 (区間の番号, 秒)。＋は本人がゴーストより遅い。周の先頭でそろえるときの番号は -1。
        区間でそろえるときは、その区間に入ってからの差（ゴールのあとは最後の区間の差）。"""
        tau = min(max(tau, 0.0), self.laptime)
        delta = self.ts - self.tg
        here = np.interp(tau, self.ts, delta)
        if self.align == "lap":
            return -1, float(here)
        at = np.interp(self.bounds, self.s, delta)
        if tau >= self.laptime:
            return len(self.names) - 1, float(at[-1] - at[-2])
        k = min(max(int(np.searchsorted(self.ts_b, tau, side="right")) - 1, 0), len(self.names) - 1)
        return k, float(here - at[k])

    def status(self, tau):
        """画面に出す差の文。"""
        k, sec = self.gap(tau)
        if k < 0:
            return f"差 {sec:+.2f} 秒"
        at = np.interp(self.bounds, self.s, self.ts - self.tg)
        if tau >= self.laptime:
            return f"{self.names[-1]} {sec:+.2f} 秒　1 周 {at[-1]:+.2f} 秒"
        prev = f"　（前の {self.names[k - 1]} {at[k] - at[k - 1]:+.2f} 秒）" if k else ""
        return f"区間 {self.names[k]} {sec:+.2f} 秒{prev}"


# ---------------------------------------------------------------- カメラ
def look_at(C, T, roll, fov_deg, w, h):
    """位置 C から T を見るカメラ。戻り値は内部行列 K、世界→カメラの回転 R、平行移動 t（x 右・y 下・z 前）。"""
    f = T - C
    f /= np.linalg.norm(f)
    r = np.cross(f, [0, 0, 1.0])
    r /= np.linalg.norm(r)
    u = np.cross(r, f)
    # バイクに固定したカメラのように、左バンク（roll>0）でカメラも左へ傾く（画面の地平線は左が上がる）
    r, u = np.cos(roll) * r + np.sin(roll) * u, np.cos(roll) * u - np.sin(roll) * r
    R = np.stack([r, -u, f])  # OpenCV 流：x 右・y 下・z 前
    fx = (w / 2) / np.tan(np.radians(fov_deg) / 2)
    K = np.array([[fx, 0, w / 2], [0, fx, h / 2], [0, 0, 1.0]])
    return K, R, -R @ C


# ---------------------------------------------------------------- 1 周ぶんの下ごしらえ
def _tyres(cfg, car, rider_on):
    return lambda tr: motion(tr, cfg, car["wheelbase"], car["sensor"], rider_on)["tp"]


def _shift_to_road(tr, field):
    on = (tr["tg"] >= tr["t0"]) & (tr["tg"] <= tr["t1"])
    move = road_shift(field, tr["x"][on], tr["y"][on])
    return dict(tr, x=tr["x"] + move[0], y=tr["y"] + move[1]), move


def build(tr, ft, fps, cfg, car, field=None, road=None, table=None, rider_on=True):
    """本人の 1 周ぶんを、描くフレームの時刻の列 ft（ログの RunTime、間隔 1/fps）にそろえて作る。
    順番は 平行移動 → 横の補正 → 車体の動き → カメラ → 計器の値 → 姿勢。

    tr    load_track の戻り値
    cfg   roll_hz・bank_gain・follow・g_zoom・gap・min_follow・look・roll・roll_lag を持つ辞書
    car   wheelbase・sensor・rpm_per_kmh・kappa を持つ辞書
    field road_shift の距離の画像（None なら平行移動しない）
    road  RoadField（None なら横の補正をしない）
    table PoseTable（None なら姿勢を作らない）
    """
    fit = np.zeros(2)  # 走行ログを路面に合わせる平行移動 [東, 北]
    if field is not None:
        tr, fit = _shift_to_road(tr, field)
    tr_log, lf = tr, None  # ゴーストのそろえ方は、横の補正をする前の軌跡で決める
    if road is not None:
        tr, lf = fix_line(road, tr, _tyres(cfg, car, rider_on))

    tg, gain = tr["tg"], cfg["bank_gain"]
    I = lambda arr, tt: np.interp(tt, tg, arr)
    m = motion(tr, cfg, car["wheelbase"], car["sensor"], rider_on)
    phi60, ax60, pitch60, tp = (m[k] for k in ("phi60", "ax60", "pitch60", "tp"))
    phi_raw = np.clip(gain * np.arctan(I(tr["ay"], ft)), -MAX_BANK, MAX_BANK)
    phi = np.clip(gain * I(phi60, ft), -MAX_BANK, MAX_BANK)
    bx, by, byaw = I(tp["x"], ft), I(tp["y"], ft), I(tp["yaw"], ft)

    # カメラはフレーム列ごと平滑化する（GPS 10Hz のカクつきを隠す）
    if cfg["follow"]:
        # 減速でバイクがカメラに近づき、加速で離れる（前後G が目で分かるように）
        sc = I(tr["s"], ft) - cfg["follow"] - cfg["g_zoom"] * I(heavy_smooth(tr["ax"], 1 / 60, 0.6), ft)
    else:  # 同じ走行ラインを gap 秒遅れで走る追走者の位置（高速では遠く、ヘアピンでは近い＝実際の追走と同じ）
        sb = I(tr["s"], ft)
        sc = sb - np.maximum(sb - I(tr["s"], ft - cfg["gap"]), cfg["min_follow"])
    cx, cy = np.interp(sc, tr["s"], tr["x"]), np.interp(sc, tr["s"], tr["y"])
    tx, ty = (I((tr[k] + tp[k]) / 2, ft + cfg["look"]) for k in ("x", "y"))  # 上体（軌跡側）と接地点の間を見る
    sig = 0.15 * fps
    cx, cy, tx, ty = (gaussian_filter1d(v, sig) for v in (cx, cy, tx, ty))
    roll = gaussian_filter1d(cfg["roll"] * np.clip(gain * I(phi60, ft - cfg["roll_lag"]), -MAX_BANK, MAX_BANK), sig)

    axg = I(tr["ax"], ft)
    rpm = np.interp(ft - GPS_LAG, tr["ecu_t"], tr["rpm"])
    thr = np.interp(ft - GPS_LAG, tr["ecu_t"], tr["thr"])
    spd = np.interp(ft, tr["spd_t"], tr["spd"])
    gear, dev = estimate_gear(rpm, spd, np.tan(phi_raw / max(gain, 1e-6)), car["rpm_per_kmh"], car["kappa"])
    # 横向きの表示用のギヤ：閉じ気味や段の線に乗らない間は確定できないので、直前に確定したコマ last を指す
    sure = (thr >= 20) & (np.abs(dev) < 0.06)
    last = np.maximum.accumulate(np.where(sure, np.arange(len(ft)), -1))

    # ギヤの状態：0＝出せない、1＝確定、2＝直前に確定した値。速度が確定したときから大きく変わった後は、
    # シフトしたはずなので出さない（シフトダウンは検出できない）
    j = np.maximum(last, 0)
    near = (last >= 0) & (0.8 * spd[j] <= spd) & (spd <= 1.25 * spd[j])
    gear_state = np.where(sure, 1, np.where(near, 2, 0)).astype(np.uint8)
    gear_shown = np.where(gear_state > 0, gear[j], 0).astype(np.int8)

    heading = gaussian_filter1d(np.unwrap(byaw), 0.3 * fps)  # コース図の向き。細かい揺れで図が震えないようにならす

    pose, pitch = None, I(pitch60, ft)
    if table is not None:  # 体は部位ごとの慣性で追う
        pose = {k: I(v, ft) for k, v in table.animate(np.degrees(gain * phi60), ax60, 1 / 60).items()}

    return dict(tr=tr, tr_log=tr_log, fit=fit, line_fix=lf, motion=m,
                bx=bx, by=by, byaw=byaw, heading=heading, phi=phi, pitch=pitch, pose=pose,
                cx=cx, cy=cy, tx=tx, ty=ty, roll=roll,
                s=I(tr["s"], ft), ax=axg, ay=I(tr["ay"], ft), rpm=rpm, thr=thr, spd=spd, gear=gear, dev=dev, sure=sure,
                gear_state=gear_state, gear_shown=gear_shown)


def chase_camera(res, i, height, fov_deg, up, w, h):
    """i コマ目の追走カメラ（K, R, t）と位置 C。up は画面全体を上へ寄せる量 [px]。"""
    C = np.array([res["cx"][i], res["cy"][i], height])
    K, R, tv = look_at(C, np.array([res["tx"][i], res["ty"][i], 0.5]), res["roll"][i], fov_deg, w, h)
    K[1, 2] -= up
    return K, R, tv, C


def build_ghost(gtr, sync, ft, t0, cfg, car, field=None, road=None, table=None, rider_on=True, wait=False):
    """教師データ 1 周ぶんを、本人のフレームの時刻の列 ft にそろえて作る。t0 は本人の周の先頭、wait は区間の境目で待つ。
    field があるコースは、本人の線には寄せず、教師自身のログだけで路面に合わせる。無ければ本人の周との GPS のずれを戻す。"""
    tau = np.arange(ft[0], ft[-1] + 1 / 60, 1 / 60) - t0
    gt = gtr["t0"] + np.interp(ft - t0, tau, sync.ghost_time(tau, wait))  # 各フレームで描くゴーストの時刻
    if field is not None:
        gtr, move = _shift_to_road(gtr, field)
    else:
        move = -sync.shift
        gtr = dict(gtr, x=gtr["x"] + move[0], y=gtr["y"] + move[1])
    lf = None
    if road is not None:
        gtr, lf = fix_line(road, gtr, _tyres(cfg, car, rider_on))
    m = motion(gtr, cfg, car["wheelbase"], car["sensor"], rider_on)
    J = lambda v: np.interp(gt, gtr["tg"], v)
    pose = None
    if table is not None:
        pose = {k: J(v) for k, v in table.animate(np.degrees(cfg["bank_gain"] * m["phi60"]), m["ax60"], 1 / 60).items()}
    return dict(tr=gtr, move=move, line_fix=lf, motion=m, gt=gt,
                x=J(m["tp"]["x"]), y=J(m["tp"]["y"]), yaw=J(m["tp"]["yaw"]),
                phi=np.clip(cfg["bank_gain"] * J(m["phi60"]), -MAX_BANK, MAX_BANK), pitch=J(m["pitch60"]), pose=pose)


# ---------------------------------------------------------------- コースファイル
# 1 ファイル：b"RRC1" ＋ 見出しの長さ（uint32、リトルエンディアン）＋ 見出し（JSON）＋ 配列（zlib 形式で圧縮）
COURSE_MAGIC = b"RRC1"
COURSE_FORMAT = 1


def pack_course(info, arrays):
    """info（JSON にできる辞書）と arrays（名前 → numpy の配列）を、コースファイルの bytes にする。"""
    blobs, index, pos = [], {}, 0
    for name, a in arrays.items():
        a = np.ascontiguousarray(a)
        b = zlib.compress(a.astype(a.dtype.newbyteorder("<"), copy=False).tobytes(), 6)
        index[name] = dict(dtype=a.dtype.name, shape=list(a.shape), offset=pos, bytes=len(b))
        blobs.append(b)
        pos += len(b)
    head = json.dumps(dict(info, format=COURSE_FORMAT, arrays=index), ensure_ascii=False).encode()
    return COURSE_MAGIC + struct.pack("<I", len(head)) + head + b"".join(blobs)


def read_course(data, names=None):
    """コースファイルの bytes → (見出し, 名前 → 配列)。names を指定すると、その配列だけ展開する。
    版が違う・壊れているときは ValueError。"""
    if data[:4] != COURSE_MAGIC:
        raise ValueError("コースファイルではありません")
    try:
        n = struct.unpack("<I", data[4:8])[0]
        info = json.loads(bytes(data[8:8 + n]).decode())
        if info.get("format") != COURSE_FORMAT:
            raise ValueError(f"コースファイルの版が違います（{info.get('format')}。対応は {COURSE_FORMAT}）")
        arrays, base = {}, 8 + n
        for name, e in info["arrays"].items():
            if names is not None and name not in names:
                continue
            raw = zlib.decompress(bytes(data[base + e["offset"]:base + e["offset"] + e["bytes"]]))
            arrays[name] = np.frombuffer(raw, np.dtype(e["dtype"]).newbyteorder("<")).reshape(e["shape"])
    except (struct.error, zlib.error, KeyError, UnicodeDecodeError, json.JSONDecodeError) as ex:
        raise ValueError(f"コースファイルが壊れています（{type(ex).__name__}）") from ex
    return info, arrays


def course_fields(info, arrays):
    """コースファイル → (平行移動用の距離場, 横の補正の RoadField)。無いものは None。"""
    field = road = None
    if "shift_dist" in arrays:
        g = info["fields"]["shift"]
        d = arrays["shift_dist"].astype(np.float32) * np.float32(g["unit"])
        field = (d * d, np.array(g["lo"]), g["res"])  # uint16 のまま 2 乗すると桁があふれる
    if "line_dist" in arrays:
        g = info["fields"]["line"]
        road = QuantRoadField(arrays["line_dist"], arrays["line_dir"], g["unit"], np.array(g["lo"]), g["res"])
    return field, road


# ---------------------------------------------------------------- ブラウザへの受け渡し
NEEDED = ("Lap", "LapTime", "RunTime", "Latitude", "Longitude", "Speed", "Rpm", "ThrottolePos")
BROWSER_FPS = 60
HANDOFF_FORMAT = 1            # to_browser が返す値の版（コースファイルの版 COURSE_FORMAT とは別）
FULL_LAP = (0.85, 1.2)        # 走った距離がコースの中心線の何倍なら「1 周を走った」とみなすか


def lap_table(d, length_m):
    """周ごとの {time: ラップタイム, dist: 走った距離 [m], full: コースを 1 周走ったか}。
    ピットを通るなどでコースの一部を省いた周は速く見えるので、ベストラップの候補にしない。"""
    out = {}
    for lap, t in lap_times(d).items():
        g = d[d.Lap == lap]
        dist = float(np.sum(g.Speed.values[:-1] / 3.6 * np.diff(g.RunTime.values)))
        out[lap] = dict(time=float(t), dist=round(dist, 1), full=bool(FULL_LAP[0] * length_m <= dist <= FULL_LAP[1] * length_m))
    return out


def check_log(d, info):
    """走行ログがこの再生に使えるかを確かめる。使えなければ理由を ValueError で出す。"""
    missing = [c for c in NEEDED if c not in d.columns]
    if missing:
        raise ValueError(f"走行ログに必要な列がありません：{', '.join(missing)}")
    pos = d[d.Latitude != 0]
    x, y = to_xy(pos.Latitude.values, pos.Longitude.values, (info["origin"]["lat"], info["origin"]["lon"]))
    if not len(pos) or (np.hypot(x, y) < 1000).mean() < 0.5:
        raise ValueError(f"走行ログの位置が、コース（{info['name']}）の範囲の外です")


def _best_full(laps):
    """1 周を走った周の中のベスト。無ければ None（load_track が選ぶ）。"""
    full = [k for k, v in laps.items() if v["full"]]
    return min(full, key=lambda k: laps[k]["time"]) if full else None


def _line(tp, s, cls):
    """路面に描く走行ライン。前後タイヤの接地点を少し浮かせる。"""
    z = np.full(len(s), 0.02)
    f = lambda a: np.asarray(a, np.float32)
    return dict(rear=f(np.column_stack([tp["rear"], z])), front=f(np.column_stack([tp["front"], z])),
                yaw=f(tp["yaw"]), s=f(s), cls=cls)


def _warnings(tr, fit, lf):
    """走行ログの 1 周について、画面に出す注意。fit は路面に合わせた平行移動、lf は横の補正の要約。"""
    out = []
    if np.abs(fit).max() >= 4.0 - 1e-6 or lf and lf["raw_max_m"] > MAX_OUT:
        out.append("位置がコースと合っていません")
    if not (tr["thr"] > 0).any():
        out.append("開度が記録されていません（線は白の 1 色）")
    if not (tr["rpm"] > 0).any():
        out.append("回転数が記録されていません（ギヤと回転計は「－」）")
    return out


def to_browser(d, course, settings, pose_cfg, lap=None, keep=None):
    """走行ログの表 d とコースファイルの bytes から、再生に使う値（60Hz）を作る。
    settings は web_settings.json、pose_cfg は poses/<名前>.json の中身。配列は float32（区分と段は整数）。"""
    info, arrays = read_course(course, ("shift_dist", "line_dist", "line_dir"))
    check_log(d, info)
    car, cfg, view = settings["car"], settings["motion"], settings["view"]
    origin = (info["origin"]["lat"], info["origin"]["lon"])
    laps = lap_table(d, info["length_m"])
    if lap is None:
        lap = _best_full(laps)
    tr = load_track(d, origin, lap, view["pre"], view["post"])
    field, road = course_fields(info, arrays)
    fps = BROWSER_FPS
    ft = np.arange(tr["t0"] - view["pre"], tr["t1"] + view["post"], 1 / fps)
    res = build(tr, ft, fps, cfg, car, field, road, PoseTable(pose_cfg))
    tr, m, lf = res["tr"], res["motion"], res["line_fix"]
    if keep is not None:  # 教師データをそろえるのに使う値（to_browser_ghost）
        keep.update(d=d, tr=res["tr_log"], ft=ft, x=res["bx"], y=res["by"], full=laps.get(tr["lap"], {}).get("full", False))

    head = simple_head(ft, tr["tg"], tr["x"], tr["y"], res["phi"], dict(SIMPLE, mount=WIDE_MOUNT))  # ヘルメット視点の向き

    n = len(ft)
    cam = dict(pos=np.empty((n, 3)), R=np.empty((n, 9)), K=np.empty((n, 4)))
    for i in range(n):
        K, R, _, C = chase_camera(res, i, view["height"], view["fov"], view["up"], view["width"], view["height_px"])
        cam["pos"][i], cam["R"][i], cam["K"][i] = C, R.ravel(), (K[0, 0], K[1, 1], K[0, 2], K[1, 2])
    cam["helmet_R"] = head.reshape(n, 9)  # カメラの位置は、描く側が頭の姿勢から出す

    f = lambda a: np.asarray(a, np.float32)
    fit = res["fit"]
    warnings = _warnings(tr, fit if field is not None else np.zeros(2), lf)
    line = _line(m["tp"], tr["s"], line_class(tr))
    me = dict(pos=f(np.column_stack([res["bx"], res["by"]])), yaw=f(res["byaw"]), phi=f(res["phi"]), pitch=f(res["pitch"]),
              s=f(res["s"]), pose={k: f(v) for k, v in res["pose"].items()}, line=line)
    meta = dict(format=HANDOFF_FORMAT, course=info["course_id"], start=-view["pre"], dt=1 / fps, n=n, lap=int(tr["lap"]),
                laptime=float(tr["laptime"]), shift=[float(v) for v in fit],
                correction_max_m=float(lf["max_m"]) if lf else 0.0, warnings=warnings,
                thr_lo=float(THR_CLOSED), thr_hi=float(THR_FULL * tr["thr_full"]),  # 開度の目盛りの区切り
                rpm_max=car["rpm_max"], rpm_red=car["rpm_red"],  # 回転計の上限・赤
                laps={int(k): v for k, v in laps.items()},
                helmet=dict(mount=MOUNT0.tolist(), K=[WIDE_F, WIDE_F, view["width"] / 2, view["height_px"] / 2]))
    hud = dict({k: f(res[k]) for k in ("rpm", "thr", "spd", "ax", "ay", "heading")}, gear=res["gear_shown"], gear_state=res["gear_state"])
    return dict(meta=meta, bikes=[me], cam={k: f(v) for k, v in cam.items()}, hud=hud)


def to_browser_ghost(state, d, course, settings, pose_cfg, lap=None, align="sector"):
    """教師データ（走行ログの表 d の 1 周）を、本人の周の 60Hz にそろえて返す。state は to_browser の keep。
    ghost は to_browser の bikes と同じ形、hud は本人の時刻ごとの値（ghost_s＝本人の横にあたる教師のライン上の距離、
    ghost_t＝描いている教師の周の経過時間、waiting、gap、gap_section）。"""
    info, arrays = read_course(course, ("shift_dist", "line_dist", "line_dir"))
    check_log(d, info)
    car, cfg, view = settings["car"], settings["motion"], settings["view"]
    origin = (info["origin"]["lat"], info["origin"]["lon"])
    laps = lap_table(d, info["length_m"])
    if lap is None:
        lap = _best_full(laps)
    if align not in ("lap", "sector"):
        raise ValueError(f"そろえ方が違います：{align}")
    if not state["full"] or not laps.get(lap, {}).get("full"):
        raise ValueError("コースを 1 周走っていない周は、教師データと比べられません")
    tr, ft = state["tr"], state["ft"]
    gtr = load_track(d, origin, lap, view["pre"], view["post"] + 10)  # 教師は本人より後まで走らせる
    try:
        sync = Sync(state["d"], tr, d, gtr, align, info, origin)
    except AssertionError as ex:
        raise ValueError("この周は区間に分けられないので、そろえ方を「周の頭」にしてください") from ex
    field, road = course_fields(info, arrays)
    g = build_ghost(gtr, sync, ft, tr["t0"], cfg, car, field, road, PoseTable(pose_cfg), wait=True)
    gtr, m, gt = g["tr"], g["motion"], g["gt"]

    tg, x, y = gtr["tg"], m["tp"]["x"], m["tp"]["y"]
    near_s = np.empty(len(ft))
    for i, t in enumerate(np.clip(gt, tg[0], tg[-1])):  # いまの前後 4 秒の中で、本人に一番近い所
        lo, hi = np.searchsorted(tg, (t - 4, t + 4))
        j = lo + np.argmin(np.hypot(x[lo:hi] - state["x"][i], y[lo:hi] - state["y"][i]))
        near_s[i] = gtr["s"][j]
    tau = ft - tr["t0"]
    gaps = [sync.gap(t) for t in tau]

    f = lambda a: np.asarray(a, np.float32)
    ghost = dict(pos=f(np.column_stack([g["x"], g["y"]])), yaw=f(g["yaw"]), phi=f(g["phi"]), pitch=f(g["pitch"]),
                 pose={k: f(v) for k, v in g["pose"].items()}, line=_line(m["tp"], gtr["s"], line_class(gtr)))
    # 待っているかは区間でそろえるときだけ（周の先頭でそろえるときは、区間の境目が関係ない）
    waiting = sync.waiting(tau) if align == "sector" else np.zeros(len(tau), bool)
    hud = dict(ghost_s=f(near_s), ghost_t=f(gt - gtr["t0"]), waiting=np.asarray(waiting, np.uint8),
               gap=f([v for _, v in gaps]), gap_section=np.array([k for k, _ in gaps], np.int8))
    meta = dict(lap=int(gtr["lap"]), laptime=float(gtr["laptime"]), align=align, sections=list(sync.names),
                lap_diff=float(tr["laptime"] - gtr["laptime"]), shift=[float(v) for v in g["move"]],
                correction_max_m=float(g["line_fix"]["max_m"]) if g["line_fix"] else 0.0,
                warnings=_warnings(gtr, g["move"] if field is not None else np.zeros(2), g["line_fix"]),
                laps={int(k): v for k, v in laps.items()})
    return dict(meta=meta, ghost=ghost, hud=hud)
