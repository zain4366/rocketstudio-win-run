"""run_T12: Aerodynamics measurements (T12). Called by tools/run_T12.ps1, one stage at a time.

Stages
  env        versions of the engine venv; OpenRocket 24.12 and Java found as run_T11 finds them  -> results/T12/env.json
  reference  dev-only: tools/or_aero_reference drives the OpenRocket 24.12 installed on this computer (Java,
             never shipped) over every example file inside it: Cd vs Mach, total and per component
                                                                                         -> results/T12/or_aero_reference.json
  engine     every engine measurement verify_T12 reads: TIR-33 worked examples (V-AERO-01), badges,
             compressibility and continuity, drag closed forms, power-on base drag, roll, pitch damping and
             dynamic stability, stability through the burn and at the wind angle, warnings, sweeps and CSV,
             the 3-DOF pitch term without wind                                           -> results/T12/engine.json
  compare    CERT-05 CP and margin vs OpenRocket (T11's reference, every configuration) and Cd at Mach 0.3 vs
             OpenRocket (this task's reference)                                          -> results/T12/cert05.json
  report     metrics (code hash) and a summary                                           -> results/T12/metrics.json, summary.md

The OpenRocket example files are read from OpenRocket's own jar on this computer and never copied into the
repository (GPL data; verify_T12 X1). Every result file says where it was measured: "laptop" only when
ROCKET_T12_SOURCE says so (run_T12.ps1 sets it); any other source is a dry run and never counts.

Usage:  python tools/run_T12.py <stage>
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T12"
LOGS = OUT / "logs"
ENGINE = ROOT / "engine"
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ROOT / "tools"))

SOURCE = os.environ.get("ROCKET_T12_SOURCE", "cloud-dry-run")
T11_REF = ROOT / "results" / "T11" / "or_reference.json"


def code_hash() -> str:
    """Hash of everything T12's measured numbers depend on (verify_T12 H1). POSIX path order, LF."""
    pats = ["engine/rocketstudio/aero/*.py", "engine/rocketstudio/design/*.py", "engine/rocketstudio/flight/fast3dof.py",
            "engine/rocketstudio/flight/rocketpy_adapter.py", "engine/rocketstudio/flight/cases.py",
            "engine/rocketstudio/api/t12.py", "data/aero/*.json", "validation/cases/V-AERO-01/*", "validation/cases/V-AERO-05/*",
            "tools/t12/linear_fin_theory.py", "engine/tests/unit/test_aero_*.py", "tools/run_T12.py", "tools/or_aero_reference/src/*.java",
            "tools/or_aero_reference/dist/manifest.json", "app/ui/shell/js/pages/aero*.js", "tools/t12/*.cjs"]
    files = sorted({f for p in pats for f in ROOT.glob(p) if f.is_file() and "__pycache__" not in f.parts},
                   key=lambda f: f.relative_to(ROOT).as_posix())
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def jload(p: Path):
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None


def _clean(o):
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if hasattr(o, "item"):
        return _clean(o.item())
    return o


def jdump(obj, p: Path) -> None:
    from run_T11 import redact
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(redact(_clean(obj)), indent=1, ensure_ascii=False, default=str, allow_nan=False) + "\n", encoding="utf-8")


def now() -> str:
    return __import__("datetime").datetime.now().isoformat(timespec="seconds")


def rel(a, b) -> float:
    return abs(a - b) / abs(b) if b != 0 else abs(a - b)


# ----------------------------------------------------------------------------- env and reference

def stage_env() -> int:
    from importlib.metadata import version
    import run_T11 as t11
    vs = {}
    for d in ("numpy", "scipy", "pydantic", "pytest", "rocketpy"):
        try:
            vs[d] = version(d)
        except Exception:  # noqa: BLE001
            vs[d] = None
    jar = t11.find_or_jar()
    java = t11.find_java(jar)
    env = {"source": SOURCE, "python": sys.version.split()[0], "platform": platform.platform(), "versions": vs,
           "openrocket_jar": str(jar) if jar else None, "openrocket_version": t11.or_version(jar) if jar else None,
           "java": java, "java_major": t11.java_major(java) if java else None}
    jdump(env, OUT / "env.json")
    print(json.dumps(env, indent=1))
    return 0


def stage_reference() -> int:
    """Run tools/or_aero_reference (OpenRocket 24.12, dev-only) over every example inside the jar."""
    import tempfile
    import run_T11 as t11
    jar = t11.find_or_jar()
    java = t11.find_java(jar)
    if jar is None or java is None:
        print(f"reference: OpenRocket jar {jar or 'NOT FOUND'}; Java >= 17 {java or 'NOT FOUND'}. Set ROCKET_OR_JAR "
              "(and ROCKET_OR_JAVA) or pass -OpenRocketJar")
        return 1
    if t11.or_version(jar) != "24.12":
        print(f"reference: {jar} is OpenRocket {t11.or_version(jar)}, not 24.12")
        return 1
    man = json.loads((ROOT / "tools/or_aero_reference/dist/manifest.json").read_text(encoding="utf-8"))
    tool = ROOT / man["jar"]
    ex = t11.examples(jar)
    out = OUT / "or_aero_reference.json"
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="t12_examples_") as td:
        paths = []
        for name, data in ex:
            p = Path(td) / name
            p.write_bytes(data)
            paths.append(str(p))
        out.parent.mkdir(parents=True, exist_ok=True)
        LOGS.mkdir(parents=True, exist_ok=True)
        cp = os.pathsep.join([str(jar), str(tool)])
        p = subprocess.run([java, "-Djava.awt.headless=true", "-cp", cp, "ORAeroReference", str(out), SOURCE, *paths],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3600)
        (LOGS / "or_aero_reference.log").write_text(p.stdout + "\n" + p.stderr, encoding="utf-8")
        print(p.stdout[-2000:], p.stderr[-2000:])
        if p.returncode != 0 or not out.is_file():
            print(f"reference: tool exited {p.returncode}")
            return 1
    d = jload(out)
    if d is None:
        bad = out.with_name("or_aero_reference.invalid.json")
        out.replace(bad)
        print(f"reference: the tool wrote invalid JSON; kept as {bad.name}")
        return 1
    d["examples_in_program"] = len(ex)
    d["openrocket_jar_sha256"] = hashlib.sha256(jar.read_bytes()).hexdigest()
    d["date"] = now()
    d["wall_s"] = round(time.perf_counter() - t0, 1)
    jdump(d, out)
    errs = [f["file"] for f in d["files"] if f.get("error")]
    print(f"reference: {len(d['files'])} files, OpenRocket {d['openrocket_version']}, errors {errs}")
    return 0 if not errs else 1


