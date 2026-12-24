"""Negative and positive tests of verify_T22 (T22 "Checks first"): every measured check refuses other sources and data that misses its
threshold by a little, and passes data that meets it. Synthetic inputs only; nothing here measures anything."""

from __future__ import annotations

import copy
import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

import verify_T22 as V  # noqa: E402


def _c(cid):
    return V._case(ROOT, cid)


def _addons():
    c = _c("V-AERO-03")
    rows = [{"kind": i["kind"], "item": i["item"], "c_w": (i["c_w"] if "c_w" in i else i["C_w"] * V.q_ratio(i["h_mm"], i["delta_mm"])) * 1.05}
            for i in c["items"]]
    q = [{"item": i["item"], "delta_mm": i["delta_mm"], "q_ratio": V.q_ratio(i["h_mm"], i["delta_mm"])} for i in c["q_ratios"]]
    return {"rows": rows, "q_rows": q, "reported": {"half_bodies": [{"C_w": 0.04}], "windshield": {"cd_ours": 0.033, "cd_measured": [0.03, 0.04]}}}


def _rasaero():
    c = _c("V-AERO-02")
    return {"cd": [{"mach": m, "rasaero": v, "ours": v * 1.1} for m, v in c["rasaero"]["cd_power_off"]],
            "cp": [{"mach": m, "rasaero": v, "ours": v - 1} for m, v in c["rasaero"]["cp_percent_length"]],
            "tunnel": [{"mach": m, "tunnel": v, "ours": v * 0.9} for m, v in c["wind_tunnel"]["cd"]]}


def _page(n=34):
    return [{"key": f"V-AERO-02|{i}", "status": "reported"} for i in range(n)]


def _stresses():
    ro, ri, P, M = 0.05, 0.048, 400.0, 30.0
    A, I = math.pi * (ro ** 2 - ri ** 2), math.pi / 4 * (ro ** 4 - ri ** 4)
    return {"rows": [{"name": "tube", "outer_radius_m": ro, "inner_radius_m": ri, "axial_N": P, "moment_N_m": M,
                      "compression_Pa": P / A + M * ro / I, "tension_Pa": -P / A + M * ro / I}],
            "fins": [{"name": "fins", "force_N": 20.0, "arm_m": 0.04, "root_moment_N_m": 0.8, "root_chord_m": 0.1, "thickness_m": 0.003,
                      "root_stress_Pa": 6 * 0.8 / (0.1 * 0.003 ** 2)}],
            "unknown_material": {"margin": None, "message": "no value on file"}}


def _flutter_example():
    c = _c("V-STR-01")
    return {"rows": [dict(e) for e in c["examples"]], "intermediate": dict(c["printed"]), "eq18_constant_psi": 39.294}


def _flutter_fin(name, t_c, verdict_of=None):
    f = {"name": name, "shear_modulus_Pa": 4.1e9, "aspect_ratio": 0.6, "taper_ratio": 0.4, "thickness_ratio": t_c, "epsilon": 0.3}
    pts = []
    for k in range(60):
        a, p, v = 340.0 - 0.2 * k, 101325.0 - 200.0 * k, 5.0 * k
        pts.append({"t_s": 0.1 * k, "speed_of_sound_m_s": a, "pressure_Pa": p, "airspeed_m_s": v,
                    "flutter_m_s": V.flutter_speed(4.1e9, a, p, 0.6, 0.4, t_c, 0.3)})
    m = min(q["flutter_m_s"] / q["airspeed_m_s"] - 1 for q in pts if q["airspeed_m_s"] > 0)
    f.update(points=pts, min_margin=m, verdict="pass" if m >= 0.25 else "warn" if m >= 0.2 else "fail")
    return f


