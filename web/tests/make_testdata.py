"""Made-up test data for the video page: a Drogger-style log, and an MP4 whose engine sound follows the log's rpm.

    python web/tests/make_testdata.py OUT_DIR [--video-seconds 60] [--portrait]

Writes OUT_DIR/ride_dlogLap.dat.csv, OUT_DIR/engine.mp4 and OUT_DIR/truth.json ({"offset": ...}: the video's
time 0 is that log time). No real ride is used. Needs numpy and ffmpeg.
"""
import argparse
import json
import subprocess
from pathlib import Path

import numpy as np

LAPS = [33.4, 32.1, 31.4, 31.9, 31.2, 32.0, 31.7]
R = 150.0           # m, a round made-up course near 0, 0 (a made-up place, not a real one)
T0 = 2.0            # RunTime of the first row (Lap -1 for the first 2 s)
RATE = 50
OFFSET = 71.37      # video time 0 on the log clock


def rpm_at(t):
    """Rev up out of a corner, shift every ~8 s: an uneven saw-tooth that the engine sound can be matched to."""
    ph = (t + 1.3 * np.sin(2 * np.pi * t / 37.0)) % 8.3        # shift points drift: the pattern never repeats
    base = 5200 + 7300 * (ph / 8.3) ** 0.8
    return base + 350 * np.sin(2 * np.pi * t / 2.3) + 500 * np.sin(2 * np.pi * t / 13.7 + 1.0)


LAT0, LON0 = 0.001, 0.001      # the made-up place; --okegawa moves the circle onto a registered course instead


def make_log(path):
    ends = np.cumsum(LAPS)
    total = ends[-1] + 5.0
    n = int(total * RATE)
    rows = ["Lap,Rpm,ThrottolePos,Speed,Latitude,Longitude,LapTime,LapRunTime,RunTime"]
    for k in range(n):
        t = T0 + k / RATE
        tl = t - T0
        lap = -1 if tl < 0 else int(np.searchsorted(ends, tl, side="right"))
        start = 0.0 if lap <= 0 else ends[lap - 1]
        dur = LAPS[lap] if 0 <= lap < len(LAPS) else LAPS[-1]
        tp = np.floor(max(tl, 0) * 10) / 10
        a = 2 * np.pi * (((tp - start) / dur) % 1.0 if lap >= 0 else 0.0)
        v = 2 * np.pi * R / dur * 3.6
        thr = float(np.clip(55 + 60 * np.sin(2 * np.pi * t / 4.6), 0, 102))
        lt = int(round(LAPS[lap - 1] * 1000)) if lap >= 1 and lap - 1 < len(LAPS) else 0
        rows.append(",".join(str(x) for x in (
            lap, int(rpm_at(t)), round(thr, 1), round(v, 1), LAT0 + R * np.sin(a) / 111320.0, LON0 + R * (1 - np.cos(a)) / 111320.0,
            lt, round(tl - start, 2) if lap >= 0 else 0.0, round(t, 2))))
    Path(path).write_text("\n".join(rows) + "\n")


def make_sound(path, seconds, rate=44100):
    n = int(seconds * rate)
    t = OFFSET + np.arange(n) / rate
    f = rpm_at(t) / 60.0
    phase = 2 * np.pi * np.cumsum(f) / rate
    rng = np.random.default_rng(5)
    x = sum(np.sin(k * phase + k) / k for k in range(1, 7)) * 0.15 + 0.05 * rng.standard_normal(n)
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2")
    stereo = np.repeat(pcm[:, None], 2, axis=1)
    import wave
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(rate); w.writeframes(stereo.tobytes())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--video-seconds", type=float, default=60.0)
    ap.add_argument("--okegawa", action="store_true", help="put the circle on the registered Okegawa course (corner markers)")
    ap.add_argument("--portrait", action="store_true", help="720x1280 instead of 1280x720")
    a = ap.parse_args()
    global LAT0, LON0
    if a.okegawa:
        LAT0, LON0 = 35.9733 - 0.0004, 139.5255 - 0.0006
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    make_log(out / "ride_dlogLap.dat.csv")
    make_sound(out / "engine.wav", a.video_seconds)
    size = "720x1280" if a.portrait else "1280x720"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=25", "-i", str(out / "engine.wav"),
                    "-t", str(a.video_seconds), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "50", "-c:a", "aac", "-b:a", "128k", "-shortest",
                    str(out / "engine.mp4")], check=True)
    (out / "truth.json").write_text(json.dumps({"offset": OFFSET, "laps": LAPS, "video_seconds": a.video_seconds, "okegawa": a.okegawa}))
    print(out)


if __name__ == "__main__":
    main()
