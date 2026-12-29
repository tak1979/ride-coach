"""Guard against publishing private things by mistake (paths, keys, addresses, real places)."""
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
# Scan the whole ride-coach repository, not only analysis/ (riders/, vehicles/, web/ ... are published too).
REPO = ROOT.parent if (ROOT.parent / "vehicles").is_dir() else ROOT
TEXT = {".py", ".md", ".txt", ".yml", ".yaml", ".toml", ".cfg", ".csv", ".json", ".js", ".mjs", ".html",
        ".webmanifest", ""}
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".claude", "my_logs", "node_modules"}

PATTERNS = {
    "home path": r"/home/(?!pyodide\b)[a-z]|/Users/[A-Za-z]|C:\\Users\\",
    "vault path": r"06_Private|01_Projects|ObsidianVault",
    "api key": r"sk-ant-|sk-proj-|AKIA[0-9A-Z]{8}|AIza[0-9A-Za-z_-]{20}|gh[pousr]_[0-9A-Za-z]{20}|GOCSPX-",
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "email": r"[A-Za-z0-9._%+-]+@(?!users\.noreply\.github\.com)[A-Za-z0-9-]+\.[A-Za-z.]{2,}",
    "ip address": r"\b(?:10|100|172|192)\.\d{1,3}\.\d{1,3}\.\d{1,3}\b",
}


def files():
    for p in REPO.rglob("*"):
        if p.name == "test_no_leak.py":  # this file lists the patterns themselves
            continue
        if p.is_file() and not SKIP_DIRS & set(p.relative_to(REPO).parts) and p.suffix in TEXT:
            yield p


def test_scans_the_whole_repository():
    scanned = {p.relative_to(REPO).parts[0] for p in files()}
    assert "ride_report" in scanned or "analysis" in scanned
    if REPO != ROOT:
        assert {"analysis", "vehicles", "riders"} <= scanned


def test_no_private_strings():
    hits = []
    for p in files():
        text = p.read_text(encoding="utf-8", errors="ignore")
        for name, pat in PATTERNS.items():
            for m in re.finditer(pat, text):
                hits.append(f"{p.relative_to(REPO)}: {name}: {m.group(0)}")
    assert not hits, "\n".join(hits)


def test_sample_stays_near_null_island():
    # The sample must be the made-up track at lat 0, lon 0 -- never a real ride.
    for p in (ROOT / "sample").glob("*.csv"):
        df = pd.read_csv(p)
        assert df.lat.abs().max() < 0.01 and df.lon.abs().max() < 0.01, p.name