# ----------------------------------------------------------------------------- engine: sample rockets

def sample_design(fin_sets: int = 1, nose_len: float = 0.15, body_len: float = 0.6, r: float = 0.025, shape="ogive",
                  lug: bool = True, button: bool = True, tube_fins: bool = False, boattail: bool = False,
                  cross_section="rounded", cant_deg: float = 0.0):
    """A plain slender rocket built from rocketstudio.design components (our own, not an example file)."""
    from rocketstudio.design.model import component
    kids = [component("trapezoid_fins", "fins", fin_count=3, root_chord_m=0.08, tip_chord_m=0.04, sweep_m=0.04,
                      span_m=0.06, thickness_m=0.003, cross_section=cross_section, cant_rad=math.radians(cant_deg),
                      position={"method": "bottom", "offset": 0.0})]
    if fin_sets > 1:
        kids.append(component("trapezoid_fins", "canards", fin_count=4, root_chord_m=0.04, tip_chord_m=0.02, sweep_m=0.02,
                              span_m=0.03, thickness_m=0.002, position={"method": "top", "offset": 0.05}))
    if tube_fins:
        kids.append(component("tube_fins", "tubes", fin_count=6, length_m=0.06, outer_radius_m=0.01, thickness_m=0.0005,
                              position={"method": "bottom", "offset": -0.1}))
    if lug:
        kids.append(component("launch_lug", "lug", length_m=0.04, outer_radius_m=0.0035, thickness_m=0.0005,
                              position={"method": "middle", "offset": 0.0}))
    if button:
        kids.append(component("rail_button", "button", position={"method": "top", "offset": 0.1}))
    mount = component("inner_tube", "mount", length_m=0.1, outer_radius_m=0.012, thickness_m=0.0005,
                      position={"method": "bottom", "offset": 0.0}, motor_mount={"overhang_m": 0.0})
    kids.append(mount)
    parts = [component("nose_cone", "nose", length_m=nose_len, shape=shape, shape_param=1.0 if shape == "ogive" else 0.0,
                       aft_radius_m=r, material={"name": "plastic", "type": "bulk", "density": 1000.0, "source": "test"}),
             component("body_tube", "body", length_m=body_len, outer_radius_m=r, thickness_m=0.001,
                       material={"name": "card", "type": "bulk", "density": 700.0, "source": "test"}, children=kids)]
    if boattail:
        parts.append(component("transition", "boattail", length_m=0.05, shape="conical", fore_radius_m=r, aft_radius_m=0.7 * r))
    st = component("stage", "sustainer", children=parts)
    return {"schema": 1, "rocket": component("rocket", "sample", children=[st]), "configurations": []}, mount["id"]


def sample_motor(mount_id: str) -> dict:
    return {mount_id: {"launch_mass_kg": 0.12, "burnout_mass_kg": 0.05, "length_m": 0.1, "launch_cg_m": 0.05,
                       "burnout_cg_m": 0.055, "diameter_m": 0.024}}


# ----------------------------------------------------------------------------- engine measurements

def m_tir33() -> dict:
    from rocketstudio.aero import module as am
    case = json.loads((ROOT / "validation/cases/V-AERO-01/case.yaml").read_text(encoding="utf-8"))
    return {"case": "V-AERO-01", "rows": am.tir33_rows(case)}


def m_badges() -> dict:
    from rocketstudio.aero import barrowman as bm, module as am
    rows = []
    for mach in (0.1, 0.3, 0.5, 0.7, 0.79, 0.8, 0.85, 0.9, 1.0, 1.1, 1.2, 1.3, 1.5, 2.0, 3.0):
        for alpha, sl in ((0.0, 12.0), (5.0, 12.0), (12.0, 12.0), (2.0, 4.0)):
            b = bm.badge(mach, math.radians(alpha), sl)
            cd_b = "ESTIMATE" if mach >= 0.8 else b
            rows.append({"mach": mach, "alpha_deg": alpha, "slender": sl, "cp": b, "cna": b, "cd": cd_b})
    d, mid = sample_design()
    res = am.analyze(d, motors=sample_motor(mid), mach=0.95)
    sw = am.sweep(d, "mach", [0.3, 0.9, 1.5])
    carry = (all("badge" in r for r in res["table"]["rows"]) and res["badge"] == "ESTIMATE"
             and all(b == "ESTIMATE" for m_, b in zip(res["drag"]["power_off"]["mach"], res["drag"]["power_off"]["badge"]) if m_ >= 0.8)
             and [r["badge"] for r in sw["rows"]] == ["VERIFIED", "ESTIMATE", "ESTIMATE"])
    return {"rows": rows, "api_rows_carry_badge": bool(carry)}