def _buckling():
    sh = [{"radius_m": 0.05, "thickness_m": t, "E_Pa": 7e10, "poisson": 0.33, **V.sp8007(0.05, t, 7e10, 0.33)} for t in (0.0005, 0.001, 0.002, 0.004)]
    j = {"name": "joint", **{k: 5.0 for k in ("shear_N", "moment_N_m", "axial_N")}, **{f"{k}_diagram": 5.0 for k in ("shear_N", "moment_N_m", "axial_N")},
         **{f"{k}_max": 9.0 for k in ("shear_N", "moment_N_m", "axial_N")}}
    return {"shell": sh, "euler": [{"E_Pa": 7e10, "I_m4": 1e-7, "k": 1.0, "length_m": 2.0, "load_N": math.pi ** 2 * 7e10 * 1e-7 / 4}],
            "interaction": [{"name": "tube", "axial_N": 10.0, "axial_critical_N": 100.0, "moment_N_m": 1.0, "moment_critical_N_m": 20.0, "ratio": 0.15}],
            "joints": [j]}


def _heating():
    c = _c("V-AERO-04")
    tab = [{"prandtl": r["prandtl"], "N": r["N"], "mach": m, "r": v} for r in c["table"] for m, v in zip(c["mach"], r["r"])]
    pts = [{"T_K": 288.0 - 0.1 * k, "mach": 0.03 * k, "recovery_factor": 0.89} for k in range(60)]
    return {"table": tab, "identities": {"total_over_static_mach2": 1.8, "laminar_pr072": 0.72 ** 0.5, "turbulent_low_pr072": 0.72 ** (1 / 3)},
            "trajectory": {"points": pts, "max_total_K": max(q["T_K"] * (1 + 0.2 * q["mach"] ** 2) for q in pts),
                           "max_recovery_K": max(q["T_K"] * (1 + 0.2 * 0.89 * q["mach"] ** 2) for q in pts)},
            "label": "Screening only"}


def _imports():
    rt = {"apogee_m_imported": 900.0, "apogee_m_builtin": 900.0, "max_speed_m_s_imported": 150.0, "max_speed_m_s_builtin": 150.0}
    up = {"apogee_m": 850.0, "apogee_builtin_m": 900.0}
    return {"round_trip": {"3dof": dict(rt), "6dof": dict(rt)}, "cd_up_20": {"3dof": dict(up), "6dof": dict(up)},
            "cna_down_20": {"min_margin_cal": 1.0, "min_margin_builtin_cal": 1.4},
            **{k: True for k in ("per_curve_choice", "default_builtin", "source_named_in_flight", "rasaero_headers_read", "plain_headers_read", "percent_or_cp_read")},
            "errors": {c: c for c in V.IMPORT_ERRORS}}


def _high_alpha():
    body = []
    for d in (0.0, 5.0, 20.0):
        a = math.radians(d)
        body.append({"alpha_deg": d, "base_area_ratio": 1.0, "planform_ratio": 19.0, "eta_cdn": 0.85,
                     "cn": math.sin(2 * a) * math.cos(a / 2) + 0.85 * 19.0 * math.sin(a) ** 2})
    al = [float(k) for k in range(21)]
    return {"body": body, "small": {"alpha_deg": 0.1, "cp_x_m": 1.001, "cp_linear_m": 1.0, "length_m": 1.5}, "alpha_deg": al,
            "cp_x_m": [1.0 - 0.01 * x for x in al], "cn": [0.1 * x for x in al]}


