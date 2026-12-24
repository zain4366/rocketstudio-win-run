"""Negative tests of verify_T17: every check passes on a complete, good result and fails on each planted fault (wrong source, a
number outside the formatter, a number past its threshold, a missing part, a failed assertion). The PDF checks read small PDFs
written here with the report engine's own library (reportlab, ADR-017) and read back with pypdf, as verify_T17 does."""

from __future__ import annotations

import copy
import hashlib
import json
import math
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_T17 as v  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]

reportlab = pytest.importorskip("reportlab")
pytest.importorskip("pypdf")

from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.pdfbase import pdfmetrics  # noqa: E402
from reportlab.pdfbase.ttfonts import TTFont  # noqa: E402
from reportlab.pdfgen import canvas  # noqa: E402

VERA = Path(reportlab.__file__).parent / "fonts" / "Vera.ttf"
pdfmetrics.registerFont(TTFont("TVera", str(VERA)))


def make_pdf(path: Path, lines_by_page: list[list[str]], *, font="TVera", dark_page=False, image=False, plot=True, light_text=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(path), pagesize=A4, initialFontName=font)
    for lines in lines_by_page:
        if dark_page:
            c.setFillColorRGB(0.1, 0.1, 0.12)
            c.rect(0, 0, A4[0], A4[1], fill=1, stroke=0)
        c.setFillColorRGB(0.9, 0.9, 0.9) if light_text else c.setFillColorRGB(0.1, 0.1, 0.1)
        c.setFont(font, 10)
        y = 800
        for ln in lines:
            c.drawString(50, y, ln)
            y -= 14
        if plot:
            c.setStrokeColorRGB(0.2, 0.3, 0.8)
            p = c.beginPath()
            p.moveTo(60, 300)
            for i in range(60):
                p.lineTo(60 + i * 6, 300 + 100 * math.sin(i / 8))
            c.drawPath(p, stroke=1, fill=0)
        if image:
            from reportlab.lib.utils import ImageReader
            from PIL import Image
            im = Image.new("RGB", (4, 4), (255, 0, 0))
            c.drawImage(ImageReader(im), 400, 400, 20, 20)
        c.showPage()
    c.save()


ITEMS = [  # (key, value, kind, overrides) -> the formatter's text
    ("apogee", 1840.2, "apogee", None), ("max_q", 12503.0, "pressure", {"pressure": "kPa"}),
    ("margin", 1.4283, "stability", None), ("rail_exit", 19.7079, "speed", None),
]


def manifest(page=1):
    out = []
    for key, val, kind, ov in ITEMS:
        fmt = {"value": val, "kind": kind, "system": "SI"}
        if ov:
            fmt["overrides"] = ov
        out.append({"key": key, "format": fmt, "text": v.formatter_texts([{"format": fmt}])[0], "page": page})
    out.append({"key": "page", "text": "Page 1 / 1", "page": page})
    return out


def good_report(tmp: Path, kind="flight", case="a", **kw) -> dict:
    man = manifest()
    pdf = f"reports/{kind}_{case}.pdf"
    make_pdf(tmp / pdf, [[f"{m['key']}: {m['text']}" if m["key"] != "page" else m["text"] for m in man]], **kw)
    return {"kind": kind, "case": case, "pdf": pdf, "manifest": man, "net_attempts": 0, "plot_pages": [1]}


