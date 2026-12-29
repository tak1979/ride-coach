import importlib.util
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = ROOT.parent
spec = importlib.util.spec_from_file_location("build_site", REPO / "web" / "build_site.py")
build_site = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_site)


def test_site_has_everything_the_page_loads(tmp_path, monkeypatch):
    monkeypatch.setattr(build_site, "fetch_fonts", lambda dest, cache: dest.mkdir(parents=True))  # no network
    out = build_site.build(tmp_path / "site")
    for name in ("index.html", "app.js", "sw.js", "manifest.webmanifest", "icon-192.png", "icon-512.png",
                 "teachers/wrr-tomin.csv", "ride_report/webapi.py", "vehicles/yz250f_2020.json", "riders/neil.json"):
        assert (out / name).exists(), name
    assert (out / "icon-192.png").read_bytes()[:4] == b"\x89PNG"
    for name in ("video.html", "video.js", "videolib.js", "videodraw.js", "analytics.js", "vendor/mediabunny.min.mjs",
                 "vendor/LICENSE-mediabunny.txt", "ride_report/video.py"):  # the video page
        assert (out / name).exists(), name
    stamp = json.loads((out / "version.json").read_text())["build"]   # the page compares itself with this
    assert stamp and f'const BUILD = "{stamp}"' in (out / "update.js").read_text(encoding="utf-8")
    assert all("update.js?v=" + stamp in (out / n).read_text(encoding="utf-8") for n in ("index.html", "video.html"))
    assert (out / "scrub.js").exists()  # the seek bar on the analysis page
    idx = json.loads((out / "ride_report" / "aerial" / "index.json").read_text(encoding="utf-8"))  # corner-page photos
    assert len(idx["courses"]) >= 5 and all((out / "ride_report" / "aerial" / c["file"]).exists() for c in idx["courses"])
    assert not any(f.endswith((".jpg", ".json")) for f in json.loads((out / "pyfiles.json").read_text()))
    for name in ("index.html", "app.js", "sw.js", "video.html", "video.js"):  # build stamp filled in everywhere
        assert "__BUILD__" not in (out / name).read_text(encoding="utf-8"), name
    files = json.loads((out / "pyfiles.json").read_text())
    assert "webapi.py" in files and all((out / "ride_report" / f).exists() for f in files)
    veh = json.loads((out / "vehicles" / "index.json").read_text(encoding="utf-8"))
    assert veh[0]["id"] == "yz250f_2020"  # the default for a new run
    assert {v["id"] for v in veh} >= {"yz250f_2020", "wr250x", "wr250r", "ktmsmcr"}
    # the analysed run picks only YZ250F or WR250X; the built-in teachers' bikes are teacher-only
    assert [v["id"] for v in veh if not v["teacher_only"]] == ["yz250f_2020", "wr250x"]
    assert {v["id"] for v in veh if v["teacher_only"]} == {"wr250r", "ktmsmcr"}
    # built-in teachers: the list, each CSV it names, and a vehicle that exists
    tl = json.loads((out / "teachers" / "index.json").read_text(encoding="utf-8"))
    assert {t["name"] for t in tl} == {"WRR-tomin", "SMR-tomin"}
    for t in tl:
        assert (out / "teachers" / f"{t['id']}.csv").exists() and t["vehicle"] in {v["id"] for v in veh}
        assert t["no_throttle"] and t["no_lat_g"]
    assert json.loads((out / "riders" / "index.json").read_text(encoding="utf-8"))[0]["vehicle"] == "yz250f_2020"
    manifest = json.loads((out / "manifest.webmanifest").read_text(encoding="utf-8"))
    assert manifest["share_target"]["method"] == "POST"


def test_the_chase_view_is_part_of_the_site(tmp_path, monkeypatch):
    monkeypatch.setattr(build_site, "fetch_fonts", lambda dest, cache: dest.mkdir(parents=True))
    out = build_site.build(tmp_path / "site")
    assert 'href="replay.html"' in (out / "index.html").read_text(encoding="utf-8")
    assert not list(out.rglob("*.rrc"))  # the course file is handed over separately
    for name in (*build_site.REPLAY_PAGES, *build_site.REPLAY_DATA, *(f"replay3d/{n}" for n in build_site.REPLAY_PY)):
        assert (out / name).exists(), name
    stamp = json.loads((out / "version.json").read_text())["build"]
    for name in ("replay.html", "replay.js", "replay-worker.js"):
        text = (out / name).read_text(encoding="utf-8")
        assert "__BUILD__" not in text and stamp in text, name
    # the worker loads the same Pyodide as the pages do, checked by the same hash
    worker, index = ((out / n).read_text(encoding="utf-8") for n in ("replay-worker.js", "index.html"))
    sri = re.search(r"sha384-[A-Za-z0-9+/]{64}", index).group(0)
    assert sri in worker and "/pyodide/v0.27.7/full/" in worker and "/pyodide/v0.27.7/full/" in index
    assert set(re.findall(r"https?://([a-z0-9.-]+)", "".join(
        (out / n).read_text(encoding="utf-8") for n in build_site.REPLAY_PAGES))) <= {"cdn.jsdelivr.net"}