def good_eng() -> dict:
    kinds = [{"kind": k, "power_on": o, "mach": 0.3, "cd_with": 0.5 + 0.01, "cd_without": 0.5, "cd_row": 0.51 - 0.5, "notes": ["note"]}
             for k in V.ADDON_KINDS for o in (False, True)]
    ins = [{"t_s": 0.1 * k, "shear_residual_rel": 1e-12, "moment_residual_rel": -1e-12, "axial_residual_rel": 0.0, "max_moment_N_m": float(k)} for k in range(20)]
    dig = {"aero": "a1", "design": "d1", "flight": "f1"}
    keys = ("structures_solves", "structures_after_flight", "stale_on_design_change", "worst_instant_in_result", "flutter_in_result",
            "buckling_in_result", "heating_in_result", "import_one_undo", "source_one_undo", "undo_restores", "addon_one_undo",
            "addon_mass_counted", "addon_survives_save_and_open")
    return {"source": "laptop", "addons": _addons(), "buildup": {"rows": kinds, "override_row": 0.02, "override_given": 0.02},
            "rasaero": _rasaero(),
            "loads": {"rockets": [{"name": f"r{i}", "instants": copy.deepcopy(ins), "worst_moment_N_m": 19.0} for i in range(3)],
                      "closed_form": {k: 1e-5 for k in ("shear_rel", "moment_rel", "max_moment_rel", "max_moment_x_rel", "axial_rel")}},
            "stresses": _stresses(), "flutter_example": _flutter_example(),
            "flutter_trajectory": {"fins": [_flutter_fin("stiff", 0.03), _flutter_fin("thin", 0.005)]},
            "buckling": _buckling(), "heating": _heating(), "imports": _imports(), "high_alpha": _high_alpha(),
            "misalignment": {"angle_deg": 0.5, "zero_angle_rad_s": 0.0, "resonance_judged": True,
                             "rows": [{"speed_m_s": 100.0, "roll_rate_rad_s": 8.0, "roll_model_rad_s": 8.0, "half_angle_rad_s": 4.0}]},
            "weathercock": {"rows": [{"wind_m_s": w, "speed_m_s": v, "angle_deg": math.degrees(math.atan2(w, v))} for w in (0.0, 2.0, 5.0, 10.0) for v in (10.0, 15.0, 20.0, 25.0, 30.0)]},
            "old_projects": {"base_commit": "abc", "projects": [{"name": f"p{i}", "engine": e, "base": dict(dig), "now": dict(dig)}
                                                              for i, e in enumerate(("3dof", "6dof", "6dof"))]},
            "module": {k: True for k in keys}}


def good_ui() -> dict:
    sw = {t: {"first_ms": 60.0, "later_ms": [30.0] * 5} for t in V.NEW_TABS}
    con = {t: {"samples": 250, "worst_text": 4.6, "worst_line": 3.1, "tabs": list(V.NEW_TABS)} for t in V.THEMES}
    kb = {"tabs": {t: {"reached": 9, "focusable": 9} for t in V.NEW_TABS}, "instant_picker_keyboard": True}
    return {"source": "webview2", "ids": {i: [{"ok": True}] for i in V.T22_IDS}, "features": {f: True for f in V.UI_FEATURES},
            "console_errors": 0, "external_requests": 0, "page_switch": sw, "contrast": con, "keyboard": kb}


ENG = {"a13": V.a13, "b13": V.b13, "r1": lambda e: V.r1(e, rows=_page()), "l1": V.l1, "l2": V.l2, "f1": V.f1, "f2": V.f2, "k1": V.k1,
       "h1": V.h1, "i1": V.i1, "a9": V.a9, "a10": V.a10, "a11": V.a11, "d1": V.d1, "m1": V.m1}
UI = {"p1": V.p1, "p2": V.p2, "p3": V.p3, "p4": V.p4}


@pytest.mark.parametrize("name", sorted(ENG))
def test_good_results_pass(name):
    ok, msg = ENG[name](good_eng())
    assert ok, msg


@pytest.mark.parametrize("name", sorted(ENG))
def test_other_sources_and_missing_parts_never_pass(name):
    for src in ("github-actions", "dev", "webview2", None):
        ok, msg = ENG[name](dict(good_eng(), source=src))
        assert not ok and "counts" in msg
    assert not ENG[name](None)[0]
    assert not ENG[name]({"source": "laptop"})[0]
    failed = {k: ({"error": "boom"} if isinstance(v, dict) else v) for k, v in good_eng().items()}
    ok, msg = ENG[name](failed)
    assert not ok and "boom" in msg