def good_engine(tmp: Path) -> dict:
    reps = [good_report(tmp, k) for k in v.REPORT_KINDS]
    fields_c, fields_m = [], []
    lines_c, lines_m = [], []
    for fid, label in v.FC_REQUIRED.items():
        if fid in v.FC_SIGNOFF:
            f = {"id": fid, "label": label, "status": "signoff"}
            fields_c.append(f)
            fields_m.append(dict(f))
            lines_c.append(label)
            lines_m.append(label)
            continue
        fields_c.append({"id": fid, "label": label, "status": "ok", "text": f"{label} value 1"})
        lines_c.append(f"{label} value 1")
        if fid in v.FC_MISSING_CASE:
            flag = f"Missing: {label}. Enter it on the card."
            fields_m.append({"id": fid, "label": label, "status": "missing", "flag": flag})
            lines_m.append(flag)
        else:
            fields_m.append({"id": fid, "label": label, "status": "ok", "text": f"{label} value 1"})
            lines_m.append(f"{label} value 1")
    make_pdf(tmp / "reports/card_complete.pdf", [lines_c])
    make_pdf(tmp / "reports/card_missing.pdf", [lines_m])
    doc_a = {"modules": {"design": {"inputs": {"a": 1, "b": {"c": 2}}}, "flight": {"inputs": {"x": [1, 2]}}}}
    doc_b = {"modules": {"design": {"inputs": {"a": 1, "b": {"c": 3}}}, "flight": {"inputs": {"x": [1, 5], "y": 0}}}}
    diff_case = {"name": "two projects", "doc_a": doc_a, "doc_b": doc_b,
                 "changed": [{"path": "design.b.c"}, {"path": "flight.x[1]"}, {"path": "flight.y"}],
                 "kpis": [{"id": "apogee", "old": 1000.0, "new": 1100.5, "delta": 100.5}]}
    return {
        "source": "laptop", "errors": {}, "env": {"reportlab": "5.0.1"},
        "reports": reps,
        "flight_card": {"cases": [{"case": "complete", "fields": fields_c, "pdf": "reports/card_complete.pdf"},
                                  {"case": "missing", "fields": fields_m, "pdf": "reports/card_missing.pdf"}]},
        "cert": {"override_changes_verdict": True, "stored_only_when_set": True, "guidance_on_every_answer": True},
        "diff": {"cases": [diff_case, dict(copy.deepcopy(diff_case), name="two versions")]},
        "stale": {"reports": {k: {"flight": {"stale": True, "named": True, "restored": True}} for k in v.STALE_KINDS},
                  "quoted": {k: ["flight"] for k in v.STALE_KINDS},
                  "own_inputs": {o: {"stale_modules": []} for o in v.OWN_INPUTS}},
        "byte_identity": {"files": 9, "identical": 9, "failed": [], "flyday_reset_identical": True, "flyday_roundtrip": True},
    }


def good_ui(tmp: Path) -> dict:
    (tmp / "ui" / "pdf").mkdir(parents=True, exist_ok=True)
    reps = {}
    for k in v.REPORT_KINDS:
        man = manifest()
        make_pdf(tmp / "ui" / "pdf" / f"{k}.pdf", [[m["text"] for m in man]])
        reps[k] = {"pdf": f"pdf/{k}.pdf", "preview": [{"page": 1, "text": m["text"]} for m in man],
                   "screen_refs": [{"key": "apogee", "screen": man[0]["text"], "pdf": man[0]["text"]}]}
    shots = []
    for i in range(v.SHOTS_MIN):
        f = f"T17_shot{i}.png"
        (tmp / "ui" / f).write_bytes(b"png")
        shots.append({"file": f, "theme": "dark" if i % 2 else "light"})
    steps = [{"id": s, "ok": True, "numbers": [{"key": "k", "wizard": "1.43 cal", "module_page": "1.43 cal"}]} for s in v.SIMPLE_STEPS]
    simple = {s: {"steps": copy.deepcopy(steps), "flight_card_pdf": "pdf/card.pdf", "modules_solved": list(v.SIMPLE_MODULES)} for s in v.SIMPLE_STARTS}
    calc = {p: {"cards": [{"id": f"{p}-1", "has_button": True, "katex": 1, "katex_errors": 0, "inputs": 2, "result": "1,840 m",
                           "card": "1,840 m", "reference": "Sutton & Biblarz, 9th ed., ch. 3, p. 59"}]} for p in v.KPI_PAGES}
    cards = [{"id": f"fl-kpi-{i}", "value": "1,840 m", "sigma": "± 12.0 m"} for i in range(4)]
    cards.append({"id": "fl-kpi-max_q", "value": "12.50 kPa", "sigma": "± 0.512 kPa", "delta": "+0.30 kPa"})
    return {"source": "webview2", "reports": reps, "screenshots": shots, "console_errors": 0,
            "coverage": {i: [{"name": "x", "ok": True}] for i in v.UX_IDS},
            "perf": {"page_switch": {p: {"first_ms": 40.0, "later_ms": [20.0, 22.0, 25.0]} for p in v.NEW_PAGES}},
            "cert": {"banner": v.GUIDANCE_TEXT}, "simple": simple, "kpi_calc": calc,
            "help": {"methods": [{"module": m, "katex": 3, "katex_errors": 0} for m in v.V01_MODULES], "glossary": {"terms": 30},
                     "about": {"exceptions_shown": ["EX-01", "EX-02"]}, "offline": True},
            "sigma_units": {"cards": cards}}


