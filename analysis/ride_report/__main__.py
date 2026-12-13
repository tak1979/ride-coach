"""Command line: python -m ride_report <log.csv> [options]"""
import argparse
import sys
from pathlib import Path

import matplotlib

from .fonts import find_japanese_font
from .laps import best_lap, compare_lap, fmt_time, gate_min_distance, laps_by_column, laps_by_gate
from .loader import PRESETS, load_log
from .report import build_report


def parse_gate(text):
    try:
        lat, lon = (float(v) for v in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError("use LAT,LON, e.g. --gate 0.0012,0.0034")
    return lat, lon


def main(argv=None):
    p = argparse.ArgumentParser(prog="ride_report", description="GPS ride log (CSV) -> PDF report")
    p.add_argument("log", type=Path, help="CSV log file")
    p.add_argument("-o", "--out", type=Path, help="output PDF (default: <log name>_report.pdf next to the log)")
    p.add_argument("--preset", default="auto", choices=["auto", *PRESETS], help="CSV column layout")
    p.add_argument("--gate", type=parse_gate, metavar="LAT,LON",
                   help="start/finish point (splits laps by position). Negative values: --gate=-33.1,151.2")
    p.add_argument("--radius", type=float, default=15.0, help="gate radius in metres (default 15)")
    p.add_argument("--compare", type=int, help="lap number to compare with the best lap (default: 2nd fastest)")
    p.add_argument("--title", default=None, help="report title")
    p.add_argument("--lang", choices=["ja", "en"], default="ja", help="report language (default ja)")
    p.add_argument("--show-source", action="store_true", help="print the log file name in the report")
    argv = list(sys.argv[1:] if argv is None else argv)
    for i, v in enumerate(argv[:-1]):  # let "--gate -33.1,151.2" work, not only "--gate=-33.1,151.2"
        if v == "--gate":
            argv[i:i + 2] = [f"--gate={argv[i + 1]}"]
            break
    a = p.parse_args(argv)
    try:
        return run(a)
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


def run(a):
    if a.lang == "ja":
        font = find_japanese_font()
        if font is None:
            print("Japanese font not found. Install Noto Sans CJK JP, or use --lang en.", file=sys.stderr)
            return 2
        matplotlib.rcParams["font.family"] = font
        # Embed as TrueType (Type 42) instead of Type 3. With matplotlib 3.10 on macOS (Python 3.10)
        # the Type 3 writer failed with "'ascii' codec can't encode"; Type 42 avoids that path.
        matplotlib.rcParams["pdf.fonttype"] = 42

    df = load_log(a.log, a.preset)
    df.attrs["show_source"] = a.show_source
    laps = laps_by_gate(df, a.gate, a.radius) if a.gate else laps_by_column(df)
    if a.gate and not laps:
        print(f"warning: no laps found. The log comes within {gate_min_distance(df, a.gate):.0f} m of --gate "
              f"(radius {a.radius:.0f} m). Check LAT,LON or use a larger --radius.", file=sys.stderr)
    compare_lap(laps, best_lap(laps), a.compare)  # check --compare before writing anything
    out = a.out or a.log.with_name(a.log.stem + "_report.pdf")
    out.parent.mkdir(parents=True, exist_ok=True)
    title = a.title or ("走行レポート" if a.lang == "ja" else "Ride report")
    build_report(df, laps, out, title, a.lang, a.compare, origin=a.gate)

    best = best_lap(laps)
    print(f"points: {len(df)}  preset: {df.attrs['preset']}  laps: {len(laps)}"
          + (f"  best: lap {best['no']} {fmt_time(best['time'])}" if best else "  (no laps found)"))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