def _set(d, path, value):
    for k in path[:-1]:
        d = d[k]
    d[path[-1]] = value(d[path[-1]]) if callable(value) else value


BAD = [
    ("a13", ("addons", "rows", 0, "c_w"), lambda x: x / 1.05 * 1.101), ("a13", ("addons", "rows", 3, "c_w"), lambda x: x / 1.05 * 0.899),
    ("a13", ("addons", "rows"), lambda x: x[1:]), ("a13", ("addons", "q_rows", 3, "q_ratio"), lambda x: x * 1.01),
    ("a13", ("addons", "reported", "windshield"), {}), ("a13", ("addons", "rows", 0, "c_w"), None),
    ("b13", ("buildup", "rows", 0, "cd_with"), lambda x: x + 1e-9), ("b13", ("buildup", "rows", 2, "notes"), []),
    ("b13", ("buildup", "rows"), lambda x: x[:-1]), ("b13", ("buildup", "override_row"), 0.021),
    ("r1", ("rasaero", "cd", 0, "rasaero"), 0.297), ("r1", ("rasaero", "cp"), lambda x: x[:-1]), ("r1", ("rasaero", "tunnel", 2, "ours"), None),
    ("l1", ("loads", "rockets"), lambda x: x[:2]), ("l1", ("loads", "rockets", 1, "instants", 4, "moment_residual_rel"), 1.1e-6),
    ("l1", ("loads", "rockets", 1, "instants", 4, "shear_residual_rel"), -2e-6), ("l1", ("loads", "rockets", 0, "worst_moment_N_m"), 18.0),
    ("l1", ("loads", "closed_form", "max_moment_x_rel"), 1.1e-3), ("l1", ("loads", "rockets", 0, "instants"), lambda x: x[:19]),
    ("l2", ("stresses", "rows", 0, "compression_Pa"), lambda x: x * (1 + 1e-7)), ("l2", ("stresses", "fins", 0, "root_moment_N_m"), 0.81),
    ("l2", ("stresses", "fins"), []), ("l2", ("stresses", "unknown_material", "margin"), 1.0),
    ("f1", ("flutter_example", "rows", 1, "flutter_ft_s"), lambda x: x * 1.011), ("f1", ("flutter_example", "intermediate", "epsilon"), 0.353),
    ("f1", ("flutter_example", "intermediate", "temperature_F"), -1.0), ("f1", ("flutter_example", "eq18_constant_psi"), 39.4),
    ("f2", ("flutter_trajectory", "fins", 0, "points", 9, "flutter_m_s"), lambda x: x * (1 + 1e-7)), ("f2", ("flutter_trajectory", "fins", 1, "verdict"), "pass"),
    ("f2", ("flutter_trajectory", "fins", 0, "min_margin"), lambda x: x + 0.01), ("f2", ("flutter_trajectory", "fins"), lambda x: x[:1]),
    ("f2", ("flutter_trajectory", "fins", 0, "points"), lambda x: x[:49]),
    ("k1", ("buckling", "shell", 0, "gamma_axial"), lambda x: x * (1 + 1e-7)), ("k1", ("buckling", "shell"), lambda x: x[:3]),
    ("k1", ("buckling", "euler", 0, "load_N"), lambda x: 4 * x), ("k1", ("buckling", "interaction", 0, "ratio"), 0.1),
    ("k1", ("buckling", "joints", 0, "moment_N_m"), 5.001), ("k1", ("buckling", "joints"), []),
    ("h1", ("heating", "table", 7, "r"), lambda x: x * 1.016), ("h1", ("heating", "table"), lambda x: x[:-1]),
    ("h1", ("heating", "identities", "laminar_pr072"), 0.85), ("h1", ("heating", "trajectory", "max_total_K"), lambda x: x + 1),
    ("h1", ("heating", "label"), "Heating"),
    ("i1", ("imports", "round_trip", "6dof", "apogee_m_imported"), 900.0001), ("i1", ("imports", "cd_up_20", "3dof", "apogee_m"), 901.0),
    ("i1", ("imports", "cna_down_20", "min_margin_cal"), 1.4), ("i1", ("imports", "default_builtin"), False),
    ("i1", ("imports", "errors", "AERO_TABLE_RANGE"), None), ("i1", ("imports", "rasaero_headers_read"), None),
    ("a9", ("high_alpha", "body", 2, "cn"), lambda x: x + 1e-6), ("a9", ("high_alpha", "small", "cp_x_m"), 1.0031),
    ("a9", ("high_alpha", "alpha_deg"), lambda x: x[:-1]), ("a9", ("high_alpha", "cp_x_m", 3), None),
    ("a10", ("misalignment", "rows", 0, "roll_rate_rad_s"), 8.0001), ("a10", ("misalignment", "rows", 0, "half_angle_rad_s"), 4.1),
    ("a10", ("misalignment", "zero_angle_rad_s"), 0.1), ("a10", ("misalignment", "angle_deg"), 1.0), ("a10", ("misalignment", "resonance_judged"), False),
    ("a11", ("weathercock", "rows", 7, "angle_deg"), lambda x: x + 1e-9), ("a11", ("weathercock", "rows"), lambda x: x[:19]),
    ("d1", ("old_projects", "projects", 1, "now", "flight"), "f2"), ("d1", ("old_projects", "projects", 0, "now", "aero"), "error: x"),
    ("d1", ("old_projects", "projects"), lambda x: x[:2]), ("d1", ("old_projects", "base_commit"), ""),
    ("m1", ("module", "undo_restores"), False), ("m1", ("module", "addon_mass_counted"), None),
]