@pytest.fixture()
def env(tmp_path):
    return tmp_path, good_engine(tmp_path), good_ui(tmp_path)


# ----------------------------------------------------------------------------- helpers

def test_covered_finds_loose_numbers():
    assert v.covered("Apogee 1,840 m at 12.3 s", ["1,840 m", "12.3 s"]) == []
    assert v.covered("Apogee 1,840 m at 12.3 s", ["1,840 m"]) == ["12.3"]
    assert v.covered("x 1.230e-4 y", ["1.230e-4"]) == []
    assert v.covered("Page 1 / 2", ["Page 1 / 2"]) == []


def test_unit_of():
    assert v.unit_of("12.50 kPa") == "kPa" and v.unit_of("± 0.512 MPa") == "MPa" and v.unit_of("+0.30 kPa") == "kPa"
    assert v.unit_of("0.620") == "" and v.unit_of("1,840 m") == "m" and v.unit_of("−3.1 m/s") == "m/s"


def test_pdf_analysis_reads_fonts_images_paths(tmp_path):
    make_pdf(tmp_path / "a.pdf", [["hello 1"]])
    a = v.pdf_analysis(tmp_path / "a.pdf")
    assert a["images"] == 0 and a["fonts"] and all(a["fonts"].values()) and a["pages"][0]["paths"] >= v.PLOT_PATHS_MIN
    make_pdf(tmp_path / "b.pdf", [["hello"]], font="Helvetica", image=True, dark_page=True)
    b = v.pdf_analysis(tmp_path / "b.pdf")
    assert b["images"] == 1 and not all(b["fonts"].values()) and b["pages"][0]["dark_fill_share"] > 0.9


# ----------------------------------------------------------------------------- reports

def test_r1_good(env):
    tmp, eng, _ = env
    ok, msg = v.r1(eng, tmp)
    assert ok, msg


def test_r1_wrong_source(env):
    tmp, eng, _ = env
    eng["source"] = "cloud-dry-run"
    assert not v.r1(eng, tmp)[0]


def test_r1_text_not_from_formatter(env):
    tmp, eng, _ = env
    b = eng["reports"][0]
    b["manifest"][0]["text"] = "1840.2 m"
    make_pdf(tmp / b["pdf"], [[m["text"] for m in b["manifest"]]])
    ok, msg = v.r1(eng, tmp)
    assert not ok and "formatter" in msg


def test_r1_number_outside_manifest(env):
    tmp, eng, _ = env
    b = eng["reports"][1]
    make_pdf(tmp / b["pdf"], [[m["text"] for m in b["manifest"]] + ["burn 3.2 s"]])
    ok, msg = v.r1(eng, tmp)
    assert not ok and "outside the manifest" in msg


def test_r1_number_on_wrong_page(env):
    tmp, eng, _ = env
    b = eng["reports"][2]
    b["manifest"][0]["page"] = 2
    assert not v.r1(eng, tmp)[0]


def test_r1_kind_missing(env):
    tmp, eng, _ = env
    eng["reports"] = [r for r in eng["reports"] if r["kind"] != "design_diff"]
    ok, msg = v.r1(eng, tmp)
    assert not ok and "design_diff" in msg


def test_r2_good(env):
    tmp, _, ui = env
    ok, msg = v.r2(ui, tmp)
    assert ok, msg


def test_r2_pdf_number_not_on_screen(env):
    tmp, _, ui = env
    ui["reports"]["flight"]["preview"].pop(0)
    ok, msg = v.r2(ui, tmp)
    assert not ok and "not on screen" in msg


def test_r2_module_page_differs(env):
    tmp, _, ui = env
    ui["reports"]["solid_motor"]["screen_refs"][0]["screen"] = "1,841 m"
    assert not v.r2(ui, tmp)[0]


def test_r2_cloud_source(env):
    tmp, _, ui = env
    ui["source"] = "chrome-headless"
    assert not v.r2(ui, tmp)[0]


def test_v1_good(env):
    tmp, eng, _ = env
    ok, msg = v.v1(eng, tmp)
    assert ok, msg