def _cna1_sub_closed(span, area, cos_gc, aref, mach):
    """Niskanen eq. 3.40, typed from the page."""
    b = math.sqrt(1 - mach * mach)
    return 2 * math.pi * span ** 2 / aref / (1 + math.sqrt(1 + (b * span ** 2 / (area * cos_gc)) ** 2))


def _cna1_sup_fin(root, tip, span, sweep, aref, mach, alpha=1e-6):
    """One flat fin above Mach 1.5 by Barrowman's FIN (X-721-66-162, 1966), typed from the report: the local pressure coefficient of
    each side (Busemann, eqs. 1-2, K3 with its term -12 M^2) at + alpha and - alpha, their difference on every strip (eq. 8, both
    sides carry lift), halved behind the Mach line from the tip (p. 5). FR-T12-01: Niskanen's eqs. 3.45-3.49 count one side only."""
    g, n = 1.4, 1000
    b = math.sqrt(mach * mach - 1)
    k1 = 2 / b
    k2 = ((g + 1) * mach ** 4 - 4 * b ** 2) / (4 * b ** 4)
    k3 = ((g + 1) * mach ** 8 + (2 * g ** 2 - 7 * g - 5) * mach ** 6 + 10 * (g + 1) * mach ** 4 - 12 * mach ** 2 + 8) / (6 * b ** 7)

    def cp(eta):
        return k1 * eta + k2 * eta ** 2 + k3 * eta ** 3
    tot = 0.0
    for i in range(n):
        y = (i + 0.5) * span / n
        le = sweep * y / span
        te = le + root + (tip - root) * y / span
        cone = max(te - max(sweep + b * (span - y), le), 0.0)
        tot += (cp(alpha) - cp(-alpha)) * ((te - le) - cone / 2) * span / n
    return tot / (aref * alpha)


def m_compressibility() -> dict:
    import numpy as np
    from rocketstudio.aero import barrowman as bm, drag as dg, geometry as geo
    d, _ = sample_design(fin_sets=1, boattail=True, cross_section="square")
    m = geo.build(d)
    f = m.fins[0]
    sub = [rel(bm.fin_cna1(f, M, m.ref_area), _cna1_sub_closed(f.span, f.area, f.cos_gamma_c, m.ref_area, M))
           for M in np.arange(0.05, 0.9001, 0.05)]
    sup = [rel(bm.fin_cna1(f, float(M), m.ref_area, a), _cna1_sup_fin(0.08, 0.04, 0.06, 0.04, m.ref_area, float(M), a or 1e-6))
           for M in np.arange(1.5, 3.001, 0.1) for a in (0.0, math.radians(5), math.radians(10))]
    machs = np.arange(0.01, 3.0005, 0.001)
    ser = {k: [] for k in ("cna", "cp", "cd_total", "cd_friction", "cd_pressure", "cd_base")}
    air = dg.isa(0.0)
    for M in machs:
        a = bm.analyze(m, float(M), 0.0)
        r = dg.build_up(m, float(M), air)
        ser["cna"].append(a["cna"])
        ser["cp"].append(a["cp_x_m"])
        ser["cd_total"].append(r["cd"])
        ser["cd_friction"].append(r["friction_cd"])
        ser["cd_pressure"].append(r["pressure_cd"])
        ser["cd_base"].append(r["base_cd"])
    steps = {}
    worst_at = {}
    for k, v in ser.items():
        v = np.asarray(v)
        scale = float(np.max(np.abs(v))) or 1.0
        dv = np.diff(v)
        # a step is an increment that departs from the mean of its neighbours (a jump, not a slope)
        jump = np.abs(dv[1:-1] - 0.5 * (dv[:-2] + dv[2:])) / scale
        steps[k] = float(jump.max())
        worst_at[k] = float(machs[int(jump.argmax()) + 2])
    return {"subsonic_fin_rel_max": max(sub), "subsonic_samples": len(sub), "supersonic_fin_rel_max": max(sup),
            "supersonic_samples": len(sup), "max_step": steps, "max_step_at_mach": worst_at,
            "step_definition": "largest jump between samples 0.001 apart: |increment - mean of the two neighbouring increments|, as a "
                               "fraction of the curve's largest value (a slope is not a step)"}