@pytest.mark.parametrize("i", range(len(BAD)))
def test_each_fault_is_caught(i):
    name, path, value = BAD[i]
    e = good_eng()
    _set(e, path, value)
    ok, msg = ENG[name](e)
    assert not ok, f"{name} {path}: {msg}"


def test_the_two_error_digests_alike_do_not_pass():
    e = good_eng()
    for k in ("base", "now"):
        e["old_projects"]["projects"][0][k]["flight"] = "error: same"
    assert not V.d1(e)[0]


def test_validation_page_rows_are_needed_and_without_a_verdict():
    assert not V.r1(good_eng(), rows=_page(33))[0]
    assert not V.r1(good_eng(), rows=_page(33) + [{"key": "V-AERO-02|x", "status": "pass"}])[0]


UI_BAD = [
    ("p1", ("ids", "AER-13"), []), ("p1", ("ids", "STR-02", 0, "ok"), False), ("p1", ("features", "flutter_badge"), False),
    ("p1", ("console_errors",), 1), ("p1", ("external_requests",), 1), ("p1", ("error",), "crashed"),
    ("p2", ("page_switch", "aero/High angle", "first_ms"), 150.0), ("p2", ("page_switch", "structures/Loads", "later_ms"), [30.0] * 4),
    ("p2", ("page_switch", "structures/Heating", "later_ms", 2), 151.0),
    ("p3", ("contrast", "light", "worst_text"), 4.4), ("p3", ("contrast", "hc-dark", "worst_line"), 2.9), ("p3", ("contrast", "dark", "samples"), 199),
    ("p3", ("contrast", "dark", "tabs"), ["structures/Loads"]),
    ("p4", ("keyboard", "instant_picker_keyboard"), False), ("p4", ("keyboard", "tabs", "aero/High angle", "reached"), 8),
]


