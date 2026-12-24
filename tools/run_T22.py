"""run_T22: the measurements verify_T22 reads (results/T22/), on the laptop (PLAN 11.0 rule 3; T22).

Stages (python tools/run_T22.py <stage>):
  env      versions in the engine venv                                                       -> results/T22/env.json
  engine   every measured engine part of verify_T22 (A13 B13 R1 L1 L2 F1 F2 K1 H1 I1 A9 A10 A11 D1 M1) -> results/T22/engine.json
  e2edata  the tables the page run imports                                                   -> results/T22/logs/e2e_inputs.json
  report   metrics.json with the code hash, summary.md with one row per check
The page run (P1-P4) is tools/t22/e2e_T22.cjs (results/T22/ui.json). The source written is $ROCKET_T22_SOURCE ("laptop" from
run_T22.ps1); anything else never counts (verify_T22 T1). Each part runs on its own: a failing part is recorded with its error and the
others still run. D1 compares with the code before T22 (the parent of the commit "T22: checks") checked out as a git worktree.
results/T22/engine.json also feeds the validation page (V-AERO-02 to V-AERO-04, V-STR-01), so it ships with the sidecar: run the engine
stage before an installer build.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T22"
LOGS = OUT / "logs"
CASES = ROOT / "validation" / "cases"
sys.path.insert(0, str(ROOT / "engine"))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine" / "tests" / "unit"))
SOURCE = os.environ.get("ROCKET_T22_SOURCE", "dev")
IN, FT, PSI = 0.0254, 0.3048, 6894.757293168
ENGINES = ("3dof", "6dof")
EXAMPLES = ("l1-generic-h", "l2-generic-j", "l3-generic-m")
ADDON_KINDS = ("camera_shroud", "rail_guide", "raceway", "bracket", "fairing")
G10 = {"name": "Fiberglass, G10, bulk", "type": "bulk", "density": 1820.0, "source": "run_T22"}
G12 = {"name": "Fiberglass, G12, filament wound generic, bulk", "type": "bulk", "density": 1850.0, "source": "run_T22"}


def code_hash() -> str:
    """Hash of everything T22's measured numbers depend on (verify_T22 H2). POSIX path order, LF."""
    pats = ["engine/rocketstudio/structures/*.py", "engine/rocketstudio/aero/*.py", "engine/rocketstudio/design/*.py", "engine/rocketstudio/flight/*.py",
            "engine/rocketstudio/core/*.py", "engine/rocketstudio/api/t12.py", "engine/rocketstudio/api/t22.py", "engine/requirements.txt",
            "data/structures/*.json", "validation/cases/V-AERO-02/case.yaml", "validation/cases/V-AERO-03/case.yaml", "validation/cases/V-AERO-04/case.yaml",
            "validation/cases/V-STR-01/case.yaml", "examples/l*.rocketstudio", "engine/tests/unit/test_t22_*.py", "tools/run_T22.py", "tools/t22/*.py",
            "tools/t22/e2e_T22.cjs", "app/ui/shell/js/pages/structures*.js", "app/ui/shell/js/pages/aero*.js", "app/ui/shell/js/components/plot.js",
            "app/ui/shell/js/nav.js"]
    files = sorted({f for p in pats for f in ROOT.glob(p) if f.is_file() and "__pycache__" not in f.parts},
                   key=lambda f: f.relative_to(ROOT).as_posix())
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def _err(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {getattr(exc, 'message', None) or exc}"[:400]


def _part(name: str, fn, out: dict) -> None:
    t = time.perf_counter()
    print(f"-- {name}", flush=True)
    try:
        out[name] = fn()
    except Exception as exc:  # noqa: BLE001
        out[name] = {"error": _err(exc)}
        LOGS.mkdir(parents=True, exist_ok=True)
        (LOGS / f"error_{name}.txt").write_text(traceback.format_exc(), encoding="utf-8")
    print(f"   {time.perf_counter() - t:.1f} s{' ERROR ' + out[name]['error'] if isinstance(out[name], dict) and out[name].get('error') else ''}",
          flush=True)


def _case(cid: str) -> dict:
    return json.loads((CASES / cid / "case.yaml").read_text(encoding="utf-8"))


def _loads(f: Path):
    from rocketstudio.io import project_file
    return project_file.loads(f.read_text(encoding="utf-8"))


_SOLVED: dict = {}


def _solve(p, module: str) -> dict:
    from rocketstudio.core import pipeline
    from rocketstudio.core.modules import Registry
    out = pipeline.solve(p, module, registry=Registry.default())
    bad = [f"{o.module}: {o.error}" for o in out if o.status == "failed"]
    if bad:
        raise RuntimeError(bad[0][:300])
    return p.results[module].values


def _walk(design: dict):
    from rocketstudio.design.model import walk
    return [c for c, _ in walk(design["rocket"])]


def _with_strength(design: dict, tube=G12, fin=G10, fin_thickness_m: float | None = None) -> dict:
    """The same rocket with materials whose strengths are on file, so that margins exist."""
    d = copy.deepcopy(design)
    for c in _walk(d):
        if c["type"] in ("nose_cone", "body_tube", "transition", "tube_coupler"):
            c["material"] = dict(tube)
        elif c["type"].endswith("_fins") and c["type"] != "tube_fins":
            c["material"] = dict(fin)
            if fin_thickness_m:
                c["thickness_m"] = fin_thickness_m
    return d


def rockets() -> dict:
    """The rockets of L1, L2, F2 and K1, solved once: the unit tests' dual-deployment rocket as built (cardboard and 3 mm birch, 6-DOF),
    the same in fibreglass with 5 mm G10 fins (3-DOF), and the bundled level 1 to 3 examples."""
    if _SOLVED:
        return _SOLVED
    from rocketstudio.core.schema import ModuleData
    from t15_helpers import flight_project
    a = flight_project()
    a.modules["flight"].inputs = {"engine": "6dof"}
    b = flight_project(design=_with_strength(a.modules["design"].inputs, fin_thickness_m=0.005))
    b.modules["flight"].inputs = {"engine": "3dof"}
    ps = {"dual deployment, cardboard and birch, 6-DOF": a, "dual deployment, G12 and G10, 3-DOF": b}
    for n in EXAMPLES:
        ps[n] = _loads(ROOT / "examples" / f"{n}.rocketstudio")
    for n, p in ps.items():
        p.modules["structures"] = ModuleData(inputs={})
        v = _solve(p, "structures")
        _SOLVED[n] = (p, v)
        print(f"   {n}: {len(v['instants'])} instants, worst moment {v['worst']['max_moment_N_m']:.3g} N m at {v['worst']['t_s']:.2f} s", flush=True)
    return _SOLVED


# ----------------------------------------------------------------------------- A13, B13: add-on drag

def item(i: dict) -> dict:
    from rocketstudio.aero import addons
    mm = 1e-3
    return addons.item_cw(i["kind"], i["h_mm"] * mm, i["delta_mm"] * mm, i["length_mm"] * mm,
                          i["length_mm"] * mm if i["kind"] == "camera_shroud" else 0.0,             # a wedge is all ramp
                          i.get("base_fraction", 1.0), i.get("angle_deg", 90.0))


def p_addons() -> dict:
    from rocketstudio.aero import addons
    c = _case("V-AERO-03")
    rep = c["reported_only"]
    hb, ws = rep["half_bodies"], rep["windshield"]
    halves = [{**r, "ours": addons.hood_cw(r["t_over_h"], r["h_over_delta"])} for r in hb["rows"]]
    h, delta = ws["height_in"] * IN, sum(ws["delta_in"]) / 2 * IN
    w = addons.item_cw("fairing", h, delta, (ws["nose_in"] + ws["tail_in"]) * IN, ws["nose_in"] * IN)
    return {"rows": [{"kind": i["kind"], "item": i["item"], "delta_mm": i["delta_mm"], "c_w": item(i)["c_w"], "C_w": item(i)["C_w"],
                      "reference": i["c_w"] if "c_w" in i else i["C_w"] * item(i)["q_ratio"]} for i in c["items"]],
            "q_rows": [{"item": i["item"], "delta_mm": i["delta_mm"], "q_ratio": addons.qbar_ratio(i["h_mm"], i["delta_mm"]),
                        "reference": i["c_w"] / i["C_w"]} for i in c["q_ratios"]],
            "reported": {"half_bodies": halves, "windshield": {"cd_ours": w["c_w"], "cd_measured": list(ws["cd_own_area"].values()), "mach": ws["mach"]}}}


def with_addon(kind: str, **kw) -> dict:
    from rocketstudio.design.model import component
    from t14_helpers import rocket
    d = rocket()
    tube = [c for c in d["rocket"]["children"][0]["children"] if c["type"] == "body_tube"][-1]
    part = component("add_on", f"add-on {kind}", addon_kind=kind, length_m=0.1, width_m=0.03, height_m=0.02, mass_kg=0.05, **kw)
    part["position"] = {"method": "top", "offset": 0.1}
    tube["children"].append(part)
    return d


def p_buildup() -> dict:
    from rocketstudio.aero import drag as dg, geometry as geo
    from t14_helpers import rocket
    base, rows = geo.build(rocket()), []
    area = {c["id"]: 1e-3 for c in _walk(rocket()) if c.get("motor_mount")}
    for kind in ADDON_KINDS:
        m = geo.build(with_addon(kind))
        for mach in (0.1, 0.3, 0.9, 1.5):
            for on in (False, True):
                a, b = dg.build_up(base, mach, None, on, area), dg.build_up(m, mach, None, on, area)
                r = next(x for x in b["rows"] if x["type"] == "add_on")
                rows.append({"kind": kind, "power_on": on, "mach": mach, "cd_with": b["cd"], "cd_without": a["cd"], "cd_row": r["total"],
                             "badge": r.get("badge"), "notes": r.get("notes")})
    given = 0.123
    d = with_addon("camera_shroud")
    part = next(c for c in _walk(d) if c["type"] == "add_on")
    part["overrides"] = {**part["overrides"], "cd": given}
    row = next(r for r in dg.build_up(geo.build(d), 0.3, None, False, None)["rows"] if r["type"] == "add_on")
    return {"rows": rows, "override_row": row["total"], "override_given": given}


# ----------------------------------------------------------------------------- R1: RASAero II's published case

def arcas(case: dict) -> dict:
    """V-AERO-02's rocket as a design (inches to metres)."""
    from rocketstudio.design.model import component
    g = case["geometry"]
    r, f, x_tube = g["body_diameter_in"] * IN / 2, g["fins"], g["nose"]["length_in"]
    nose = component("nose_cone", "nose", length_m=x_tube * IN, shape=g["nose"]["shape"], shape_param=g["nose"]["shape_param"], aft_radius_m=r,
                     finish=g["finish"])
    fins = component("trapezoid_fins", "fins", fin_count=f["n"], root_chord_m=f["root_chord_in"] * IN, tip_chord_m=f["tip_chord_in"] * IN,
                     sweep_m=f["sweep_in"] * IN, span_m=f["span_in"] * IN, thickness_m=f["thickness_in"] * IN, cross_section=f["cross_section"],
                     finish=g["finish"], position={"method": "top", "offset": (f["root_le_in"] - x_tube) * IN})
    tube = component("body_tube", "body", length_m=g["tube_length_in"] * IN, outer_radius_m=r, finish=g["finish"], children=[fins])
    tail = component("transition", "boattail", length_m=g["boattail"]["length_in"] * IN, shape="conical", fore_radius_m=r,
                     aft_radius_m=g["boattail"]["aft_diameter_in"] * IN / 2, finish=g["finish"])
    return {"schema": 1, "rocket": component("rocket", "ARCAS Short", children=[component("stage", "stage", children=[nose, tube, tail])]),
            "configurations": []}


def p_rasaero() -> dict:
    import numpy as np
    from rocketstudio.aero import barrowman as bm, drag as dg, geometry as geo
    c = _case("V-AERO-02")
    m = geo.build(arcas(c))
    ma = np.array(c["mach_altitude_ft"], float).T
    cd = lambda x: dg.build_up(m, x, dg.isa(float(np.interp(x, ma[0], ma[1])) * FT), False, None)["cd"]
    L = c["geometry"]["length_in"] * IN
    return {"length_m": m.length,
            "cd": [{"mach": x, "rasaero": v, "ours": cd(x)} for x, v in c["rasaero"]["cd_power_off"]],
            "cp": [{"mach": x, "rasaero": v, "ours": 100.0 * bm.analyze(m, x, 0.0)["cp_x_m"] / L} for x, v in c["rasaero"]["cp_percent_length"]],
            "tunnel": [{"mach": x, "tunnel": v, "ours": cd(x)} for x, v in c["wind_tunnel"]["cd"]]}


# ----------------------------------------------------------------------------- L1, L2, F2, K1, H1: the structures module

def p_loads() -> dict:
    import numpy as np
    from rocketstudio.structures import loads
    keep = ("t_s", "label", "shear_residual_rel", "moment_residual_rel", "axial_residual_rel", "max_moment_N_m")
    rk = [{"name": n, "engine": v["engine"], "worst_moment_N_m": v["worst"]["max_moment_N_m"], "worst_t_s": v["worst"]["t_s"],
           "instants": [{k: i[k] for k in keep} for i in v["instants"]]} for n, (_, v) in rockets().items()]
    # a uniform free body, side force F at its nose, thrust T at its tail: V = F (1 - 4 x + 3 x^2), M = F x (1 - x)^2, N = T x (unit length)
    F, T = 10.0, 100.0
    g = loads.Grid([], 1.0)
    mass, side = loads.Distribution(g).add(2.0, (0, 1, 1, 1)), loads.Distribution(g).add(F, (0, 0, 0, 0))
    r = loads.balance(g, mass, side, loads.Distribution(g), T, 1.0)
    x = np.asarray(r["x_m"])
    V, M, N = F * (1 - 4 * x + 3 * x * x), F * x * (1 - x) ** 2, T * x
    top = 4 * F / 27
    return {"rockets": rk, "closed_form": {
        "shear_rel": float(np.abs(r["shear_N"] - V)[1:-1].max() / F), "moment_rel": float(np.abs(r["moment_N_m"] - M).max() / top),
        "max_moment_rel": abs(r["max_moment_N_m"] - top) / top, "max_moment_x_rel": abs(r["max_moment_x_m"] - 1 / 3) * 3,
        "axial_rel": float(np.abs(r["axial_N"] - N)[:-1].max() / T)}}


def p_stresses() -> dict:
    keep = ("name", "material", "outer_radius_m", "inner_radius_m", "axial_N", "moment_N_m", "compression_Pa", "tension_Pa", "shear_Pa", "margin", "verdict")
    fk = ("name", "material", "force_N", "arm_m", "root_moment_N_m", "root_chord_m", "thickness_m", "root_stress_Pa", "margin", "verdict")
    rows, fins, unknown = [], [], None
    for n, (_, v) in rockets().items():
        rows += [{**{k: r.get(k) for k in keep}, "rocket": n} for r in v["parts"]]
        fins += [{**{k: r.get(k) for k in fk}, "rocket": n} for r in v["fins"]]
        unknown = unknown or next(({"name": r["name"], "material": r["material"], "margin": r["margin"], "message": r["message"]}
                                   for r in v["parts"] if r["margin"] is None and r["message"]), None)
    return {"rows": rows, "fins": fins, "unknown_material": unknown}


def p_flutter_example() -> dict:
    from rocketstudio.aero import drag as dg
    from rocketstudio.structures import flutter
    c = _case("V-STR-01")
    i = c["inputs"]
    cr, ct, span = i["root_chord_in"], i["tip_chord_in"], i["span_in"]
    cx = flutter.centroid_x(cr, ct, i["sweep_length_in"])
    eps = flutter.epsilon(cx, cr)
    area = 0.5 * (cr + ct) * span
    p = c["printed"]
    # NASA Glenn's troposphere in English units (T = 59 - 0.00356 h, p = 2116 ((T + 459.7) / 518.6)^5.256 psf), which gives the example's printed air
    z = i["altitude_ft"]
    tf = 59.0 - 0.00356 * z
    psi = 2116.0 / 144.0 * ((tf + 459.7) / 518.6) ** 5.256
    a = math.sqrt(1.4 * 1716.59 * (tf + 460.0))
    rows = [{"thickness_in": e["thickness_in"], "reference": e["flutter_ft_s"], "flutter_ft_s": flutter.speed(i["shear_modulus_psi"] * PSI, a * FT, psi * PSI, span ** 2 / area, ct / cr,
                                                                              e["thickness_in"] / cr, eps) / FT} for e in c["examples"]]
    air = dg.isa(z * FT)
    return {"rows": rows, "intermediate": {"cx_in": cx, "epsilon": eps, "temperature_F": tf, "speed_of_sound_ft_s": a, "pressure_psi": psi, "area_in2": area,
                                           "aspect_ratio": span ** 2 / area, "taper_ratio": ct / cr},
            "eq18_constant_psi": flutter.denominator_constant(0.25, 14.7), "printed": p, "our_isa": {k: air[k] for k in air if isinstance(air[k], (int, float))} if isinstance(air, dict) else None}


def p_flutter_trajectory() -> dict:
    keep = ("name", "material", "shear_modulus_Pa", "aspect_ratio", "taper_ratio", "thickness_ratio", "epsilon", "min_margin", "verdict", "points")
    fins = [{**{k: f.get(k) for k in keep}, "rocket": n} for n, (_, v) in rockets().items() for f in v["flutter"]["fins"] if f.get("min_margin") is not None]
    return {"fins": [dict(f, name=f"{f['name']} ({f['rocket']})") for f in fins]}


def p_buckling() -> dict:
    import numpy as np
    from rocketstudio.structures import buckling, module as sm
    keep = ("radius_m", "thickness_m", "E_Pa", "poisson", "gamma_axial", "gamma_bending", "sigma_axial", "sigma_bending")
    shell = [{k: s[k] for k in keep} for s in (buckling.shell(r, t, E, nu) for r, t, E, nu in
             ((0.0275, 0.001, 8.27e9, 0.08), (0.05, 0.0005, 68.9e9, 0.35), (0.1, 0.0005, 70e9, 0.3), (0.5, 0.0005, 200e9, 0.32)))]
    euler, inter, joints = [], [], []
    for n, (p, v) in rockets().items():
        for t in v["buckling"]["tubes"]:
            if t.get("euler_N") is not None:
                euler.append({"E_Pa": t["E_Pa"], "I_m4": t["I_m4"], "k": t["k"], "length_m": t["length_m"], "load_N": t["euler_N"], "name": f"{t['name']} ({n})"})
            if t.get("ratio") is not None:
                shell.append({k: t[k] for k in keep})
                inter.append({**{k: t[k] for k in ("axial_critical_N", "moment_critical_N_m", "ratio")}, "axial_N": max(t["axial_N"], 0.0),
                              "moment_N_m": abs(t["moment_N_m"]), "name": f"{t['name']} ({n})"})
        up = {m: p.results[m].values for m in ("design", "motor_library", "aero", "environment", "flight")}
        for j in v["joints"]:
            i = sm.instant(up, sm.StructuresInputs(), j["t_s"])["instant"]                         # the diagrams at the joint's own worst instant
            k = int(np.abs(np.asarray(i["x_m"]) - (j["x_m"] - (v["x_front_m"] if i["x_m"][0] == 0.0 else 0.0))).argmin())
            row = {"name": f"{j['name']} ({n})", "x_m": j["x_m"], "t_s": j["t_s"], "coupler": (j.get("coupler") or {}).get("kind")}
            for q, d in (("shear_N", "shear_N"), ("moment_N_m", "bending_moment_N_m"), ("axial_N", "axial_N")):
                row.update({q: j[q], f"{q}_diagram": i[d][k], f"{q}_max": max(abs(x) for x in i[d])})
            joints.append(row)
    return {"shell": shell, "euler": euler, "interaction": inter, "joints": joints}


def p_heating() -> dict:
    from rocketstudio.structures import heating
    c = _case("V-AERO-04")
    v = rockets()["l3-generic-m"][1]["heating"]
    return {"table": [{"prandtl": r["prandtl"], "N": r["N"], "mach": m, "reference": v_, "r": heating.recovery_factor_turbulent(m, r["prandtl"], r["N"])}
                      for r in c["table"] for m, v_ in zip(c["mach"], r["r"])],
            "identities": {"total_over_static_mach2": heating.total_temperature(1.0, 2.0), "laminar_pr072": heating.recovery_factor_laminar(0.72),
                           "turbulent_low_pr072": heating.recovery_factor_turbulent(0.0, 0.72, 1e16)},    # eq. 19's limit for large N is Pr^(1/3)
            "trajectory": {"rocket": "l3-generic-m", "points": [{k: q[k] for k in ("t_s", "T_K", "mach", "recovery_factor")} for q in v["points"]],
                           "max_total_K": v["max_total_K"], "max_recovery_K": v["max_recovery_K"]}, "label": v["label"], "parts": v["parts"]}


# ----------------------------------------------------------------------------- I1: imported tables

RAS = ("Mach,Alpha,CD Power-Off,CD Power-On,CNalpha (0 to 4 deg) (per rad),CP (0 to 4 deg)\n"
       "0.1,0,0.50,0.40,10,40\n0.1,2,0.51,0.41,10,40\n0.5,0,0.45,0.36,10.5,40.5\n0.5,2,0.46,0.37,10.5,40.5\n")
BAD = {"AERO_TABLE_EMPTY": "", "AERO_TABLE_NO_MACH": "speed,Cd\n1,2\n2,3\n", "AERO_TABLE_NO_CURVE": "Mach,foo\n0.1,2\n0.2,3\n",
       "AERO_TABLE_NOT_A_NUMBER": "Mach,Cd\n0.1,x\n0.2,3\n", "AERO_TABLE_RANGE": "Mach,Cd\n0.1,0.4\n0.2,-3\n",
       "AERO_TABLE_DUPLICATE_MACH": "Mach,Cd\n0.1,0.4\n0.1,0.5\n", "AERO_TABLE_TOO_FEW_ROWS": "Mach,Cd\n0.1,0.4\n"}


def own_table(p) -> dict:
    """AER-04's round trip: the page's own Mach sweep, exported as CSV and read back by the importer."""
    from rocketstudio.aero import imported as im, module as am
    _solve(p, "aero")
    dv = p.results["design"].values
    return im.parse(am.sweep(dv["design"], "mach", am.MACH_GRID, motors=((dv.get("motors") or {}).get("by_mount")) or None)["csv"], "own.csv")


def fly(p, engine: str, table: dict | None = None, source: dict | None = None):
    q = copy.deepcopy(p)
    q.results.clear()
    q.modules["flight"].inputs = {"engine": engine}
    q.modules["aero"].inputs = {**({"imported": table} if table else {}), **({"flight_source": source} if source else {})}
    return _solve(q, "flight"), q.results["aero"].values


def p_imports() -> dict:
    from rocketstudio.aero import imported as im
    from rocketstudio.aero.module import AeroInputs
    from t15_helpers import flight_project
    p = flight_project()
    t = own_table(p)
    both = {"cd": "imported", "cna": "imported"}
    out = {"round_trip": {}, "cd_up_20": {}}
    name = {}
    for e in ENGINES:
        b, ab = fly(p, e)
        i, _ = fly(p, e, t, both)
        up, aup = fly(p, e, dict(t, cd_off=[1.2 * x for x in t["cd_off"]], cd_on=[1.2 * x for x in t["cd_on"] or t["cd_off"]]), {"cd": "imported", "cna": "builtin"})
        s, si = b["summary"], i["summary"]
        out["round_trip"][e] = {"apogee_m_builtin": s["apogee_agl_m"], "apogee_m_imported": si["apogee_agl_m"], "max_speed_m_s_builtin": s["max_speed_m_s"],
                                "max_speed_m_s_imported": si["max_speed_m_s"]}
        out["cd_up_20"][e] = {"apogee_m": up["summary"]["apogee_agl_m"], "apogee_builtin_m": s["apogee_agl_m"]}
        name[e] = str((i.get("adapter") or {}).get("drag_source") or "")
        if e == "6dof":
            low, alow = fly(p, e, dict(t, cna_per_rad=[0.8 * x for x in t["cna_per_rad"]]), {"cd": "builtin", "cna": "imported"})
            out["cna_down_20"] = {"min_margin_cal": low["summary"]["min_stability_margin_cal"], "min_margin_builtin_cal": s["min_stability_margin_cal"]}
            out["per_curve_choice"] = set(aup["flight_curves"]) == {"cd"} and set(alow["flight_curves"]) == {"cna"} and "flight_curves" not in ab
    stored, aero = fly(p, "3dof", t)                                    # a table that is stored and not chosen changes nothing
    d = AeroInputs().flight_source
    out["default_builtin"] = (d.cd, d.cna) == ("builtin", "builtin") and "flight_curves" not in aero and \
        stored["summary"]["apogee_agl_m"] == out["round_trip"]["3dof"]["apogee_m_builtin"]
    out["source_named_in_flight"] = all("own.csv" in name[e] for e in ENGINES)
    out["drag_source_text"] = name
    r = im.parse(RAS, "ras.csv")
    out["rasaero_headers_read"] = r["mach"] == [0.1, 0.5] and r["cd_off"] == [0.50, 0.45] and r["cd_on"] == [0.40, 0.36] and r["cna_per_rad"] == [10, 10.5]
    q = im.parse("Mach;Cd\n0,1;0,5\n0,5;0,45\n", "plain.csv")
    out["plain_headers_read"] = q["mach"] == [0.1, 0.5] and q["cd_off"] == [0.5, 0.45] and im.parse("mach,cd\n0.1,0.5\n0.5,0.45\n", "p.csv")["cd_off"] == [0.5, 0.45]
    out["percent_or_cp_read"] = bool(r.get("cp_m") or r.get("cp_percent"))
    out["errors"] = {}
    for code, text in BAD.items():
        try:
            im.parse(text, "bad.csv")
            out["errors"][code] = None
        except im.AeroTableError as exc:
            out["errors"][code] = exc.code
    return out


# ----------------------------------------------------------------------------- A9, A10, A11

def p_high_alpha() -> dict:
    from rocketstudio.aero import extensions as ex, geometry as geo
    from t14_helpers import rocket
    m = geo.build(rocket())
    h, s = ex.high_alpha(m, 0.3, 30.0, 1.0), ex.high_alpha(m, 0.3, 0.1, 0.1)
    fast = ex.high_alpha(m, 0.9, 30.0, 5.0)
    return {"mach": 0.3, "body": h["body"] + fast["body"], "small": {"alpha_deg": 0.1, "cp_x_m": s["cp_x_m"][-1], "cp_linear_m": s["cp_linear_m"], "length_m": s["length_m"]},
            "alpha_deg": h["alpha_deg"], "cp_x_m": h["cp_x_m"], "cn": h["cn"]}


def p_misalignment(angle_deg: float = 0.5) -> dict:
    from rocketstudio.aero import dynamics as dy, extensions as ex, geometry as geo
    from t14_helpers import rocket
    d = rocket()
    m = geo.build(d)
    r = ex.misalignment(d, None, None, angle_deg)
    rows = []
    for q in r["rows"]:
        v, mach = q["speed_m_s"], q["mach"]
        rows.append({"speed_m_s": v, "mach": mach, "roll_rate_rad_s": q["roll_rate_rad_s"],
                     "roll_model_rad_s": dy.solve_equilibrium_roll(m.fins[0], mach, m.ref_area, m.ref_length, v, math.radians(angle_deg)),
                     "half_angle_rad_s": ex.roll_rate_for(m, mach, v, math.radians(angle_deg / 2))})
    return {"angle_deg": r["angle_deg"], "rows": rows, "zero_angle_rad_s": ex.roll_rate_for(m, 0.3, 100.0, 0.0),
            "resonance_judged": bool((r.get("resonance") or {}).get("judged")), "resonance": r.get("resonance")}


def p_weathercock() -> dict:
    from rocketstudio.aero import extensions as ex
    return {"rows": ex.weathercock([10, 15, 20, 25, 30, 40], [0, 2, 4, 6, 8, 10])["rows"]}


# ----------------------------------------------------------------------------- D1: old projects, before and after

def base_commit() -> str:
    r = subprocess.run(["git", "-C", str(ROOT), "log", "--format=%H", "--grep=^T22: checks$", "-1"], capture_output=True, text=True)
    first = r.stdout.strip()
    if not first:
        raise RuntimeError("the commit 'T22: checks' was not found")
    r = subprocess.run(["git", "-C", str(ROOT), "rev-parse", f"{first}^"], capture_output=True, text=True)
    return r.stdout.strip()


def base_tree() -> tuple[str, Path]:
    c = base_commit()
    d = Path(tempfile.gettempdir()) / f"rs_T22_base_{c[:12]}"
    if not (d / "engine" / "rocketstudio").is_dir():
        subprocess.run(["git", "-C", str(ROOT), "worktree", "prune"], capture_output=True)
        r = subprocess.run(["git", "-C", str(ROOT), "worktree", "add", "--detach", "-f", str(d), c], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"git worktree add failed: {r.stderr[-300:]}")
    return c, d


def _dump(tree: Path, f: Path) -> dict:
    env = dict(os.environ, PYTHONPATH=str(tree / "engine"), MPLBACKEND="Agg", PYTHONIOENCODING="utf-8")
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "t22" / "dump.py"), str(f)], capture_output=True, text=True, env=env, cwd=str(tree),
                       encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"dump in {tree.name}: {r.stderr[-400:]}")
    return json.loads(r.stdout.strip().splitlines()[-1])