def m_fin_lift() -> dict:
    """V-AERO-05: the lift of one fin at Mach 1.5 and above against a wind-tunnel wing, the exact flat plate and linear theory."""
    from rocketstudio.aero import barrowman as bm, geometry as geo
    from rocketstudio.design.model import component
    sys.path.insert(0, str(ROOT / "tools" / "t12"))
    import linear_fin_theory as lt
    case = json.loads((ROOT / "validation/cases/V-AERO-05/case.yaml").read_text(encoding="utf-8"))
    rows = []

    def slope(cr, ct, span, sweep, mach, alpha=0.0):
        """Our slope per radian on the fin's own area."""
        fins = component("trapezoid_fins", "f", fin_count=4, root_chord_m=cr, tip_chord_m=ct, sweep_m=sweep, span_m=span, thickness_m=0.0)
        body = component("body_tube", "b", length_m=2 * cr + abs(sweep), outer_radius_m=0.1 * cr, children=[fins])
        d = {"schema": 1, "rocket": component("rocket", "r", children=[component("stage", "s", children=[body])]), "configurations": []}
        f = geo.build(d).fins[0]
        return bm.fin_cna1(f, mach, f.area, alpha)

    def put(kind, name, mach, ours, reference, judged=True, **kw):
        rows.append({"kind": kind, "name": name, "mach": mach, "ours": ours, "reference": reference, "rel": ours / reference - 1.0,
                     "judged": judged, **kw})

    w = case["wind_tunnel"]
    cr, ct, sp = w["root_chord_in"], w["tip_chord_in"], w["span_in"] / 2
    put("wind_tunnel", f"{w['report']} wing {w['wing']}", w["mach"], math.radians(slope(cr, ct, sp, (cr - ct) / 2, w["mach"])),
        w["lift_slope_per_deg_measured"], unit="per degree")
    for pt in case["shock_expansion"]["points"]:                        # no area behind the tip's Mach line: the two-dimensional value
        al = math.radians(pt["alpha_deg"])
        put("shock_expansion", f"flat plate at {pt['alpha_deg']:g} deg", pt["mach"], slope(1.0, 0.0, 1.0, 1.0, pt["mach"], al),
            lt.shock_expansion(pt["mach"], al), unit="per radian")
    ex = case["exact_linear"]
    for M in ex["machs"]:
        b = math.sqrt(M * M - 1)
        for ar in ex["rectangular_aspect_ratios"]:
            put("exact_linear", f"rectangular, aspect ratio {ar:g}", M, slope(1.0, 1.0, ar / 2, 0.0, M), 4 / b * (1 - 1 / (2 * ar * b)),
                unit="per radian")
        put("exact_linear", "triangular, 45 deg", M, slope(1.0, 0.0, 1.0, 1.0, M), 4 / b, unit="per radian")
    sl = case["swept_linear"]
    for q in sl["fins"]:
        g_ = (q["root_chord"], q["tip_chord"], q["span"], q["sweep"])
        for M in sl["machs_reported"] + sl["machs_judged"]:
            put("swept_linear", q["name"], M, slope(*g_, M), lt.fin_slope(*g_, M), M in sl["machs_judged"], unit="per radian")
    return {"case": "V-AERO-05", "rows": rows}


def m_drag_closed() -> dict:
    """Each drag piece vs Niskanen 2013's formula typed here from the page."""
    from rocketstudio.aero import drag as dg, geometry as geo
    out = {}

    def put(name, ours, closed):
        out[name] = {"ours": ours, "closed": closed, "rel": rel(ours, closed) if closed != 0 else abs(ours)}

    put("friction_turbulent", dg.cf_turbulent(2.0e6), 1 / (1.50 * math.log(2.0e6) - 5.6) ** 2)
    put("friction_rough", dg.cf_rough(60e-6, 1.2), 0.032 * (60e-6 / 1.2) ** 0.2)
    put("friction_lowre", dg.cf_turbulent(5.0e3), 1.48e-2)
    cft, cfr = 1 / (1.5 * math.log(3e6) - 5.6) ** 2, 0.032 * (150e-6 / 1.0) ** 0.2
    put("compress_sub", dg.cf_compressible(cft, cfr, 0.6), max(cft, cfr) * (1 - 0.1 * 0.36))
    put("compress_sup_turb", dg.cf_compressible(cft, 0.0, 2.0), cft / (1 + 0.15 * 4) ** 0.58)
    put("compress_sup_rough", dg.cf_compressible(cft, cfr, 2.0), max(cft / (1 + 0.15 * 4) ** 0.58, cfr / (1 + 0.18 * 4)))
    phi = math.atan(0.025 / 0.1)
    put("nose_pressure_sub", dg.nose_pressure_cd("conical", 0.0, 2.0, phi, 0.0), 0.8 * math.sin(phi) ** 2)
    fn = 3.0
    put("nose_pressure_cone_sup", dg.nose_pressure_cd("conical", 0.0, fn, 0.0, 2.0),
        2.1 / (1 + 4 * fn * fn) + 0.5 / math.sqrt((1 + 4 * fn * fn) * (4 - 1)))
    put("nose_pressure_ogive", dg.nose_pressure_cd("ogive", 0.3, fn, 0.0, 2.0),
        (0.72 * (0.3 - 0.5) ** 2 + 0.82) * (2.1 / (1 + 4 * fn * fn) + 0.5 / math.sqrt((1 + 4 * fn * fn) * 3)))
    put("nose_pressure_haack", dg.nose_pressure_cd("haack", 0.0, fn, 0.0, 2.0),
        0.82 * (2.1 / (1 + 4 * fn * fn) + 0.5 / math.sqrt((1 + 4 * fn * fn) * 3)))
    out["boattail"] = {"ours": dg.base_cd(0.5) * dg.boattail_factor(2.0), "closed": (0.12 + 0.13 * 0.25) * (3 - 2.0) / 2,
                       "rel": rel(dg.base_cd(0.5) * dg.boattail_factor(2.0), (0.12 + 0.13 * 0.25) * 0.5)}
    # a conical shoulder, length 0.03, radius growing by 0.01 (f_N = 1.5): eq. 3.86-3.87 with B.5-B.6 typed out
    ph = math.atan(0.01 / 0.03)
    cd0 = 0.8 * math.sin(ph) ** 2
    cd1 = math.sin(math.atan(1 / (2 * 1.5)))
    a_ = cd1 - cd0
    b_ = max(4 / 2.4 * (1 - 0.5 * cd1) / a_, 1.0)
    put("shoulder", dg.nose_pressure_cd("conical", 0.0, 1.5, ph, 0.3), a_ * 0.3 ** b_ + cd0)
    put("fin_le_rounded", dg.fin_le_cd(0.5), (1 - 0.25) ** -0.417 - 1)
    put("fin_le_square", dg.stagnation_cd(0.5), 0.85 * (1 + 0.25 / 4 + 0.0625 / 40))
    put("fin_te", dg.base_cd(1.5), 0.25 / 1.5)
    put("base_off", dg.base_cd(0.3), 0.12 + 0.13 * 0.09)
    put("stagnation", dg.stagnation_cd(2.0), 0.85 * (1.84 - 0.76 / 4 + 0.166 / 16 + 0.035 / 64))
    put("lug", dg.lug_cd(0.03, 0.007, 0.3) * dg.lug_area(0.0035, 0.003, 0.03),
        max(1.3 - 0.3 * 0.03 / 0.007, 1) * 0.85 * (1 + 0.09 / 4 + 0.0081 / 40)
        * (math.pi * 0.0035 ** 2 - math.pi * 0.003 ** 2 * max(1 - 0.03 / 0.007, 0)))
    # a rail button (base 2 mm, waist 5.7 mm of 8 mm, flange 2 mm; 9.7 mm wide) inside a 12 mm boundary layer at
    # Mach 0.15, where NACA TN 2960 Fig. 7 is Cd = 1.2 + 0.1 M: with u = (y/delta)^(1/7) the drag area is
    # sum w delta [1.2 (7/9) s^(9/7) + 0.1 M (7/10) s^(10/7)] between the s = y/delta of each part
    dl, mb = 0.012, 0.15
    prt = [(0.0, 0.002, 0.0097), (0.002, 0.0077, 0.008), (0.0077, 0.0097, 0.0097)]
    F = lambda s_: 1.2 * 7 / 9 * s_ ** (9 / 7) + 0.1 * mb * 0.7 * s_ ** (10 / 7)
    put("rail_button", dg.protrusion_cd_area(prt, dl, mb), sum(w * dl * (F(b / dl) - F(a / dl)) for a, b, w in prt))
    # a whole rocket: base power on (motor removes its area from the base), friction of the bodies (eq. 3.85)
    d, mid = sample_design(lug=False, button=False)
    m = geo.build(d)
    from rocketstudio.aero import stability as st
    areas = st.motor_base_areas(d, m, sample_motor(mid))
    off = dg.build_up(m, 0.3)
    on = dg.build_up(m, 0.3, power_on=True, motor_area=areas)
    body_id = [b.id for b in m.bodies if b.type == "body_tube"][0]
    r_b = m.bodies[1].r_aft
    b_off = [r for r in off["rows"] if r["id"] == body_id][0]["base"]
    b_on = [r for r in on["rows"] if r["id"] == body_id][0]["base"]
    put("base_on", b_on, dg.base_cd(0.3) * (math.pi * r_b ** 2 - math.pi * 0.012 ** 2) / m.ref_area)
    full = {body_id: math.pi * r_b ** 2}
    b_full = [r for r in dg.build_up(m, 0.3, power_on=True, motor_area=full)["rows"] if r["id"] == body_id][0]["base"]
    out["base_on_full"] = {"ours": b_full, "closed": 0.0, "rel": abs(b_full)}
    air = dg.isa(0.0)
    v = 0.3 * air.speed_of_sound
    re = v * m.length / air.kinematic_viscosity
    cf = max(1 / (1.5 * math.log(re) - 5.6) ** 2, 0.032 * (60e-6 / m.length) ** 0.2) * (1 - 0.1 * 0.09)
    wet = sum(b.wetted_area for b in m.bodies)
    closed = cf * (1 + 1 / (2 * m.fineness)) * wet / m.ref_area
    ours = sum(r["friction"] for r in off["rows"] if r["type"] in ("nose_cone", "body_tube"))
    out["body_friction_total"] = {"ours": ours, "closed": closed, "rel": rel(ours, closed)}
    ok_on = True
    for M in [0.1 * i for i in range(1, 30)]:
        if dg.build_up(m, M, power_on=True, motor_area=areas)["cd"] > dg.build_up(m, M)["cd"] + 1e-15:
            ok_on = False
    return {"pieces": out, "power_on": {"on_le_off_everywhere": ok_on, "base_equal_motor_cd": abs(b_full),
                                         "base_off_m03": b_off, "base_on_m03": b_on}}