@pytest.mark.parametrize("fault", ["image", "font", "dark", "lighttext", "noplot"])
def test_v1_faults(env, fault):
    tmp, eng, _ = env
    b = eng["reports"][0]
    kw = {"image": {"image": True}, "font": {"font": "Helvetica"}, "dark": {"dark_page": True}, "lighttext": {"light_text": True},
          "noplot": {"plot": False}}[fault]
    make_pdf(tmp / b["pdf"], [[m["text"] for m in b["manifest"]]], **kw)
    assert not v.v1(eng, tmp)[0]


def test_e1_needs_laptop_reports(env):
    tmp, eng, _ = env
    eng["source"] = "cloud-dry-run"
    assert not v.e1(eng)[0]


def test_e1_needs_the_engine_in_the_built_sidecar(env, tmp_path):
    _, eng, _ = env
    lic = tmp_path / "licences.json"
    lic.write_text(json.dumps({"rows": [{"name": "numpy", "version": "2.5.4"}]}), encoding="utf-8")
    ok, msg = v.e1(eng, licences=lic)
    assert not ok and "built sidecar" in msg
    lic.write_text(json.dumps({"rows": [{"name": "reportlab", "version": "4.0.0"}]}), encoding="utf-8")
    ok, msg = v.e1(eng, licences=lic)
    assert not ok and "built sidecar" in msg
    lic.write_text(json.dumps({"rows": [{"name": "reportlab", "version": "5.0.1"}]}), encoding="utf-8")
    ok, msg = v.e1(eng, licences=lic)
    assert "built sidecar" not in msg


def test_e1_counts_network_attempts(env, tmp_path):
    _, eng, _ = env
    eng["reports"][0]["net_attempts"] = 1
    ok, msg = v.e1(eng)
    assert not ok


# ----------------------------------------------------------------------------- fly day

def test_f1_good(env):
    tmp, eng, _ = env
    ok, msg = v.f1(eng, tmp)
    assert ok, msg


def test_f1_blank_field(env):
    tmp, eng, _ = env
    eng["flight_card"]["cases"][0]["fields"][0]["text"] = ""
    ok, msg = v.f1(eng, tmp)
    assert not ok and "blank" in msg


def test_f1_flag_without_name(env):
    tmp, eng, _ = env
    f = next(x for x in eng["flight_card"]["cases"][1]["fields"] if x["id"] == "flyer")
    f["flag"] = "Missing."
    ok, msg = v.f1(eng, tmp)
    assert not ok and "flagged by name" in msg


def test_f1_required_field_absent(env):
    tmp, eng, _ = env
    eng["flight_card"]["cases"][0]["fields"] = [f for f in eng["flight_card"]["cases"][0]["fields"] if f["id"] != "wind"]
    ok, msg = v.f1(eng, tmp)
    assert not ok and "Wind" in msg


def test_f1_missing_case_not_flagged(env):
    tmp, eng, _ = env
    f = next(x for x in eng["flight_card"]["cases"][1]["fields"] if x["id"] == "launch_site")
    f.update(status="ok", text="Launch site value 1")
    assert not v.f1(eng, tmp)[0]


def test_f1_value_not_in_pdf(env):
    tmp, eng, _ = env
    eng["flight_card"]["cases"][0]["fields"][2]["text"] = "Somewhere else"
    assert not v.f1(eng, tmp)[0]


def _fake_cert(monkeypatch, verdict_fn, orgs=("NAR", "TRA"), guidance=v.GUIDANCE_TEXT):
    import rocketstudio
    from rocketstudio.units.format import motor_class
    mod = types.ModuleType("rocketstudio.cert")
    mod.load_rules = lambda: {"organisations": [{"id": o} for o in orgs]}

    def check_motor(imp, org, level):
        cls = motor_class(imp)
        return {"motor_class": cls, "verdict": verdict_fn(cls, level), "guidance": guidance}
    mod.check_motor = check_motor
    monkeypatch.setitem(sys.modules, "rocketstudio.cert", mod)
    monkeypatch.setattr(rocketstudio, "cert", mod, raising=False)


RANGE = {"L1": ("H", "I"), "L2": ("J", "L"), "L3": ("M", "O")}


def right(cls, level):
    lo, hi = RANGE[level]
    return "below" if cls < lo else "above" if cls > hi else "pass"