def p_old_projects() -> dict:
    c, tree = base_tree()
    tmp, projects = Path(tempfile.mkdtemp()), []
    for n, e in (("l1-generic-h", "3dof"), ("l1-generic-h", "6dof"), ("l3-generic-m", "3dof"), ("knsb-dual-deploy", "6dof")):
        doc = json.loads((ROOT / "examples" / f"{n}.rocketstudio").read_text(encoding="utf-8"))
        doc["modules"]["flight"]["inputs"]["engine"] = e
        f = tmp / f"{n}_{e}.rocketstudio"
        f.write_text(json.dumps(doc), encoding="utf-8")
        b, now = _dump(tree, f), _dump(ROOT, f)
        projects.append({"name": n, "engine": e, "base": b, "now": now})
    return {"base_commit": c, "projects": projects}


# ----------------------------------------------------------------------------- M1: module and API

def p_module() -> dict:
    from rocketstudio.core import state
    from rocketstudio.core.modules import Registry
    p, v = next(iter(rockets().values()))
    reg, res = Registry.default(), {}
    res["structures_solves"] = p.results["structures"].status == "solved" and bool(v["instants"])
    res["structures_after_flight"] = "flight" in {getattr(d, "id", d) for d in reg.get("structures").depends_on} if hasattr(reg.get("structures"), "depends_on") else None
    old = p.modules["design"].inputs
    new = copy.deepcopy(old)
    next(c for c in _walk(new) if c["type"] == "nose_cone")["length_m"] *= 1.1
    p.modules["design"].inputs = new
    res["stale_on_design_change"] = state.status(p, "structures", reg) == "stale"
    p.modules["design"].inputs = old
    res["worst_instant_in_result"] = len(v["worst"]["x_m"]) == len(v["worst"]["bending_moment_N_m"]) > 100 and v["worst"]["t_s"] > 0
    res["flutter_in_result"] = bool(v["flutter"]["fins"]) and v["flutter"]["fins"][0]["verdict"] in ("pass", "warn", "fail")
    res["buckling_in_result"] = bool(v["buckling"]["tubes"])
    res["heating_in_result"] = bool(v["heating"]["points"]) and v["heating"]["max_total_K"] >= v["heating"]["max_recovery_K"]
    res.update(_api_checks())
    return res