def m_roll() -> dict:
    from rocketstudio.aero import barrowman as bm, dynamics as dy, geometry as geo
    from rocketstudio.design.model import component
    d, _ = sample_design(cant_deg=1.0)
    m = geo.build(d)
    f = m.fins[0]
    cr, ct, s, rt = 0.08, 0.04, 0.06, f.body_radius
    out = {}
    closed_t = (cr + ct) / 2 * rt ** 2 * s + (cr + 2 * ct) / 3 * rt * s ** 2 + (cr + 3 * ct) / 12 * s ** 3       # eq. 3.70
    v0, M = 100.0, 0.3
    omega = 5.0
    cna0 = 2 * math.pi / math.sqrt(1 - M * M)
    out["damping_trapezoid"] = {"ours": dy.roll_damping(f, M, m.ref_area, m.ref_length, omega, v0),
                                "closed": 3 * cna0 * omega / (m.ref_area * m.ref_length * v0) * closed_t}
    c1 = bm.fin_cna1(f, M, m.ref_area)
    ymac = s / 3 * (cr + 2 * ct) / (cr + ct)                                                                  # eq. 3.33
    out["forcing_trapezoid"] = {"ours": dy.roll_forcing(f, M, m.ref_area, m.ref_length),
                                "closed": 3 * (ymac + rt) * c1 * math.radians(1.0) / m.ref_length}           # eq. 3.66
    feq_closed = m.ref_area * math.sqrt(1 - M * M) * v0 * (ymac + rt) * c1 * math.radians(1.0) / (4 * math.pi ** 2 * closed_t)
    out["equilibrium_trapezoid"] = {"ours": dy.solve_equilibrium_roll(f, M, m.ref_area, m.ref_length, v0) / (2 * math.pi),
                                    "closed": feq_closed}                                                     # eq. 3.73
    ell = component("elliptical_fins", "ell", fin_count=4, root_chord_m=0.07, span_m=0.05, cant_rad=math.radians(0.5))
    body = component("body_tube", "b", length_m=0.5, outer_radius_m=0.02, children=[ell])
    de = {"schema": 1, "rocket": component("rocket", "r", children=[component("stage", "s", children=[
        component("nose_cone", "n", length_m=0.1, aft_radius_m=0.02), body])]), "configurations": []}
    me = geo.build(de)
    fe = me.fins[0]
    rt_e = fe.body_radius
    closed_e = 0.07 * (math.pi / 4 * rt_e ** 2 * 0.05 + 2 / 3 * rt_e * 0.05 ** 2 + math.pi / 16 * 0.05 ** 3)        # eq. 3.71
    out["damping_elliptical"] = {"ours": dy.roll_damping(fe, M, me.ref_area, me.ref_length, omega, v0),
                                 "closed": 4 * cna0 * omega / (me.ref_area * me.ref_length * v0) * closed_e}
    ymac_e = 4 * 0.05 / (3 * math.pi)
    out["forcing_elliptical"] = {"ours": dy.roll_forcing(fe, M, me.ref_area, me.ref_length),
                                 "closed": 4 * (ymac_e + rt_e) * bm.fin_cna1(fe, M, me.ref_area) * math.radians(0.5) / me.ref_length}
    for v in out.values():
        v["rel"] = rel(v["ours"], v["closed"])
    return out