def test_c1_good(monkeypatch):
    sys.path.insert(0, str(ROOT / "engine"))
    _fake_cert(monkeypatch, right)
    ok, msg = v.c1()
    assert ok, msg


def test_c1_off_by_one(monkeypatch):
    sys.path.insert(0, str(ROOT / "engine"))
    _fake_cert(monkeypatch, lambda c, L: "pass" if RANGE[L][0] <= c <= RANGE[L][1] or c == "G" else right(c, L))
    assert not v.c1()[0]


def test_c1_guidance_missing(monkeypatch):
    sys.path.insert(0, str(ROOT / "engine"))
    _fake_cert(monkeypatch, right, guidance="")
    assert not v.c1()[0]


def test_c1_one_org(monkeypatch):
    sys.path.insert(0, str(ROOT / "engine"))
    _fake_cert(monkeypatch, right, orgs=("NAR",))
    assert not v.c1()[0]


def _rules_root(tmp: Path, rules: dict) -> Path:
    (tmp / "data" / "rules").mkdir(parents=True, exist_ok=True)
    (tmp / "data" / "rules" / "cert_rules.json").write_text(json.dumps(rules), encoding="utf-8")
    return tmp


def good_rules():
    lv = lambda L: {"level": L, "min_class": "H", "max_class": "I", "date": "2026-11-19", "source": "org page",
                    "requirements": [{"id": "x", "text": "y", "date": "2026-11-19", "source": "org page"}]}
    return {"date": "2026-11-19", "source": "organisation pages", "organisations": [
        {"id": "NAR", "levels": [lv(L) for L in v.CERT_LEVELS]}, {"id": "TRA", "levels": [lv(L) for L in v.CERT_LEVELS]}]}


def test_c2_good(env, tmp_path):
    _, eng, ui = env
    ok, msg = v.c2(eng, ui, _rules_root(tmp_path / "r", good_rules()))
    assert ok, msg


@pytest.mark.parametrize("fault", ["filedate", "rulesource", "level", "override", "banner"])
def test_c2_faults(env, tmp_path, fault):
    _, eng, ui = env
    r = good_rules()
    if fault == "filedate":
        r["date"] = None
    elif fault == "rulesource":
        r["organisations"][1]["levels"][0]["requirements"][0]["source"] = ""
    elif fault == "level":
        r["organisations"][0]["levels"].pop()
    elif fault == "override":
        eng["cert"]["override_changes_verdict"] = False
    elif fault == "banner":
        ui["cert"]["banner"] = "Check the rules."
    assert not v.c2(eng, ui, _rules_root(tmp_path / "r", r))[0]


# ----------------------------------------------------------------------------- diff, stale, bytes

def test_d1_good(env):
    _, eng, _ = env
    ok, msg = v.d1(eng)
    assert ok, msg


def test_d1_missed_change(env):
    _, eng, _ = env
    eng["diff"]["cases"][0]["changed"].pop()
    assert not v.d1(eng)[0]


def test_d1_wrong_delta(env):
    _, eng, _ = env
    eng["diff"]["cases"][0]["kpis"][0]["delta"] = 100.4
    assert not v.d1(eng)[0]


def test_x1_good_and_faults(env):
    _, eng, _ = env
    assert v.x1(eng)[0]
    e = copy.deepcopy(eng)
    e["stale"]["reports"]["flight"]["flight"]["named"] = False
    assert not v.x1(e)[0]
    e = copy.deepcopy(eng)
    e["stale"]["own_inputs"]["card_fields"]["stale_modules"] = ["flight"]
    assert not v.x1(e)[0]
    e = copy.deepcopy(eng)
    del e["stale"]["reports"]["design_review"]
    assert not v.x1(e)[0]
    e = copy.deepcopy(eng)
    e["stale"]["quoted"]["flight"] = ["flight", "aero"]      # a quoted module left unmeasured
    assert not v.x1(e)[0]


def test_b1_good_and_faults(env):
    _, eng, _ = env
    assert v.b1(eng)[0]
    e = copy.deepcopy(eng)
    e["byte_identity"]["flyday_reset_identical"] = False
    assert not v.b1(e)[0]
    e = copy.deepcopy(eng)
    e["byte_identity"].update(files=4, identical=4)
    assert not v.b1(e)[0]


# ----------------------------------------------------------------------------- simple mode