def _api_checks() -> dict:
    """AER-04, AER-13 through the sidecar: one undo step per edit, undo restores, an add-on's mass counts and it survives save and open."""
    from t14_helpers import env_inputs, ml_inputs, rocket
    from t6_helpers import req, start, stop
    out = {}
    with tempfile.TemporaryDirectory() as tdir:
        os.environ["ROCKETSTUDIO_USER_DATA"] = str(Path(tdir) / "user")
        httpd, sc, _ = start(Path(tdir))
        try:
            port, d = httpd.server_port, rocket()
            rev = lambda: req(port, "GET", "/v1/project/status")[1]["revision"]
            req(port, "POST", "/v1/project/new", {"name": "t22"})
            sc.session.set_many({"motor_library": ml_inputs(d), "design": d, "aero": {}, "environment": env_inputs(levels=[(0.0, 5.0, 270.0)]), "recovery": {},
                                 "flight": {"engine": "3dof"}})
            a0, r0 = sc.session.inputs_of("aero"), rev()
            st, _ = req(port, "POST", "/v1/aero/import", {"name": "ras.csv", "text": RAS})
            out["import_one_undo"] = st == 200 and rev() == r0 + 1 and bool(sc.session.inputs_of("aero").get("imported"))
            st, _ = req(port, "POST", "/v1/aero/source", {"cd": "imported", "cna": "builtin"})
            out["source_one_undo"] = st == 200 and rev() == r0 + 2 and sc.session.inputs_of("aero")["flight_source"]["cd"] == "imported"
            req(port, "POST", "/v1/project/undo", {})
            one = "flight_source" not in sc.session.inputs_of("aero") or sc.session.inputs_of("aero")["flight_source"].get("cd", "builtin") == "builtin"
            req(port, "POST", "/v1/project/undo", {})
            back = one and sc.session.inputs_of("aero") == a0
            d0, r1 = sc.session.inputs_of("design"), rev()
            tube = next(c for c in _walk(d0) if c["type"] == "body_tube")
            m0 = req(port, "POST", "/v1/design/live", {})[1]
            st, body = req(port, "POST", "/v1/design/edit", {"command": {"op": "add", "type": "add_on", "parent": tube["id"],
                                                                          "fields": {"addon_kind": "camera_shroud", "mass_kg": 0.05}}, "live": True})
            out["addon_status"], out["addon_body"] = st, {k: (body or {}).get(k) for k in ("code", "message")} if isinstance(body, dict) else None
            d1 = sc.session.inputs_of("design")
            part = next((c for c in _walk(d1) if c["type"] == "add_on"), None)
            out["addon_one_undo"] = st == 200 and part is not None and rev() == r1 + 1
            m1 = req(port, "POST", "/v1/design/live", {})[1]
            mass = lambda m: ((m.get("live") or m).get("mass") or {}).get("structure_kg")
            out["addon_mass_kg"] = [mass(m0), mass(m1)]
            out["addon_mass_counted"] = None not in out["addon_mass_kg"] and abs(mass(m1) - mass(m0) - 0.05) < 1e-9
            f = Path(tdir) / "saved.rocketstudio"
            from rocketstudio.io import project_file
            f.write_text(sc.session.document(), encoding="utf-8")
            q = next((c for c in _walk(project_file.loads(f.read_text(encoding="utf-8")).modules["design"].inputs) if c["type"] == "add_on"), None)
            out["addon_survives_save_and_open"] = q is not None and q == part
            req(port, "POST", "/v1/project/undo", {})
            out["undo_restores"] = back and sc.session.inputs_of("design") == d0
        finally:
            stop(httpd)
    return out