def m_dynamics() -> dict:
    from rocketstudio.aero import barrowman as bm, dynamics as dy, geometry as geo
    d, _ = sample_design()
    m = geo.build(d)
    a = bm.analyze(m, 0.3, 0.0)
    rho, v, I, xcg, mdot, xn = 1.1, 120.0, 0.08, 0.42, 0.05, 0.75
    c1, c2 = dy.moment_coefficients(a["rows"], a["cna"], a["cp_x_m"], xcg, rho, v, m.ref_area, mdot, xn)
    c1_closed = 0.5 * rho * v * v * m.ref_area * a["cna"] * (a["cp_x_m"] - xcg)
    c2_closed = 0.5 * rho * v * m.ref_area * sum(r["cna"] * (r["cp_x"] - xcg) ** 2 for r in a["rows"]) + mdot * (xn - xcg) ** 2
    wn = dy.natural_frequency(c1, I)
    z = dy.damping_ratio(c1, c2, I)
    out = {"c1_corrective": {"ours": c1, "closed": c1_closed}, "c2_damping": {"ours": c2, "closed": c2_closed},
           "natural_frequency": {"ours": wn, "closed": math.sqrt(c1_closed / I)},
           "damping_ratio": {"ours": z, "closed": c2_closed / (2 * math.sqrt(c1_closed * I))},
           "pitch_damping_body": {"ours": dy.pitch_damping_body(0.4, 0.02, 3.0, 50.0, m.ref_area, m.ref_length),
                                  "closed": 0.55 * 0.4 ** 4 * 0.02 * 9.0 / (m.ref_area * m.ref_length * 2500.0)},
           "pitch_damping_fins": {"ours": dy.pitch_damping_fins(6, 0.003, 0.3, 3.0, 50.0, m.ref_area, m.ref_length),
                                  "closed": 0.6 * 4 * 0.003 * 0.3 ** 3 * 9.0 / (m.ref_area * m.ref_length * 2500.0)}}
    for k, vv in out.items():
        vv["rel"] = rel(vv["ours"], vv["closed"])
    t = [0.1 * i for i in range(50)]
    wn_t = [20.0] * 50
    cross = dy.resonance_warnings(t, [1.0 * i for i in range(50)], wn_t)
    quiet = dy.resonance_warnings(t, [5.0 + 0.1 * i for i in range(50)], wn_t)
    out["resonance"] = {"warned_when_crossing": len(cross) == 1 and abs(cross[0]["time_s"] - 2.0) < 1e-9,
                        "silent_when_not": quiet == [], "crossing": cross}
    return out


def m_stability() -> dict:
    from rocketstudio.aero import barrowman as bm, geometry as geo, stability as st
    d, mid = sample_design()
    mot = sample_motor(mid)
    m = geo.build(d)
    tb = st.through_burn(d, mot, None, 1.6, 0.3, [0.0, 0.1, 1.5, 1.6], [0.0, 30.0, 25.0, 0.0], 41, m)
    a = bm.analyze(m, 0.3, 0.0)
    launch = st.mass_state(d, mot, None, 0.0)
    burn = st.mass_state(d, mot, None, 1.0)
    m_l = st.margin(a["cp_x_m"], launch["cg_x_m"], m.ref_length)
    m_b = st.margin(a["cp_x_m"], burn["cg_x_m"], m.ref_length)
    w = st.at_wind(m, launch["cg_x_m"], 18.0, 4.0, 0.06)
    lift = w["cna"] > w["cna_alpha0"] and abs(w["cp_x_m"] - w["cp_x_alpha0_m"]) > 0
    return {"samples": len(tb["rows"]), "t0_vs_launch_cal": abs(tb["rows"][0]["margin_cal"] - m_l),
            "burnout_vs_burnout_cal": abs(tb["rows"][-1]["margin_cal"] - m_b), "launch_cal": m_l, "burnout_cal": m_b,
            "min_margin_cal": tb["min_margin_cal"], "alpha_wind_rel": rel(w["alpha_rad"], math.atan(4.0 / 18.0)),
            "alpha_wind_deg": w["alpha_deg"], "margin_at_wind_cal": w["margin_cal"], "body_lift_included": bool(lift)}


