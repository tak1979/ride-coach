"""Pick a Japanese font that exists on this computer (Windows / macOS / Linux)."""
from matplotlib import font_manager

CANDIDATES = [
    "Noto Sans CJK JP", "Noto Sans JP",          # Linux, or installed by hand
    "Hiragino Sans", "Hiragino Kaku Gothic ProN",  # macOS
    "Yu Gothic", "Meiryo", "MS Gothic",            # Windows
    "IPAexGothic", "IPAGothic", "TakaoGothic",     # Linux alternatives
    "M PLUS 1p",                                   # bundled with the web page (Pyodide)
]


def find_japanese_font():
    installed = {f.name for f in font_manager.fontManager.ttflist}
    for name in CANDIDATES:
        if name in installed:
            return name
    return None