# ----------------------------------------------------------------------------- stages

def load(rel: str):
    p = OUT / rel
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return None


PARTS = (("addons", p_addons), ("buildup", p_buildup), ("rasaero", p_rasaero), ("loads", p_loads), ("stresses", p_stresses),
         ("flutter_example", p_flutter_example), ("flutter_trajectory", p_flutter_trajectory), ("buckling", p_buckling), ("heating", p_heating),
         ("imports", p_imports), ("high_alpha", p_high_alpha), ("misalignment", p_misalignment), ("weathercock", p_weathercock),
         ("old_projects", p_old_projects), ("module", p_module))


def stage_engine(only: list[str] | None = None) -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    eng: dict = load("engine.json") if only else None
    if not eng or eng.get("source") != SOURCE:
        eng = {}
    eng.update({"source": SOURCE, "code_hash": code_hash(), "date": time.strftime("%Y-%m-%dT%H:%M:%S")})
    for name, fn in PARTS:
        if only and name not in only:
            continue
        _part(name, fn, eng)
        (OUT / "engine.json").write_text(json.dumps(eng, indent=1, default=str, allow_nan=True) + "\n", encoding="utf-8")
    return 0


def stage_env() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    from importlib.metadata import version
    env = {"source": SOURCE, "python": sys.version.split()[0]}
    for d in ("rocketpy", "cea", "numpy", "scipy", "pydantic", "scikit-fmm", "CoolProp"):
        try:
            env[d] = version(d)
        except Exception:  # noqa: BLE001
            env[d] = None
    (OUT / "env.json").write_text(json.dumps(env, indent=1) + "\n", encoding="utf-8")
    return 0