def test_simple_static_flags_physics(tmp_path):
    p = tmp_path / "app/ui/shell/js/pages"
    p.mkdir(parents=True)
    (p / "simple.js").write_text("const x = Math.min(1, 2);\n// Math.sqrt in a comment is fine\n", encoding="utf-8")
    assert v.simple_static(tmp_path) == []
    (p / "simple_more.js").write_text("const v = Math.sqrt(2 * g * h);\n", encoding="utf-8")
    assert v.simple_static(tmp_path)
    (p / "simple_more.js").write_text("const q = 0.5 * rho * v ** 2;\n", encoding="utf-8")
    assert v.simple_static(tmp_path)
    e = tmp_path / "engine/rocketstudio/api"
    e.mkdir(parents=True)
    (p / "simple_more.js").unlink()
    (e / "t17_simple.py").write_text("import math\nx = math.pi * 9.80665\n", encoding="utf-8")
    assert len(v.simple_static(tmp_path)) >= 2


def test_s1_ui_faults(env, monkeypatch):
    _, _, ui = env
    monkeypatch.setattr(v, "simple_static", lambda root=None: [])
    assert v.s1(ui)[0]
    u = copy.deepcopy(ui)
    u["simple"]["ork"]["steps"][2]["numbers"][0]["module_page"] = "1.44 cal"
    assert not v.s1(u)[0]
    u = copy.deepcopy(ui)
    u["simple"]["kit"]["steps"].pop()
    assert not v.s1(u)[0]
    u = copy.deepcopy(ui)
    u["simple"]["kit"]["modules_solved"] = ["design", "flight"]
    assert not v.s1(u)[0]


