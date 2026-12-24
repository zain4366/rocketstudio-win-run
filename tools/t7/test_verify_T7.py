"""Negative tests for verify_T7: every check FAILs on a planted violation and PASSes on a clean
synthetic measurement (T7 checks-first commit). Run: python -m pytest tools/t7/test_verify_T7.py"""

import copy
import json
import math
import struct
import sys
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import verify_T7 as v  # noqa: E402

SRC = "Some Author, A Title, 2020, Table 1 p. 10"


def png(path: Path, w: int, h: int = 10) -> None:
    raw = b"".join(b"\x00" + b"\x00\x00\x00" * w for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def run(fn, *a, **k):
    ok, msg = fn(*a, **k)
    return bool(ok), msg


# ------------------------------------------------------------------ L1, L2 (data folder)

@pytest.fixture()
def data(tmp_path):
    d = tmp_path / "propellants"
    (d / "tables").mkdir(parents=True)
    lib = {"liquids": [{"id": n, "name": n, "source": SRC} for n in v.PRP04_LIQUIDS],
           "hybrid_pairs": [{"id": n, "name": n, "source": SRC} for n in v.PRP04_HYBRIDS],
           "solids": [{"id": n, "name": n, "source": SRC} for n in v.PRP04_SOLIDS]}
    (d / "library.json").write_text(json.dumps(lib))
    (d / "ingredients.json").write_text(json.dumps({"ingredients": [{"id": "HTPB", "source": SRC}]}))
    (d / "loss_methods.json").write_text(json.dumps({"methods": [{"id": "divergence", "source": SRC}]}))
    (d / "tables" / "lox_rp1.json").write_text(json.dumps({"id": "lox_rp1", "source": SRC}))
    return d


def edit(path: Path, fn):
    doc = json.loads(path.read_text())
    fn(doc)
    path.write_text(json.dumps(doc))


def test_L1_pass_and_negatives(data):
    assert run(v.l1, data)[0]
    edit(data / "library.json", lambda d: d["solids"][0].pop("source"))
    ok, msg = run(v.l1, data)
    assert not ok and "no source" in msg


def test_L1_fails_on_missing_prp04_entry(data):
    edit(data / "library.json", lambda d: d["hybrid_pairs"].pop())
    ok, msg = run(v.l1, data)
    assert not ok and "PRP-04" in msg


def test_L1_fails_on_table_or_ingredient_without_source(data):
    edit(data / "tables" / "lox_rp1.json", lambda d: d.update(source=""))
    assert not run(v.l1, data)[0]
    edit(data / "tables" / "lox_rp1.json", lambda d: d.update(source=SRC))
    edit(data / "ingredients.json", lambda d: d["ingredients"][0].update(source="x"))
    assert not run(v.l1, data)[0]


def guard(doc):
    bad = []

    def walk(x, path=""):
        if isinstance(x, dict):
            for k, val in x.items():
                if k in ("mixing", "casting", "recipe", "cure_time_h"):
                    bad.append(f"{path}/{k}")
                walk(val, f"{path}/{k}")
        elif isinstance(x, list):
            for i, y in enumerate(x):
                walk(y, f"{path}[{i}]")
    walk(doc)
    return bad


PROBES = [{"id": f"p{i}", "mixing": "x"} for i in range(v.PROBES_MIN)]


def test_L2_pass_and_negatives(data):
    assert run(v.l2, data, guard, PROBES)[0]
    # a bundled file with a manufacturing field
    edit(data / "library.json", lambda d: d["solids"][0].update(casting="pour at ..."))
    ok, msg = run(v.l2, data, guard, PROBES)
    assert not ok and "library.json" in msg


def test_L2_fails_when_guard_accepts_a_probe_or_too_few_probes(data):
    ok, msg = run(v.l2, data, lambda doc: [], PROBES)          # a guard that rejects nothing
    assert not ok and "accepted" in msg
    assert not run(v.l2, data, guard, PROBES[:3])[0]


# ------------------------------------------------------------------ engine.json checks

def opt_row(pair, of_opt, isp, of_ref, isp_ref, lo, hi):
    return {"pair": pair, "of_opt": of_opt, "isp_opt_s": isp, "band": [lo, hi], "at_edge": False,
            "band_rel": v.TABLE_ISP_RESOLUTION_S / isp_ref,
            "ref": {"of": of_ref, "isp_s": isp_ref, "citation": SRC, "case_id": "V-THERMO-20"},
            "t1_points": {"n": 4, "max_rel": 0.0}}


@pytest.fixture()
def eng():
    return {
        "source": "laptop-cea",
        "library": {"records": [{"id": "LOX/RP-1", "cea": True, "solved": True, "source_tag": "NASA CEA 3.3.4"},
                                {"id": "GOX/PMMA", "cea": False, "status": "unavailable", "reason": "PMMA unresolved"}]},
        "optimum": [opt_row("LOX/RP-1", 2.59, 299.7, 2.56, 300, 2.44, 2.74),
                    opt_row("LOX/LH2", 4.1, 389.3, 4.02, 391, 3.6, 4.7)],
        "published_solids": [
            {"id": "KNSB", "source_tag": "NASA CEA 3.3.4", "ours": {"Tc_K": 1599.5, "cstar_m_s": 911.1},
             "ref": {"Tc_K": 1600, "cstar_m_s": 911, "citation": SRC}},
            {"id": "KNDX", "source_tag": "NASA CEA 3.3.4", "ours": {"Tc_K": 1712.0, "cstar_m_s": 909.0},
             "ref": {"Tc_K": 1710, "cstar_m_s": 912, "citation": SRC}}],
        "fallback": {"cases": [
            {"name": "cea_available", "kind": "cea", "label": "NASA CEA 3.3.4", "badge": "VERIFIED"},
            {"name": "cea_removed_table", "kind": "table", "label": "Embedded table (NASA CEA 3.3.4)", "badge": "ESTIMATE"},
            {"name": "no_table_screening", "kind": "screening", "label": "Screening estimate", "badge": "ESTIMATE"},
            {"name": "physics_refusal", "kind": None, "error_code": "FROZEN_CONDENSED_UNSUPPORTED"}],
            "estimate_badges": {"n": 40, "with_estimate": 40}},
        "sweep": {"points": 400, "workers": 4, "pool_vs_serial_max_rel": 0.0, "serial_s": 3.4, "pool_s": 1.3,
                  "failed_points": 0, "heat_map": {"cells": 1025, "finite": 1025}},
        "cancel": {"cancel_ms": [40, 55, 61, 48, 90], "progress_after_cancel": 0, "workers_alive_after": 0},
    }


@pytest.fixture()
def e2e(tmp_path, monkeypatch):
    monkeypatch.setattr(v, "OUT", tmp_path)
    (tmp_path / "ui").mkdir()
    shots = []
    for tab in v.TABS:
        for th in v.THEMES:
            f = f"propellants_{tab.lower()}_{th}_1536x864.png"
            png(tmp_path / "ui" / f, 1536)
            shots.append({"tab": tab, "theme": th, "file": f, "w": 1536, "h": 864, "dpr": 1,
                          "console_errors": [], "overflow_x": False})
    return {"source": "webview2", "screenshots": shots,
            "coverage": {i: [{"name": "x", "ok": True}] for i in v.UX_IDS},
            "estimate": {"badge_shown": True, "source_tag_shown": True},
            "jobs": {"events_in_order": True, "progress_events": 6, "progress_after_cancel": 0, "cancel_ms": 70,
                     "page_switch_during_sweep_ms": 41.0}}


def test_engine_checks_pass_on_clean_data(eng, e2e):
    for fn in (v.l3, v.o1, v.s1, v.f1, v.w1):
        ok, msg = run(fn, eng)
        assert ok, msg
    ok, msg = run(v.j1, eng, e2e, False)
    assert ok, msg


def test_engine_checks_need_the_laptop_source(eng, e2e):
    eng["source"] = "cloud-fake"
    for fn in (v.l3, v.o1, v.s1, v.f1, v.w1):
        assert not run(fn, eng)[0]
    assert not run(v.j1, eng, e2e, False)[0]
    for fn in (v.l3, v.o1, v.s1, v.f1, v.w1):
        assert not run(fn, None)[0]


def test_L3_negatives(eng):
    e = copy.deepcopy(eng)
    e["library"]["records"][0]["solved"] = False
    assert not run(v.l3, e)[0]
    e = copy.deepcopy(eng)
    e["library"]["records"][0]["source_tag"] = "Embedded table"
    assert not run(v.l3, e)[0]
    e = copy.deepcopy(eng)
    e["library"]["records"][1].pop("reason")
    assert not run(v.l3, e)[0]


def test_O1_negatives(eng):
    e = copy.deepcopy(eng)
    e["optimum"][0]["isp_opt_s"] = 300 * (1 + 0.016)          # 1.6 % off the table
    assert not run(v.o1, e)[0]
    e = copy.deepcopy(eng)
    e["optimum"][1]["band"] = [4.1, 4.7]                      # table optimum 4.02 outside the band
    ok, msg = run(v.o1, e)
    assert not ok and "outside our band" in msg
    e = copy.deepcopy(eng)
    e["optimum"][0]["band_rel"] = 0.01                        # band widened beyond the table's resolution
    assert not run(v.o1, e)[0]
    e = copy.deepcopy(eng)
    e["optimum"][0]["t1_points"]["max_rel"] = 2e-9
    assert not run(v.o1, e)[0]
    e = copy.deepcopy(eng)
    e["optimum"][0]["at_edge"] = True
    assert not run(v.o1, e)[0]
    e = copy.deepcopy(eng)
    e["optimum"].pop()
    assert not run(v.o1, e)[0]
    e = copy.deepcopy(eng)
    e["optimum"][0]["ref"]["citation"] = ""
    assert not run(v.o1, e)[0]


def test_S1_negatives(eng):
    e = copy.deepcopy(eng)
    e["published_solids"][0]["ours"]["Tc_K"] = 1600 * 1.016
    ok, msg = run(v.s1, e)
    assert not ok and "KNSB Tc_K" in msg
    e = copy.deepcopy(eng)
    e["published_solids"][1]["ours"]["cstar_m_s"] = 912 * 0.984
    assert not run(v.s1, e)[0]
    e = copy.deepcopy(eng)
    e["published_solids"][1]["ref"]["citation"] = " "
    assert not run(v.s1, e)[0]
    e = copy.deepcopy(eng)
    e["published_solids"][0]["source_tag"] = "Screening estimate"
    assert not run(v.s1, e)[0]


def test_F1_negatives(eng):
    e = copy.deepcopy(eng)
    e["fallback"]["cases"][2]["badge"] = "VERIFIED"           # screening result shown as verified
    assert not run(v.f1, e)[0]
    e = copy.deepcopy(eng)
    e["fallback"]["cases"][1]["label"] = ""                   # source not named
    assert not run(v.f1, e)[0]
    e = copy.deepcopy(eng)
    e["fallback"]["cases"][1]["kind"] = "screening"           # chain order broken
    assert not run(v.f1, e)[0]
    e = copy.deepcopy(eng)
    e["fallback"]["cases"][3] = {"name": "physics_refusal", "kind": "table", "label": "Embedded table"}
    assert not run(v.f1, e)[0]
    e = copy.deepcopy(eng)
    e["fallback"]["estimate_badges"]["with_estimate"] = 39
    assert not run(v.f1, e)[0]


def test_W1_negatives(eng):
    e = copy.deepcopy(eng)
    e["sweep"]["pool_vs_serial_max_rel"] = 2e-12
    assert not run(v.w1, e)[0]
    e = copy.deepcopy(eng)
    e["sweep"]["heat_map"]["finite"] = 1000
    assert not run(v.w1, e)[0]
    e = copy.deepcopy(eng)
    e["sweep"]["workers"] = 1
    assert not run(v.w1, e)[0]


def test_J1_negatives(eng, e2e):
    e = copy.deepcopy(eng)
    e["cancel"]["cancel_ms"][2] = 201
    ok, msg = run(v.j1, e, e2e, False)
    assert not ok and "cancel worst" in msg
    e = copy.deepcopy(eng)
    e["cancel"]["cancel_ms"] = [50, 60]
    assert not run(v.j1, e, e2e, False)[0]
    e = copy.deepcopy(eng)
    e["cancel"]["workers_alive_after"] = 1
    assert not run(v.j1, e, e2e, False)[0]
    u = copy.deepcopy(e2e)
    u["jobs"]["cancel_ms"] = 250
    assert not run(v.j1, eng, u, False)[0]
    u = copy.deepcopy(e2e)
    u["jobs"]["page_switch_during_sweep_ms"] = 150.0
    assert not run(v.j1, eng, u, False)[0]
    u = copy.deepcopy(e2e)
    u["jobs"]["progress_after_cancel"] = 2
    assert not run(v.j1, eng, u, False)[0]
    u = copy.deepcopy(e2e)
    u["source"] = "chrome-cloud"
    assert not run(v.j1, eng, u, False)[0]


# ------------------------------------------------------------------ D1

def loss_doc():
    a = math.radians(15.0)
    rows = [{"id": "divergence", "method": "Conical nozzle", "citation": SRC, "kind": "analytic", "label": "analytic",
             "fraction": 0.016, "factor": (1 + math.cos(a)) / 2, "inputs": {"half_angle_rad": a}}]
    for lid in ("boundary_layer", "kinetic", "two_phase"):
        rows.append({"id": lid, "method": "m", "citation": SRC, "kind": "correlation", "label": "ESTIMATE", "fraction": 0.01})
    rows.append({"id": "erosion", "method": "m", "citation": SRC, "kind": "analytic", "label": "analytic", "fraction": 0.0})
    return {"rows": rows, "ideal": {"Isp_vac_s": 250.0}, "delivered": {"Isp_vac_s": 238.0}, "badge": "ESTIMATE"}


def test_D1_pass_and_negatives():
    assert run(v.d1, loss_doc())[0]
    d = loss_doc(); d["rows"][1]["label"] = "VERIFIED"
    assert not run(v.d1, d)[0]
    d = loss_doc(); d["rows"][2]["citation"] = ""
    assert not run(v.d1, d)[0]
    d = loss_doc(); d["rows"].pop()
    ok, msg = run(v.d1, d)
    assert not ok and "erosion" in msg
    d = loss_doc(); d["delivered"]["Isp_vac_s"] = 251.0
    assert not run(v.d1, d)[0]
    d = loss_doc(); d["rows"][0]["factor"] = 0.99
    assert not run(v.d1, d)[0]
    d = loss_doc(); d["badge"] = "VERIFIED"
    assert not run(v.d1, d)[0]
    d = loss_doc(); d["rows"][3]["fraction"] = -0.01
    assert not run(v.d1, d)[0]


# ------------------------------------------------------------------ P1

def test_P1_pass_and_negatives(e2e, tmp_path):
    assert run(v.p1, e2e)[0]
    u = copy.deepcopy(e2e); u["screenshots"] = [s for s in u["screenshots"] if not (s["tab"] == "Sweeps" and s["theme"] == "light")]
    ok, msg = run(v.p1, u)
    assert not ok and "Sweeps light" in msg
    u = copy.deepcopy(e2e); u["screenshots"][0]["console_errors"] = ["TypeError"]
    assert not run(v.p1, u)[0]
    u = copy.deepcopy(e2e); u["screenshots"][0]["overflow_x"] = True
    assert not run(v.p1, u)[0]
    u = copy.deepcopy(e2e); u["coverage"]["UX-PR3"] = [{"name": "heat map", "ok": False}]
    assert not run(v.p1, u)[0]
    u = copy.deepcopy(e2e); u["estimate"]["badge_shown"] = False
    assert not run(v.p1, u)[0]
    u = copy.deepcopy(e2e); u["source"] = "chrome-cloud"
    assert not run(v.p1, u)[0]
    png(tmp_path / "ui" / e2e["screenshots"][0]["file"], 1280)       # wrong width
    assert not run(v.p1, e2e)[0]


# ------------------------------------------------------------------ C1

@pytest.fixture()
def ui(tmp_path):
    u = tmp_path / "shell"
    (u / "js" / "pages").mkdir(parents=True)
    (u / "css").mkdir()
    (u / "vendor").mkdir()
    (u / "js" / "pages" / "propellants.js").write_text(
        'import { pageFrame } from "../shell.js";\nimport { kpi } from "../components/kpi.js";\n'
        'import { card } from "../components/card.js";\nimport { plot } from "../components/plot.js";\n'
        'const P = new URL("../../vendor/plotly/plotly-cartesian.min.js", import.meta.url);\n'
        'pageFrame("propellants", {}); kpi({}); card({}); plot({}); h("table.title-block"); h("figure.sheet-figure");\n'
        'Plotly.newPlot(el, [{ type: "heatmap" }]);\n')
    (u / "css" / "tokens.css").write_text(":root { --accent: #3B82F6; }\n")
    (u / "css" / "components.css").write_text(".x { color: var(--accent); }\n")
    (u / "vendor" / "manifest.json").write_text(json.dumps({"packages": [{"name": "Plotly.js", "use": "heat maps (ADR-008); shipped"}]}))
    spec = tmp_path / "x.spec"
    spec.write_text('UI_SKIP = ("bench/", "vendor/echarts/")\n')
    return u, spec


def test_C1_pass_and_negatives(ui):
    u, spec = ui
    assert run(v.c1, u, spec)[0], run(v.c1, u, spec)[1]
    (u / "css" / "components.css").write_text(".x { color: #ff0000; }\n")
    ok, msg = run(v.c1, u, spec)
    assert not ok and "colour literal" in msg
    (u / "css" / "components.css").write_text(".x { color: var(--accent); }\n")
    spec.write_text('UI_SKIP = ("bench/", "vendor/plotly/", "vendor/echarts/")\n')
    assert not run(v.c1, u, spec)[0]
    spec.write_text('UI_SKIP = ("bench/", "vendor/echarts/")\n')
    page = u / "js" / "pages" / "propellants.js"
    good = page.read_text()
    page.write_text(good.replace("pageFrame(", "frame("))
    assert not run(v.c1, u, spec)[0]
    page.write_text(good + 'import x from "../../vendor/echarts/echarts.min.js";\n')
    assert not run(v.c1, u, spec)[0]
    page.write_text(good.replace("heatmap", "contour"))
    assert not run(v.c1, u, spec)[0]
    page.write_text(good.replace("plot({});", ""))
    assert not run(v.c1, u, spec)[0]
    page.write_text(good)
    (u / "vendor" / "manifest.json").write_text(json.dumps({"packages": [{"name": "Plotly.js", "use": "benchmark candidate; not in the installer"}]}))
    assert not run(v.c1, u, spec)[0]


# ------------------------------------------------------------------ N1

def cap():
    off = {"app_events_not_excepted": 0, "app_dns_not_excepted": 0, "app_events_excepted": 32, "app_dns_excepted": 2,
           "exceptions_applied": [{"id": "EX-01"}], "app_events_loopback": 500, "network": {"default_routes": 1}}
    tour = {"tour": {"pages_visited": 23, "duration_s": 108.0, "external": [],
                     "actions": ["demo job cancelled", "propellant solve solved", "propellant sweep done"]}}
    return off, tour


def test_N1_pass_and_negatives():
    off, tour = cap()
    assert run(v.n1, off, tour, {"code_hash": "a"}, "a")[0]
    o = dict(off, app_events_not_excepted=1)
    assert not run(v.n1, o, tour)[0]
    o = dict(off, app_dns_not_excepted=1)
    assert not run(v.n1, o, tour)[0]
    o = dict(off, exceptions_applied=[{"id": "EX-01"}, {"id": "EX-99"}])     # not in shared/offline_exceptions.json
    assert not run(v.n1, o, tour)[0]
    o = dict(off, network={"default_routes": 0})
    assert not run(v.n1, o, tour)[0]
    o = dict(off, app_events_loopback=0)
    assert not run(v.n1, o, tour)[0]
    t = copy.deepcopy(tour); t["tour"]["actions"] = ["demo job cancelled"]
    ok, msg = run(v.n1, off, t)
    assert not ok and "propellant" in msg
    t = copy.deepcopy(tour); t["tour"]["duration_s"] = 60
    assert not run(v.n1, off, t)[0]
    assert not run(v.n1, off, tour, {"code_hash": "old"}, "new")[0]
    assert not run(v.n1, None, tour)[0]