def stage_e2edata() -> int:
    """The tables the page run imports (tools/t22/e2e_T22.cjs): our own Mach sweep of the level 1 example with CD raised by 20 % under
    RASAero II's column names, one bad file, and the example with fibreglass parts, so that margins exist. Our numbers, nothing measured."""
    LOGS.mkdir(parents=True, exist_ok=True)
    p = _loads(ROOT / "examples" / "l1-generic-h.rocketstudio")
    t = own_table(p)
    keep = [i for i, m in enumerate(t["mach"]) if m <= 2.0]
    head = "Mach,CD Power-Off,CD Power-On,CNalpha (0 to 4 deg) (per rad)\n"
    on = t["cd_on"] or t["cd_off"]
    text = head + "".join(f"{t['mach'][i]:.6g},{1.2 * t['cd_off'][i]:.8g},{1.2 * on[i]:.8g},{t['cna_per_rad'][i]:.8g}\n" for i in keep)
    out = {"example": "l1-generic-h", "design": _with_strength(p.modules["design"].inputs), "table": {"name": "cd_up_20.csv", "text": text, "rows": len(keep)},
           "bad": {"name": "bad.csv", "text": BAD["AERO_TABLE_NOT_A_NUMBER"], "code": "AERO_TABLE_NOT_A_NUMBER"}, "code_hash": code_hash()}
    (LOGS / "e2e_inputs.json").write_text(json.dumps(out) + "\n", encoding="utf-8")
    print(f"e2e inputs: a table of {len(keep)} Mach numbers -> {LOGS / 'e2e_inputs.json'}")
    return 0