@pytest.mark.parametrize("name", sorted(UI))
def test_good_page_run_passes_only_from_the_installed_app(name):
    ok, msg = UI[name](good_ui())
    assert ok, msg
    for src in ("github-actions", "chromium", "laptop", None):
        assert not UI[name](dict(good_ui(), source=src))[0]
    assert not UI[name](None)[0]


@pytest.mark.parametrize("i", range(len(UI_BAD)))
def test_each_page_fault_is_caught(i):
    name, path, value = UI_BAD[i]
    u = good_ui()
    if path == ("error",):
        u["error"] = value
    else:
        _set(u, path, value)
    assert not UI[name](u)[0]


def test_only_laptop_measurements_count():
    assert V.t1(good_eng(), good_ui())[0]
    assert not V.t1(dict(good_eng(), source="github-actions"), good_ui())[0]
    assert not V.t1(good_eng(), None)[0]


def test_closed_forms_of_the_check_itself():
    assert V.q_ratio(25.0, 13.0) == pytest.approx(0.8844, abs=1e-4)
    assert V.q_ratio(25.0, 78.0) == pytest.approx(0.5620, abs=2e-4)
    assert V.q_ratio(1.0, 1.0 + 1e-12) == pytest.approx(V.q_ratio(1.0, 1.0 - 1e-12), abs=1e-9)      # continuous at h = delta
    assert V.q_ratio(1.0, 0.0) == 1.0
    s = V.sp8007(0.1, 0.001, 7e10, 0.3)
    assert s["gamma_axial"] == pytest.approx(1 - 0.901 * (1 - math.exp(-0.625)), rel=1e-12)
    assert s["sigma_axial"] / s["gamma_axial"] == pytest.approx(0.605 * 7e10 * 0.01, rel=1e-3)
    psi = 6894.757293168
    c = _c("V-STR-01")
    i, p = c["inputs"], c["printed"]
    vf = V.flutter_speed(i["shear_modulus_psi"] * psi, p["speed_of_sound_ft_s"], p["pressure_psi"] * psi, p["aspect_ratio"], p["taper_ratio"],
                         i["thickness_in"] / i["root_chord_in"], p["epsilon"])
    assert vf == pytest.approx(1425.0, rel=0.01)


def test_repository_checks_catch_planted_faults(tmp_path):
    for cid in V.CASES:
        d = tmp_path / "validation" / "cases" / cid
        d.mkdir(parents=True)
        for f in ("case.yaml", "source.md"):
            (d / f).write_text((ROOT / "validation" / "cases" / cid / f).read_text(encoding="utf-8"), encoding="utf-8")
    assert V.x1(tmp_path)[0], V.x1(tmp_path)[1]
    scan = tmp_path / "validation" / "cases" / "V-STR-01" / "page.png"
    scan.write_bytes(b"x")
    assert not V.x1(tmp_path)[0]
    scan.unlink()
    src = tmp_path / "validation" / "cases" / "V-AERO-03" / "source.md"
    src.write_text(src.read_text(encoding="utf-8").replace("Read error:", "Error:"), encoding="utf-8")
    assert not V.x1(tmp_path)[0]
    # material data: a number without a listed source is refused, an empty one is allowed
    assert not V.x2(tmp_path)[0]
    m = tmp_path / "data" / "structures"
    m.mkdir(parents=True)
    doc = {"sources": {"a": {"citation": "book", "where": "table 1"}},
           "materials": [{"name": f"m{i}", "E_Pa": {"value": 7e10, "source": "a"}, "G_Pa": {"value": 2.6e10, "source": "a"}, "shear_Pa": None} for i in range(10)]}
    (m / "materials.json").write_text(json.dumps(doc), encoding="utf-8")
    assert V.x2(tmp_path)[0], V.x2(tmp_path)[1]
    doc["materials"][0]["E_Pa"]["source"] = "memory"
    (m / "materials.json").write_text(json.dumps(doc), encoding="utf-8")
    assert not V.x2(tmp_path)[0]
    assert not V.n1(tmp_path)[0]