def m_warnings() -> dict:
    from rocketstudio.aero import barrowman as bm, geometry as geo
    out = {}

    def codes(design, mach=0.3, alpha_deg=0.0):
        a = bm.analyze(geo.build(design), mach, math.radians(alpha_deg))
        return a["warnings"]

    clean, _ = sample_design()
    cases = {"ALPHA_ABOVE_10": (clean, 0.3, 12.0), "NOT_SLENDER": (sample_design(body_len=0.1, nose_len=0.05)[0], 0.3, 2.0),
             "ESTIMATE_TRANSONIC": (clean, 1.0, 0.0), "ESTIMATE_SUPERSONIC": (clean, 2.0, 0.0),
             "MULTIPLE_FIN_SETS": (sample_design(fin_sets=2)[0], 0.3, 0.0), "TUBE_FIN_ESTIMATE": (sample_design(tube_fins=True)[0], 0.3, 0.0)}
    for code, (dz, mach, al) in cases.items():
        ws = codes(dz, mach, al)
        hit = [w for w in ws if w["code"] == code]
        out[code] = {"warned": bool(hit), "named": bool(hit) and len(hit[0]["message"]) > 10, "message": hit[0]["message"] if hit else ""}
    out["clean_warnings"] = len(codes(clean, 0.3, 2.0))
    return out


def m_sweep() -> dict:
    from rocketstudio.aero import geometry as geo, sweep as sw
    d, _ = sample_design(cant_deg=0.5)
    m = geo.build(d)
    out = {}
    for var, vals in (("mach", [0.05 * i for i in range(1, 41)]), ("alpha", [0.5 * i for i in range(0, 31)]),
                      ("roll_rate", [2.0 * i for i in range(0, 26)])):
        rows = sw.sweep(m, var, vals)
        text = sw.to_csv(rows)
        back = sw.from_csv(text)
        same = len(back) == len(rows) and all(all((b[k] == r[k]) if k == "badge" else (float(b[k]) == float(r[k]))
                                                  for k, _ in sw.COLUMNS) for b, r in zip(back, rows))
        head = text.splitlines()[0]
        units = all(u in head for u in ("cn_alpha_per_rad", "cp_m", "alpha_deg", "roll_rate_rad_s", "mach_1"))
        changes = len({round(r[{"mach": "cd", "alpha": "cn", "roll_rate": "roll_damping"}[var]], 12) for r in rows}) > 1
        out[var] = {"points": len(rows), "csv_roundtrip": bool(same and changes), "units_in_header": units}
    return out


def m_pitch_term() -> dict:
    from rocketstudio.flight import cases, fast3dof as F, rocketpy_adapter as rpa
    c = cases.load(ROOT / "validation/cases/V-FLT-23")
    c = json.loads(json.dumps(c))
    c["launch"]["inclination_deg"] = 90.0
    c["environment"]["atmosphere"] = {"model": "standard"}
    iv = rpa.fast3dof_input(c)
    ip = rpa.fast3dof_input(c, attitude="pitch")
    rv, rp = F.simulate(iv), F.simulate(ip)
    t0 = time.perf_counter()
    F.simulate(ip)
    tp = time.perf_counter() - t0
    return {"case": "V-FLT-23, vertical rail, no wind", "apogee_gravity_turn_m": rv.apogee_agl_m, "apogee_pitch_m": rp.apogee_agl_m,
            "no_wind_vertical_rel": rel(rp.apogee_agl_m, rv.apogee_agl_m), "pitch_run_ms": 1e3 * tp}


PARTS = {"barrowman_example": m_tir33, "badges": m_badges, "compressibility": m_compressibility, "fin_lift": m_fin_lift, "drag": m_drag_closed,
         "roll": m_roll, "dynamics": m_dynamics, "stability": m_stability, "warnings": m_warnings, "sweep": m_sweep,
         "pitch_term": m_pitch_term}


def stage_engine() -> int:
    out: dict = {"source": SOURCE, "date": now(), "code_hash": code_hash()}
    errors = {}
    for name, fn in PARTS.items():
        t0 = time.perf_counter()
        try:
            r = fn()
            if name == "drag":
                out["drag_closed_forms"] = r["pieces"]
                out["power_on"] = r["power_on"]
            else:
                out[name] = r
        except Exception as e:  # noqa: BLE001
            import traceback
            errors[name] = f"{type(e).__name__}: {e}"
            traceback.print_exc()
        print(f"engine: {name} {time.perf_counter() - t0:.1f} s{' ERROR ' + errors[name] if name in errors else ''}")
    out["errors"] = errors
    jdump(out, OUT / "engine.json")
    return 1 if errors else 0


# ----------------------------------------------------------------------------- CERT-05 and Cd

def _examples() -> list:
    import run_T11 as t11
    return t11.examples(t11.find_or_jar())


def _motors(cfg: dict) -> dict:
    out = {}
    for mm in cfg.get("motors", []):
        out[mm["mount_id"]] = {"launch_mass_kg": mm["launch_mass_kg"], "burnout_mass_kg": mm["burnout_mass_kg"],
                               "length_m": mm["length_m"], "launch_cg_m": mm["launch_cg_from_front_m"],
                               "burnout_cg_m": mm["burnout_cg_from_front_m"]}
    return out