def test_page_uses_no_other_hosts():
    """External addresses the page may use: the Pyodide CDN, and GoatCounter (counts only, web/analytics.js)."""
    import re
    text = "".join((REPO / "web" / n).read_text(encoding="utf-8")
                   for n in ("index.html", "app.js", "video.html", "video.js", "videolib.js", "videodraw.js", "scrub.js"))
    hosts = set(re.findall(r"https?://([a-z0-9.-]+)", text))
    assert hosts <= {"cdn.jsdelivr.net"}, hosts
    # analytics.js: the official count.js with an SRI hash, and the site code kept in one place (empty = off)
    an = (REPO / "web" / "analytics.js").read_text(encoding="utf-8")
    ahosts = set(re.findall(r"https?://([a-z0-9.-]+)", an))
    assert {h for h in ahosts if not h.endswith(".goatcounter.com")} == {"gc.zgo.at"}, ahosts
    assert re.search(r'COUNT_JS_SRI = "sha384-[A-Za-z0-9+/]{64}"', an)
    assert len(re.findall(r"GOATCOUNTER_CODE =", an)) == 1
    for n in ("index.html", "video.html"):  # both pages load it, before their own scripts
        assert "analytics.js?v=__BUILD__" in (REPO / "web" / n).read_text(encoding="utf-8"), n


def test_phones_keep_the_report_text_at_its_size():
    """Phones enlarge small text by themselves (iOS Safari text autosizing, Chrome font boosting). The report
    pages are inline SVG laid out to the point by matplotlib; text drawn larger ran into its neighbours on an
    iPhone (legend lines over each other, labels over tick numbers, values out of their callouts)."""
    import re
    css = (REPO / "web" / "index.html").read_text(encoding="utf-8")
    html_rule = re.search(r"(?m)^\s*html\s*\{([^}]*)\}", css)
    assert html_rule, "no html { ... } rule"
    for prop in ("-webkit-text-size-adjust", "text-size-adjust"):
        assert re.search(rf"(?<![\w-]){re.escape(prop)}\s*:\s*100%", html_rule.group(1)), prop


def test_lap_pickers_and_one_compare_list():
    """The analysed lap and what to compare it with can be chosen; built-in teachers are offered in that one list."""
    web = ROOT.parent / "web"
    html, js = (web / "index.html").read_text(encoding="utf-8"), (web / "app.js").read_text(encoding="utf-8")
    assert 'id="lapSel"' in html and 'id="cmpSel"' in html
    assert "picked = pickedLap()" in js and "main_no: picked" in js and 'id="bestOnly" checked' in html
    assert "`builtin:${b.id}`" in js and "`run:${r.id}`" in js
    # a built-in teacher is offered only for a run of its course, under the name the engine gives that course
    from ride_report.courses import COURSES
    import json
    teachers = json.loads((ROOT.parent / "teachers" / "teachers.json").read_text(encoding="utf-8"))
    assert all(t["course"] in {c["short"] for c in COURSES} for t in teachers)
    # no sample on the page (the made-up log stays in analysis/sample/ for the tests and the CLI)
    assert "sampleBtn" not in html and "sampleBtn" not in js and "sample/" not in js



def test_analysed_run_vehicle_list_leaves_out_teacher_only_bikes():
    js = (REPO / "web" / "app.js").read_text(encoding="utf-8")
    assert 'const analysisVehicles = () => S.vehicles.filter((v) => !v.teacher_only);' in js
    assert 'fillSelect($("vehicleSel"), own.map(' in js  # the analysed run's list
    assert 'fillSelect($("teacherVehicleSel"), S.vehicles.map(' in js  # the teacher's list keeps every bike
    assert 'id="vehNote"' in (REPO / "web" / "index.html").read_text(encoding="utf-8")


def test_a_vehicle_id_saved_before_a_rename_is_still_found():
    """Runs keep the vehicle id they were saved with: the page maps an old id that differs only in digits
    (the KTM file lost its displacement) to today's file, and every id it reads goes through that."""
    import re
    js = (REPO / "web" / "app.js").read_text(encoding="utf-8")
    assert "const vehicleId = (id) =>" in js and 'x.replace(/[0-9]/g, "")' in js
    assert "vehicleId(st.vehicle)" in js and js.count("t.settings.vehicle)") == 2
    ids = [p.stem for p in (REPO / "vehicles").glob("*.json")]
    key = [re.sub(r"[0-9]", "", i) for i in ids]
    assert len(set(key)) == len(key)  # no two files look alike without their digits
    assert re.sub(r"[0-9]", "", "ktm123smcr") in key  # the old KTM id (digits in the middle) still finds a file


def test_video_page_modules_are_pinned_and_unmodified():
    """The video page runs a vendored Mediabunny (MPL-2.0). The file is the npm release as published: its hash is
    checked here so an edit or a silent swap shows up, and the page only imports it from its own folder."""
    import hashlib
    import re
    d = REPO / "web" / "vendor"
    readme = (d / "README.md").read_text(encoding="utf-8")
    want = re.search(r"sha256:\s*`?([0-9a-f]{64})", readme).group(1)
    assert hashlib.sha256((d / "mediabunny.min.mjs").read_bytes()).hexdigest() == want
    js = (REPO / "web" / "video.js").read_text(encoding="utf-8")
    assert 'from "./vendor/mediabunny.min.mjs?v=__BUILD__"' in js
    assert "http://" not in js and "https://" not in js  # nothing is fetched from elsewhere