def _timed(tmp: Path, total=420.0, **kw):
    make_pdf(tmp / "owner" / "card.pdf", [["Flight card", "Flyer A"]])
    sha = hashlib.sha256((tmp / "owner" / "card.pdf").read_bytes()).hexdigest()
    d = {"source": "owner", "recorded_by": "owner", "minutes": int(total // 60), "seconds": total - 60 * int(total // 60),
         "total_s": total, "start": "ork", "code_hash": "H", "pdf": {"file": "owner/card.pdf", "sha256": sha}}
    d.update(kw)
    return d


@pytest.fixture()
def fake_hash(monkeypatch):
    mod = types.ModuleType("run_T17")
    mod.code_hash = lambda: "H"
    monkeypatch.setitem(sys.modules, "run_T17", mod)


def test_s2_good(tmp_path, fake_hash):
    ok, msg = v.s2(_timed(tmp_path), out=tmp_path)
    assert ok, msg


@pytest.mark.parametrize("fault", ["absent", "source", "slow", "sum", "start", "hash", "pdf"])
def test_s2_faults(tmp_path, fake_hash, fault):
    d = _timed(tmp_path, total=601.0 if fault == "slow" else 420.0)
    if fault == "absent":
        d = None
    elif fault == "source":
        d["source"] = "webview2"
    elif fault == "sum":
        d["minutes"] = 3
    elif fault == "start":
        d["start"] = "example"
    elif fault == "hash":
        d["code_hash"] = "other"
    elif fault == "pdf":
        d["pdf"]["sha256"] = "0" * 64
    assert not v.s2(d, out=tmp_path)[0]


# ----------------------------------------------------------------------------- help, katex

def test_k1_ui_faults(env, monkeypatch):
    _, _, ui = env
    monkeypatch.setattr(v, "help_static", lambda root=None: [])
    assert v.k1(ui)[0]
    for change in ({"has_button": False}, {"katex_errors": 1}, {"inputs": 0}, {"result": "1,841 m"}, {"reference": ""}):
        u = copy.deepcopy(ui)
        u["kpi_calc"]["flight"]["cards"][0].update(change)
        assert not v.k1(u)[0], change
    u = copy.deepcopy(ui)
    del u["kpi_calc"]["designer"]
    assert not v.k1(u)[0]


def test_help_static_flags_missing_refs(monkeypatch):
    import rocketstudio
    mod = types.ModuleType("rocketstudio.help.content")
    bib = {"sutton": {"source": "Sutton & Biblarz", "section": "ch. 3"}}
    mod.bibliography = lambda: bib
    mod.calculations = lambda: [{"id": "isp", "refs": ["sutton"]}]
    mod.methods_pages = lambda: [{"module": m, "blocks": [{"type": "equation", "tex": "x", "refs": ["sutton"]}]} for m in v.V01_MODULES]
    mod.glossary = lambda: [{"term": t} for t in v.GLOSSARY_REQUIRED] + [{"term": f"t{i}"} for i in range(v.GLOSSARY_MIN)]
    pkg = types.ModuleType("rocketstudio.help")
    pkg.content = mod
    monkeypatch.setitem(sys.modules, "rocketstudio.help", pkg)
    monkeypatch.setitem(sys.modules, "rocketstudio.help.content", mod)
    monkeypatch.setattr(rocketstudio, "help", pkg, raising=False)
    assert v.help_static() == []
    mod.calculations = lambda: [{"id": "isp", "refs": ["nobody"]}]
    assert v.help_static()
    mod.calculations = lambda: [{"id": "isp", "refs": ["sutton"]}]
    bib["sutton"]["section"] = ""
    assert v.help_static()


def test_k2_ui_faults(env, monkeypatch):
    _, _, ui = env
    monkeypatch.setattr(v, "about_static", lambda root=None: [])
    assert v.k2(ui)[0]
    for path, val in ((("help", "offline"), False), (("help", "glossary", "terms"), 3)):
        u = copy.deepcopy(ui)
        d = u
        for k in path[:-1]:
            d = d[k]
        d[path[-1]] = val
        assert not v.k2(u)[0]
    u = copy.deepcopy(ui)
    u["help"]["about"]["exceptions_shown"] = ["EX-01"]
    assert not v.k2(u)[0]
    u = copy.deepcopy(ui)
    u["help"]["methods"][0]["katex_errors"] = 2
    assert not v.k2(u)[0]


def _katex_root(tmp: Path, version="0.19.1", bad_sha=False, row=True) -> Path:
    ui = tmp / "app/ui/shell"
    (ui / "vendor/katex/fonts").mkdir(parents=True)
    files = []
    for rel, data in (("vendor/katex/katex.min.js", b"js"), ("vendor/katex/katex.min.css", b"css"),
                      ("vendor/katex/fonts/KaTeX_Main-Regular.woff2", b"w2")):
        (ui / rel).write_bytes(data)
        files.append({"path": rel, "sha256": hashlib.sha256(b"x" if bad_sha else data).hexdigest()})
    (ui / "vendor/katex/LICENSE").write_text("MIT", encoding="utf-8")
    (ui / "vendor/manifest.json").write_text(json.dumps({"packages": [{"name": "KaTeX", "version": version, "tag": "v0.19.1",
                                                                       "commit": "8000fbd", "licence_file": "vendor/katex/LICENSE", "files": files}]}), encoding="utf-8")
    (tmp / "docs").mkdir()
    (tmp / "docs/licences.md").write_text("| KaTeX | MIT | v0.19.1 | x | y | Bundled (T17) |\n" if row else "", encoding="utf-8")
    (ui / "index.html").write_text("<script src=/static/vendor/katex/katex.min.js></script>", encoding="utf-8")
    return tmp


def test_k3_good_and_faults(tmp_path):
    assert v.k3(_katex_root(tmp_path / "a"))[0]
    assert not v.k3(_katex_root(tmp_path / "b", version="0.16.9"))[0]
    assert not v.k3(_katex_root(tmp_path / "c", bad_sha=True))[0]
    assert not v.k3(_katex_root(tmp_path / "d", row=False))[0]
    r = _katex_root(tmp_path / "e")
    (r / "app/ui/shell/help.js").write_text('import x from "https://cdn.example/katex.js";', encoding="utf-8")
    assert not v.k3(r)[0]


# ----------------------------------------------------------------------------- carry-overs, page path

def test_m1_good_and_faults(env):
    _, _, ui = env
    ok, msg = v.m1(ui)
    assert ok, msg
    u = copy.deepcopy(ui)
    u["sigma_units"]["cards"][-1]["sigma"] = "± 5.12e-4 MPa"
    ok, msg = v.m1(u)
    assert not ok and "max_q" in msg
    u = copy.deepcopy(ui)
    u["sigma_units"]["cards"][-1]["delta"] = "+3.00e-4 MPa"
    assert not v.m1(u)[0]
    u = copy.deepcopy(ui)
    u["sigma_units"]["cards"] = u["sigma_units"]["cards"][:2]
    assert not v.m1(u)[0]


def _q1_root(tmp: Path, t6_ok=True, known="@{ 'verify_T15' = @('B1'); 'verify_T17' = @('S2') }") -> Path:
    (tmp / "tools").mkdir(parents=True)
    t6 = (ROOT / "tools" / "run_T6.ps1").read_text(encoding="utf-8")
    if not t6_ok:
        t6 = t6.replace("@('Up', 'Disconnected')", "@('Up')")
    (tmp / "tools" / "run_T6.ps1").write_text(t6, encoding="utf-8")
    (tmp / "tools" / "run_T17.ps1").write_text(f"$KnownFailures = {known}\n# writes known_failures.json\n", encoding="utf-8")
    return tmp


def test_q1(tmp_path):
    ok, msg = v.q1(_q1_root(tmp_path / "a"))
    assert ok, msg
    assert not v.q1(_q1_root(tmp_path / "b", t6_ok=False))[0]
    assert not v.q1(_q1_root(tmp_path / "c", known="@{ 'verify_T15' = @('B1', 'R1') }"))[0]
    assert not v.q1(_q1_root(tmp_path / "d", known="@{ 'verify_T15' = @('B1'); 'verify_T16' = @('W1') }"))[0]
    assert not v.q1(_q1_root(tmp_path / "e", known="@{ 'verify_T15' = @('B1'); 'verify_T17' = @('S2', 'R2') }"))[0]


def test_p1_good_and_faults(env):
    _, _, ui = env
    assert v.p1(ui)[0]
    u = copy.deepcopy(ui)
    u["perf"]["page_switch"]["reports"]["first_ms"] = 150.0
    assert not v.p1(u)[0]
    u = copy.deepcopy(ui)
    u["perf"]["page_switch"]["help"]["later_ms"] = [10.0, 12.0]
    assert not v.p1(u)[0]
    u = copy.deepcopy(ui)
    del u["perf"]["page_switch"]["simple"]
    assert not v.p1(u)[0]


def test_u1_good_and_faults(env):
    tmp, _, ui = env
    assert v.u1(ui, tmp)[0]
    u = copy.deepcopy(ui)
    u["coverage"]["UX-C19"] = [{"name": "sigma unit", "ok": False}]
    assert not v.u1(u, tmp)[0]
    u = copy.deepcopy(ui)
    u["console_errors"] = 1
    assert not v.u1(u, tmp)[0]
    u = copy.deepcopy(ui)
    u["screenshots"] = [s for s in u["screenshots"] if s["theme"] == "dark"]
    assert not v.u1(u, tmp)[0]


def good_cap():
    cap = {"task": "T17", "mode": "app", "etw_ok": True, "app_events_not_excepted": 0, "app_dns_not_excepted": 0,
           "app_events_loopback": 400, "network": {"default_routes": 1}}
    return cap, {"tour": {"pages": list(v.NEW_PAGES), "pdf_exported": 2, "errors": []}}


def test_n2_good_and_faults():
    cap, tour = good_cap()
    assert v.n2(cap, tour)[0]
    c = copy.deepcopy(cap)
    c["app_dns_not_excepted"] = 1
    assert not v.n2(c, tour)[0]
    t = copy.deepcopy(tour)
    t["tour"]["pdf_exported"] = 0
    assert not v.n2(cap, t)[0]
    t = copy.deepcopy(tour)
    t["tour"]["pages"].remove("help")
    assert not v.n2(cap, t)[0]
    c = copy.deepcopy(cap)
    c["task"] = "T16"
    assert not v.n2(c, tour)[0]


def test_x2_flags_branding_and_offbox(tmp_path):
    p = tmp_path / "app/ui/shell/js/pages"
    p.mkdir(parents=True)
    (p / "reports.js").write_text('const t = "Report";\n', encoding="utf-8")
    assert v.x2(tmp_path)[0]
    (p / "help.js").write_text('const t = "Made with OpenRocket";\n', encoding="utf-8")
    assert not v.x2(tmp_path)[0]
    (p / "help.js").write_text('const t = "Import an .ork file (OpenRocket)";\nfetch("https://example.com/x");\n', encoding="utf-8")
    ok, msg = v.x2(tmp_path)
    assert not ok and "off this computer" in msg