def _slim(v):
    if isinstance(v, dict):
        return {k: _slim(x) for k, x in v.items() if k not in ("points", "rows", "instants", "body", "table", "shell", "joints", "notes")}
    if isinstance(v, list):
        return [_slim(x) for x in v] if len(v) <= 40 else f"[{len(v)} items]"
    return v


def stage_report() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    m = {"source": SOURCE, "code_hash": code_hash(), "date": time.strftime("%Y-%m-%dT%H:%M:%S"), "engine": _slim(load("engine.json") or {})}
    ui = load("ui.json") or {}
    m["ui"] = {k: ui.get(k) for k in ("source", "console_errors", "external_requests", "page_switch", "contrast")}
    (OUT / "metrics.json").write_text(json.dumps(m, indent=1, default=str) + "\n", encoding="utf-8")
    try:
        import verify_T22 as V
        lines = ["# T22 results", "", f"Source: {SOURCE} · code {m['code_hash'][:12]} · {m['date']}", "", "| Check | Result |", "|---|---|"]
        for label, fn in V.checks(load("engine.json"), ui or None, load("metrics.json")):
            if label.startswith("U1"):
                continue
            try:
                ok, msg = fn()
            except Exception as exc:  # noqa: BLE001
                ok, msg = False, f"crashed: {exc}"
            lines.append(f"| {label} | {'PASS' if ok else 'FAIL'}: {str(msg).replace('|', '/')[:300]} |")
        (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        (OUT / "summary.md").write_text(f"# T22 results\n\nsummary not written: {exc}\n", encoding="utf-8")
    return 0


def main(argv: list[str]) -> int:
    if argv and argv[0] == "engine":
        return stage_engine(argv[1:] or None)
    stages = {"env": stage_env, "report": stage_report, "e2edata": stage_e2edata}
    if len(argv) != 1 or argv[0] not in stages:
        print("usage: run_T22.py env|engine [part ...]|e2edata|report")
        return 2
    return stages[argv[0]]()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