def stage_compare() -> int:
    from rocketstudio.aero import barrowman as bm, drag as dg, geometry as geo
    from rocketstudio.design import massprops, ork
    ref = jload(T11_REF)
    aref = jload(OUT / "or_aero_reference.json")
    if not ref:
        print("compare: results/T11/or_reference.json missing")
        return 1
    refs = {f["file"]: f for f in ref.get("files", [])}
    arefs = {f["file"]: f for f in (aref or {}).get("files", [])}
    rows, cd_rows, comp = [], [], {}
    for name, data in _examples():
        r = refs.get(name)
        try:
            d = ork.import_ork(data, name)
        except Exception as e:  # noqa: BLE001
            rows.append({"file": name, "config": None, "error": f"{type(e).__name__}: {e}"[:200]})
            continue
        ours_cfgs = {c["id"]: c for c in d.get("configurations") or []}
        for cfg in (r or {}).get("configs", []):
            cp = cfg.get("cp") or {}
            if cp.get("x_m") is None:
                continue
            row = {"file": name, "config": cfg["id"], "config_name": cfg.get("name"), "default": cfg.get("default"),
                   "sha256": hashlib.sha256(data).hexdigest()}
            try:
                st = (ours_cfgs.get(cfg["id"]) or {}).get("stages_active")
                m = geo.build(d, st)
                a = bm.analyze(m, 0.3, 0.0)
                mp_ = massprops.compute(d, _motors(cfg) or None, st)
                cg = (mp_.get("launch") or mp_["structure"])["cg_m"][0]
                L = cfg["length_m"]
                mg = (a["cp_x_m"] - cg) / m.ref_length
                row.update({"ours_cp_m": a["cp_x_m"], "or_cp_m": cp["x_m"], "cp_rel_length": (a["cp_x_m"] - cp["x_m"]) / L,
                            "ours_cna": a["cna"], "or_cna": cp.get("cna"), "ours_ref_m": m.ref_length, "or_ref_m": cp.get("ref_length_m"),
                            "ours_margin_cal": mg, "or_margin_cal": cp.get("margin_cal_launch"),
                            "margin_diff_cal": mg - cp["margin_cal_launch"] if cp.get("margin_cal_launch") is not None else None,
                            "ours_cg_m": cg, "length_m": L})
                if cfg.get("default"):
                    comp[name] = [{k: v for k, v in rr.items() if k in ("name", "type", "cna", "cp_x")} for rr in a["rows"]]
                ac = next((c for c in (arefs.get(name) or {}).get("configs", []) if c.get("id") == cfg["id"]), None)
                if ac and ac.get("drag"):
                    pt = next(p for p in ac["drag"] if abs(p["mach"] - 0.3) < 1e-9)
                    at = ac.get("atmosphere") or {}
                    air = dg.Air(at.get("temperature_K", 288.15), at.get("pressure_Pa", 101325.0))
                    ours = dg.build_up(m, 0.3, air)
                    cd_rows.append({"file": name, "config": cfg["id"], "config_name": cfg.get("name"), "mach": 0.3,
                                    "ours_cd": ours["cd"], "or_cd": pt["cd"], "cd_rel": (ours["cd"] - pt["cd"]) / pt["cd"],
                                    "ours": {k: ours[k] for k in ("friction_cd", "pressure_cd", "base_cd", "reynolds")},
                                    "or": {k: pt[k] for k in ("friction_cd", "pressure_cd", "base_cd")}})
            except Exception as e:  # noqa: BLE001
                row["error"] = f"{type(e).__name__}: {e}"[:200]
            rows.append(row)
    jdump({"source": SOURCE, "date": now(), "code_hash": code_hash(), "rows": rows, "cd_rows": cd_rows,
           "conditions": "Mach 0.3, alpha 0 (OpenRocket's CP defaults); margin with OpenRocket's motor masses and CGs as data; "
                         "Cd in OpenRocket's atmosphere"}, OUT / "cert05.json")
    jdump(comp, LOGS / "cert05_cp_components.json")
    for r in rows:
        if r.get("error"):
            print(f"{r['file']}: ERROR {r['error']}")
        elif r.get("default"):
            print(f"{r['file'][:34]:34s} CP {100 * r['cp_rel_length']:+.3f} %L  margin {r['margin_diff_cal'] if r['margin_diff_cal'] is None else round(r['margin_diff_cal'], 3)} cal")
    for r in cd_rows:
        print(f"{r['file'][:34]:34s} [{str(r['config_name'])[:14]}] Cd ours {r['ours_cd']:.3f} OR {r['or_cd']:.3f} ({100 * r['cd_rel']:+.1f} %)")
    return 0


# ----------------------------------------------------------------------------- report

def stage_report() -> int:
    from run_T11 import redact
    h = code_hash()
    m = {"task": "T12", "source": SOURCE, "code_hash": h, "date": now()}
    for name in ("engine.json", "cert05.json", "or_aero_reference.json", "ui/e2e.json"):
        d = jload(OUT / name) or {}
        m[name] = {"source": d.get("source"), "date": d.get("date"), "code_hash": d.get("code_hash")}
    jdump(m, OUT / "metrics.json")
    py = os.environ.get("ROCKET_PYTHON") or sys.executable
    p = subprocess.run([py, "-I", str(ROOT / "tools" / "verify_T12.py")], capture_output=True, text=True, encoding="utf-8", errors="replace")
    lines = [f"# T12 results ({SOURCE}, {m['date']})", "", f"code hash {h[:12]}", "", "| Check | Result |", "|---|---|"]
    for ln in p.stdout.splitlines():
        if ln.startswith("[PASS]") or ln.startswith("[FAIL]"):
            res, rest = ln[1:5], ln[7:]
            lines.append(f"| {rest.replace('|', '/')} | {res} |")
    lines += ["", (p.stdout.strip().splitlines() or ["verify_T12: not run"])[-1]]
    (OUT / "summary.md").write_text(redact("\n".join(lines) + "\n"), encoding="utf-8")
    print("\n".join(lines))
    return 0


STAGES = {"env": stage_env, "reference": stage_reference, "engine": stage_engine, "compare": stage_compare, "report": stage_report}


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in STAGES:
        print(f"usage: run_T12.py {{{'|'.join(STAGES)}}}")
        return 2
    return STAGES[argv[1]]()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
