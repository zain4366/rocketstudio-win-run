"""verify_T22: structures (STR-01, STR-02, STR-10), aerodynamic extensions (AER-04 import, AER-09 to AER-13) and their pages
(UX-SR1, UX-SR2) (PLAN 11.0 rule 4; T22 "Checks first"; PLAN 8.6, 8.8, 8.13).

Run with the engine venv's Python (tools/verify_T22.ps1). Reads what tools/run_T22.py measured (results/T22/engine.json) and what the
page run tools/t22/e2e_T22.cjs measured (results/T22/ui.json); runs the repository checks and the unit tests itself. Numbers count only
from source "laptop" (engine.json) and "webview2" (ui.json, the installed app). Other sources (dev, Linux) never count.
The same measurements from a named run on GitHub's Windows machines count too, under their own labels (owner's decision 2026-12-24,
ADR-020 decision 20; tools/measured_on.py). No limit changed.

Every threshold below was written in the commit "T22: checks", before any engine code (ADR-022). PLAN 8.6's T22 rows are frozen in that
commit. Never loosened (PLAN 11.0 rule 4). The published values are the validation cases'; this file recomputes the closed forms itself.

Checks
  A13 add-on drag (AER-13; V-AERO-03): for every item of the case, our drag coefficient on the free-stream dynamic pressure and the
      item's own frontal area within the case's 10 % of NACA TM 1299's; every kind in ADDON_KINDS covered; the mean dynamic pressure
      ratio within 6 % of the ratios the report prints; the half-bodies and the windshield (independent) are reported beside ours
  B13 add-on parts in the build-up (AER-13): for each kind, CD with the part minus CD without equals the part's row (<= BUILDUP_TOL
      absolute), the row is above zero and carries its validity notes, power off and on; an overridden part contributes its override
  R1  RASAero II's published case (V-AERO-02): our CD and CP at every Mach number of the case beside RASAero II's and the wind
      tunnel's, each reference value equal to the case's; shown on the validation page as reported, without a verdict
  L1  loads (STR-01): shear and bending moment close at the free ends: residuals <= EQUILIBRIUM_TOL of the largest value, on >=
      LOAD_ROCKETS_MIN rockets and >= LOAD_INSTANTS_MIN instants each; the closed forms of a uniform free body (side force at the
      nose, thrust at the tail) within CLOSED_TOL; the worst instant is the one with the largest bending moment
  L2  stresses and fin root loads (STR-01): sigma = P/A +- M r/I and the fin root moment recomputed here from the returned section and
      loads (<= RECOMPUTE_TOL); a material without a value on file gives no margin and says so
  F1  flutter (STR-02; V-STR-01): the worked example's flutter speed at three thicknesses and its intermediate values within the
      case's tolerance; TN 4197's constant 39.3 psi within its tolerance
  F2  flutter along the trajectory (STR-02, UX-SR2): flutter speed at >= FLUTTER_POINTS_MIN trajectory points recomputed here from the
      returned fin, shear modulus and air (<= RECOMPUTE_TOL); the smallest margin is the series' smallest; badge pass at or above
      FLUTTER_POOR, warn below, fail below FLUTTER_UNSAFE
  K1  buckling (STR-10): NASA SP-8007's correlation factors and critical stresses and Euler's load recomputed here (<= RECOMPUTE_TOL);
      the interaction P/Pcr + M/Mcr; every coupler and joint carries the diagram's own shear, moment and axial load at its station
  H1  heating (AER-12; V-AERO-04): the turbulent recovery factor within the case's tolerance of Table I; the identities; the largest
      total and recovery temperature along the trajectory recomputed here; the result says "screening"
  I1  imported tables (AER-04): our own table exported and imported again flies the same flight (<= IMPORT_TOL); a CD table raised by 20 %
      lowers the apogee; a CN_alpha table lowered by 20 % lowers the smallest margin; each curve's source is chosen on its own;
      RASAero-style and plain headers are read; every malformed file in IMPORT_ERRORS is refused with its code; built-in stays default
  A9  body lift at higher angle of attack (AER-09): Jorgensen's normal force recomputed here (<= RECOMPUTE_TOL); CP at ALPHA_SMALL within
      CP_SMALL_TOL of the length of the linear CP; CP and CN against alpha from 0 to >= ALPHA_MAX_MIN degrees
  A10 fin misalignment (AER-10): the equilibrium roll rate for ROLL_ANGLE_DEG equals the roll model's for the same cant (<=
      ROLL_TOL), is proportional for small angles and zero for none; roll-pitch resonance is judged with it
  A11 weathercocking (AER-11): the angle is atan(wind / speed) (<= 1e-12 rad) on a grid of rail-exit speeds and winds
  D1  old projects: the aerodynamics, mass and flight results of >= OLD_PROJECTS_MIN projects without T22 inputs equal the code before
      T22 bit for bit (the parent of "T22: checks", a git worktree), 3-DOF and 6-DOF
  M1  module and API: the structures module solves in the pipeline after the flight and goes stale when the design changes; the import,
      the source choice and an add-on part are one undo step each and undo restores
  P1  page run (UX-SR1, UX-SR2, UX-AE2): every T22 ID has >= 1 assertion and none failed; each named feature (UI_FEATURES)
      asserted; 0 console errors; 0 external requests
  P2  UX-PF1 page switch < PAGE_SWITCH_MS on every new tab: first visit and >= LATER_VISITS_MIN later visits
  P3  contrast as T18: every new tab in all four themes, text >= TEXT_CONTRAST:1, outlines >= LINE_CONTRAST:1
  P4  keyboard: every control on the new tabs reachable by Tab, and the instant picker moves from the keyboard
  X1  validation cases: case.yaml + source.md, citation, table or figure, how the numbers were read; only our own transcription
  X2  material data (data/structures/materials.json): every number has a source; a missing one is null, never a guess
  N1  no new network calls: the structures package, the new aero files, api/t22.py and tools/t22 import no network module
  Q2  carry-overs: run_T22's verify stage accepts exactly the known failures run_T21 accepts; its installer builds ship T18's
      ThrustCurve.org snapshot; env refreshes the build venv; run_T6's t2measure fix kept; APP_NAME not in results/T22; PLAN's T22
      rows say "frozen at T22"; the sidecar ships data/structures
  U1  T22 unit tests (engine/tests/unit/test_t22_*.py, tools/t22/test_verify_T22.py): 0 failed, 0 skipped
  T1  only laptop measurements count
  H2  results current: results/T22/metrics.json code hash equals the hash of the code now

Prints one line per check and "verify_T22: PASS" only if all pass.
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T22"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

from measured_on import counts  # noqa: E402

# ---- thresholds (written in "T22: checks", before any engine code; ADR-022; never loosened, PLAN 11.0 rule 4)
ADDON_KINDS = ("camera_shroud", "rail_guide", "raceway", "bracket", "fairing")
ADDON_TOL = 0.10                  # T22 prompt: AER-13 vs a published protuberance-drag reference <= 10 % per item
QRATIO_TOL = 0.06                 # mean dynamic pressure in the layer vs the report's printed c_w / C_w (2 figures)
BUILDUP_TOL = 1e-12               # an add-on's row is exactly what it adds to CD
EQUILIBRIUM_TOL = 1e-6            # T22 prompt: sum of forces and moments ~ 0; of the largest shear / moment
LOAD_ROCKETS_MIN, LOAD_INSTANTS_MIN = 3, 20
CLOSED_TOL = 1e-3                 # uniform free body: V, M, N and the largest M against the closed forms
RECOMPUTE_TOL = 1e-9              # closed forms recomputed here from the returned inputs
FLUTTER_POINTS_MIN = 50
FLUTTER_POOR, FLUTTER_UNSAFE = 0.25, 0.20          # Apogee Peak of Flight 615: < 25 % poor, < 20 % potentially unsafe (guidance)
IMPORT_TOL = 1e-9                 # the same table imported flies the same flight (relative, apogee and largest speed)
IMPORT_ERRORS = ("AERO_TABLE_EMPTY", "AERO_TABLE_NO_MACH", "AERO_TABLE_NO_CURVE", "AERO_TABLE_NOT_A_NUMBER", "AERO_TABLE_RANGE",
                 "AERO_TABLE_DUPLICATE_MACH", "AERO_TABLE_TOO_FEW_ROWS")
ALPHA_SMALL_DEG = 0.1
CP_SMALL_TOL = 0.002              # of the rocket's length, at ALPHA_SMALL_DEG
ALPHA_MAX_MIN = 20.0
ROLL_ANGLE_DEG = 0.5              # KICKOFF AER-10's example
ROLL_TOL = 1e-6
WEATHERCOCK_TOL = 1e-12
OLD_PROJECTS_MIN = 3
PAGE_SWITCH_MS = 150.0            # UX-PF1, PLAN 8.11
LATER_VISITS_MIN = 5
TEXT_CONTRAST = 4.5               # UX-A1, PLAN 8.11 (as T18)
LINE_CONTRAST = 3.0
CONTRAST_SAMPLES_MIN = 200
THEMES = ("dark", "light", "hc-dark", "hc-light")
NEW_TABS = ("structures/Loads", "structures/Fin flutter", "structures/Heating", "aero/High angle", "aero/Roll and wind")
T22_IDS = ("STR-01", "STR-02", "STR-10", "AER-04", "AER-09", "AER-10", "AER-11", "AER-12", "AER-13", "UX-SR1", "UX-SR2")
UI_FEATURES = ("units", "stale_badge", "credibility_popover", "show_calculation", "rocket_outline_same_axis", "shear_moment_diagrams",
               "instant_picker", "stress_margin_table", "joint_table", "buckling_table", "flutter_plot", "flutter_margin_shaded",
               "flutter_badge", "heating_screening_label", "import_table", "import_error_named", "source_per_curve", "sweep_overlay",
               "cp_vs_alpha", "misalignment_roll", "weathercock_plot", "addon_in_designer", "addon_in_drag_table",
               "rasaero_on_validation_page")
CASES = ("V-AERO-02", "V-AERO-03", "V-AERO-04", "V-STR-01")
NET_MODULES = ("socket", "urllib", "http.client", "requests", "ftplib", "smtplib", "ssl", "websocket", "aiohttp", "httpx")
SOURCE = "laptop"
UI_SOURCE = "webview2"
RUN_HINT = "laptop: tools\\run_T22.ps1 -Stage all"
KNOWN_FAILURES = {"verify_T15": ["B1"], "verify_T17": ["S2"], "verify_T19": ["A1", "B1"], "verify_T20": ["R1"]}     # as run_T21.ps1
PLAN_ROWS = ("Add-on drag (AER-13)", "Imported aero tables (AER-04)", "Body lift at higher angle of attack (AER-09)",
             "Fin misalignment, weathercocking (AER-10, AER-11)", "Aerodynamic heating (AER-12)", "Loads and stresses (STR-01)",
             "Fin flutter (STR-02)", "Buckling and joints (STR-10)")
THIRD_PARTY_SUFFIXES = (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".xlsx", ".xls", ".mat", ".h5", ".nc")
KAPPA = 1.4


def load(rel: str, base: Path = OUT):
    p = base / rel
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None


def _num(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return math.nan


def _le(x, tol: float) -> bool:
    v = _num(x)
    return math.isfinite(v) and 0.0 <= v <= tol


def _fail(probs: list[str], n: int = 4):
    return False, "; ".join(probs[:n]) + (f" (+{len(probs) - n} more)" if len(probs) > n else "")


def need(eng, part: str, source: str = SOURCE, what: str = "engine.json"):
    if not eng:
        return None, f"results/T22/{what} not measured yet ({RUN_HINT})"
    if not counts(eng, source):
        return None, f"{what} measured in {eng.get('source')!r}, only {source!r} counts"
    p = eng.get(part) if part else eng
    if not p:
        return None, f"{what} has no '{part}' ({RUN_HINT})"
    if isinstance(p, dict) and p.get("error"):
        return None, f"{part} failed: {str(p['error'])[:200]}"
    return p, ""


def need_ui(ui):
    if not ui:
        return None, f"results/T22/ui.json not measured yet ({RUN_HINT})"
    if not counts(ui, UI_SOURCE):
        return None, f"ui.json from {ui.get('source')!r}, only {UI_SOURCE!r} (the installed app) counts"
    if ui.get("error"):
        return None, f"page run failed: {str(ui['error'])[:200]}"
    return ui, ""


def _case(root: Path, cid: str):
    try:
        return json.loads((root / "validation" / "cases" / cid / "case.yaml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _rel(a, b) -> float:
    """|a - b| / |b| (NaN when either is not a number; |a| when b is 0)."""
    x, y = _num(a), _num(b)
    if not (math.isfinite(x) and math.isfinite(y)):
        return math.nan
    return abs(x - y) / abs(y) if y != 0.0 else abs(x)


def _in(x, tol: float) -> bool:
    return math.isfinite(x) and x <= tol


# ----------------------------------------------------------------------------- closed forms, recomputed here

def q_ratio(h: float, delta: float) -> float:
    """Mean dynamic pressure over height h of a 1/7-power layer of thickness delta, on the free stream's."""
    if delta <= 0.0:
        return 1.0
    x = h / delta
    return 7.0 / 9.0 * x ** (2.0 / 7.0) if x <= 1.0 else 1.0 - 2.0 / (9.0 * x)


def flutter_speed(G: float, a: float, p: float, aspect: float, taper: float, t_c: float, eps: float) -> float:
    """TN 4197 eq. 16, SI."""
    dn = 24.0 * eps * KAPPA * p / math.pi
    return a * math.sqrt(G / (dn * aspect ** 3 / (t_c ** 3 * (aspect + 2.0)) * (taper + 1.0) / 2.0))


def sp8007(r: float, t: float, E: float, nu: float) -> dict:
    """NASA SP-8007 eqs. 5, 6, 9 and the classical stress of a cylinder in axial compression."""
    phi = math.sqrt(r / t) / 16.0
    cl = E / math.sqrt(3.0 * (1.0 - nu * nu)) * t / r
    ga, gb = 1.0 - 0.901 * (1.0 - math.exp(-phi)), 1.0 - 0.731 * (1.0 - math.exp(-phi))
    return {"gamma_axial": ga, "gamma_bending": gb, "sigma_axial": ga * cl, "sigma_bending": gb * cl}


# ----------------------------------------------------------------------------- engine checks

def a13(eng, root: Path = ROOT):
    p, why = need(eng, "addons")
    if not p:
        return False, why
    case = _case(root, "V-AERO-03") or {}
    items = case.get("items") or []
    rows = {(r.get("kind"), r.get("item")): r for r in p.get("rows") or [] if isinstance(r, dict)}
    probs, worst, kinds = [], 0.0, set()
    tol = min(ADDON_TOL, _num((case.get("tolerance") or {}).get("cw_free_rel")))
    for it in items:
        r = rows.get((it["kind"], it["item"]))
        if not r:
            probs.append(f"{it['item']}: not measured")
            continue
        kinds.add(it["kind"])
        ref = it["c_w"] if "c_w" in it else it["C_w"] * q_ratio(it["h_mm"], it["delta_mm"])
        d = _rel(r.get("c_w"), ref)
        if not _in(d, tol):
            probs.append(f"{it['item']}: c_w {r.get('c_w')} vs {ref:.4f} ({100 * d:.1f} % > {100 * tol:g} %)")
        else:
            worst = max(worst, d)
    if not items or kinds != set(ADDON_KINDS):
        probs.append(f"kinds covered {sorted(kinds)} (all of {list(ADDON_KINDS)})")
    qr = {(r.get("item"), r.get("delta_mm")): r for r in p.get("q_rows") or [] if isinstance(r, dict)}
    for it in case.get("q_ratios") or []:
        r = qr.get((it["item"], it["delta_mm"])) or {}
        d = _rel(r.get("q_ratio"), it["c_w"] / it["C_w"])
        if not _in(d, QRATIO_TOL):
            probs.append(f"{it['item']} at {it['delta_mm']} mm: q ratio {r.get('q_ratio')} vs printed {it['c_w'] / it['C_w']:.3f}")
    rep = p.get("reported") or {}
    if not rep.get("half_bodies") or not math.isfinite(_num((rep.get("windshield") or {}).get("cd_ours"))):
        probs.append("half-bodies or windshield not reported")
    if probs:
        return _fail(probs)
    return True, (f"{len(items)} items of 5 kinds within {100 * tol:g} % (worst {100 * worst:.1f} %); windshield reported: "
                  f"ours {_num(rep['windshield']['cd_ours']):.3f} vs {min(_num(x) for x in rep['windshield']['cd_measured']):.3f}.."
                  f"{max(_num(x) for x in rep['windshield']['cd_measured']):.3f}")


def b13(eng):
    p, why = need(eng, "buildup")
    if not p:
        return False, why
    probs, seen = [], set()
    for r in p.get("rows") or []:
        k = f"{r.get('kind')} power {'on' if r.get('power_on') else 'off'} Mach {r.get('mach')}"
        d = abs(_num(r.get("cd_with")) - _num(r.get("cd_without")) - _num(r.get("cd_row")))
        if not _in(d, BUILDUP_TOL):
            probs.append(f"{k}: with - without - row = {d}")
        if not _num(r.get("cd_row")) > 0:
            probs.append(f"{k}: row {r.get('cd_row')}")
        if not r.get("notes"):
            probs.append(f"{k}: no validity note")
        seen.add((r.get("kind"), bool(r.get("power_on"))))
    missing = {(k, o) for k in ADDON_KINDS for o in (False, True)} - seen
    if missing:
        probs.append(f"not measured: {sorted(missing)}")
    if _rel(p.get("override_row"), p.get("override_given")) != 0.0:
        probs.append(f"override {p.get('override_given')} gives {p.get('override_row')}")
    if probs:
        return _fail(probs)
    return True, f"{len(p['rows'])} builds: each part adds exactly its row, with validity notes; an override is honoured"


def r1(eng, root: Path = ROOT, rows=None):
    p, why = need(eng, "rasaero")
    if not p:
        return False, why
    case = _case(root, "V-AERO-02") or {}
    probs, n = [], 0
    for key, ref, col in (("cd", (case.get("rasaero") or {}).get("cd_power_off"), "rasaero"),
                          ("cp", (case.get("rasaero") or {}).get("cp_percent_length"), "rasaero"),
                          ("tunnel", (case.get("wind_tunnel") or {}).get("cd"), "tunnel")):
        got = {round(_num(r.get("mach")), 4): r for r in p.get(key) or []}
        for m, v in ref or []:
            r = got.get(round(m, 4))
            if not r:
                probs.append(f"{key} at Mach {m}: missing")
            elif _num(r.get(col)) != v:
                probs.append(f"{key} at Mach {m}: reference {r.get(col)} is not the case's {v}")
            elif not math.isfinite(_num(r.get("ours"))):
                probs.append(f"{key} at Mach {m}: no value of ours")
            else:
                n += 1
        if not ref:
            probs.append(f"the case has no {key} table")
    if rows is None:
        from rocketstudio.help import validation
        rows = validation.rows()
    page = [r for r in rows if str(r.get("key") or r.get("id") or "").startswith("V-AERO-02|")]
    if len(page) < n:
        probs.append(f"validation page shows {len(page)} of {n} V-AERO-02 rows")
    if any(r.get("status") in ("pass", "fail") for r in page):
        probs.append("the validation page gives V-AERO-02 a verdict (no threshold is set)")
    if probs:
        return _fail(probs)
    d = [abs(_num(r["ours"]) - _num(r["rasaero"])) for r in p["cd"] if _num(r["mach"]) <= 0.9]
    c = [abs(_num(r["ours"]) - _num(r["rasaero"])) for r in p["cp"] if _num(r["mach"]) <= 0.9]
    return True, (f"{n} points beside RASAero II and the tunnel on the validation page; to Mach 0.9 ours differs by at most "
                  f"{max(d):.3f} in CD and {max(c):.1f} % of the length in CP (reported)")


def l1(eng):
    p, why = need(eng, "loads")
    if not p:
        return False, why
    probs, worst = [], 0.0
    rk = [r for r in p.get("rockets") or [] if isinstance(r, dict)]
    if len(rk) < LOAD_ROCKETS_MIN:
        probs.append(f"{len(rk)} rockets (>= {LOAD_ROCKETS_MIN})")
    for r in rk:
        ins = r.get("instants") or []
        if len(ins) < LOAD_INSTANTS_MIN:
            probs.append(f"{r.get('name')}: {len(ins)} instants (>= {LOAD_INSTANTS_MIN})")
        for i in ins:
            for k in ("shear_residual_rel", "moment_residual_rel", "axial_residual_rel"):
                v = _num(i.get(k))
                if not _in(abs(v), EQUILIBRIUM_TOL):
                    probs.append(f"{r.get('name')} t {i.get('t_s')}: {k} {i.get(k)}")
                else:
                    worst = max(worst, abs(v))
        ms = [_num(i.get("max_moment_N_m")) for i in ins]
        if ms and not _in(_rel(r.get("worst_moment_N_m"), max(ms)), RECOMPUTE_TOL):
            probs.append(f"{r.get('name')}: worst {r.get('worst_moment_N_m')} is not the largest moment {max(ms)}")
    cf = p.get("closed_form") or {}
    for k in ("shear_rel", "moment_rel", "max_moment_rel", "max_moment_x_rel", "axial_rel"):
        if not _in(_num(cf.get(k)), CLOSED_TOL):
            probs.append(f"uniform body: {k} {cf.get(k)} (<= {CLOSED_TOL})")
    if probs:
        return _fail(probs)
    return True, f"{len(rk)} rockets, {sum(len(r['instants']) for r in rk)} instants: worst residual {worst:.1e} (<= {EQUILIBRIUM_TOL:g}); closed forms met"


def l2(eng):
    p, why = need(eng, "stresses")
    if not p:
        return False, why
    probs = []
    rows = p.get("rows") or []
    if not rows:
        probs.append("no section stresses")
    for r in rows:
        ro, ri = _num(r.get("outer_radius_m")), _num(r.get("inner_radius_m"))
        A = math.pi * (ro ** 2 - ri ** 2)
        I = math.pi / 4.0 * (ro ** 4 - ri ** 4)
        P, M = _num(r.get("axial_N")), abs(_num(r.get("moment_N_m")))
        for k, v in (("compression_Pa", P / A + M * ro / I), ("tension_Pa", -P / A + M * ro / I)):
            if not _in(_rel(r.get(k), v), RECOMPUTE_TOL):
                probs.append(f"{r.get('name')}: {k} {r.get(k)} vs {v}")
    for f in p.get("fins") or []:
        if not _in(_rel(f.get("root_moment_N_m"), _num(f.get("force_N")) * _num(f.get("arm_m"))), RECOMPUTE_TOL):
            probs.append(f"fin {f.get('name')}: root moment {f.get('root_moment_N_m')}")
        want = 6.0 * _num(f.get("root_moment_N_m")) / (_num(f.get("root_chord_m")) * _num(f.get("thickness_m")) ** 2)
        if not _in(_rel(f.get("root_stress_Pa"), want), RECOMPUTE_TOL):
            probs.append(f"fin {f.get('name')}: root stress {f.get('root_stress_Pa')} vs {want}")
    if not p.get("fins"):
        probs.append("no fin root loads")
    u = p.get("unknown_material") or {}
    if u.get("margin") is not None or not u.get("message"):
        probs.append(f"a material without data gives margin {u.get('margin')} and message {u.get('message')!r}")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} sections and {len(p['fins'])} fin roots recomputed; a material without data gives no margin and says so"


def f1(eng, root: Path = ROOT):
    p, why = need(eng, "flutter_example")
    if not p:
        return False, why
    case = _case(root, "V-STR-01") or {}
    tol = case.get("tolerance") or {}
    probs, worst = [], 0.0
    got = {round(_num(r.get("thickness_in")), 6): r for r in p.get("rows") or []}
    for ex in case.get("examples") or [{}]:
        r = got.get(round(_num(ex.get("thickness_in")), 6)) or {}
        d = _rel(r.get("flutter_ft_s"), ex.get("flutter_ft_s"))
        if not _in(d, _num(tol.get("flutter_speed_rel"))):
            probs.append(f"t {ex.get('thickness_in')} in: {r.get('flutter_ft_s')} vs {ex.get('flutter_ft_s')} ft/s")
        else:
            worst = max(worst, d)
    inter = p.get("intermediate") or {}
    for k, v in (case.get("printed") or {"case": None}).items():
        d = abs(_num(inter.get(k)) - _num(v)) / 459.67 if k == "temperature_F" else _rel(inter.get(k), v)
        if not _in(d, _num(tol.get("intermediate_rel"))):
            probs.append(f"{k}: {inter.get(k)} vs {v}")
    tn = case.get("tn4197") or {}
    if not _in(_rel(p.get("eq18_constant_psi"), tn.get("eq18_constant_psi")), _num(tol.get("constant_rel"))):
        probs.append(f"eq. 18 constant {p.get('eq18_constant_psi')} vs {tn.get('eq18_constant_psi')} psi")
    if probs:
        return _fail(probs)
    return True, f"three thicknesses within {100 * worst:.2f} % of the printed flutter speeds; intermediate values and eq. 18's constant met"


def f2(eng):
    p, why = need(eng, "flutter_trajectory")
    if not p:
        return False, why
    probs = []
    fins = p.get("fins") or []
    if not fins:
        probs.append("no fin set")
    for f in fins:
        pts = f.get("points") or []
        if len(pts) < FLUTTER_POINTS_MIN:
            probs.append(f"{f.get('name')}: {len(pts)} points (>= {FLUTTER_POINTS_MIN})")
            continue
        ms = []
        for q in pts:
            vf = flutter_speed(_num(f.get("shear_modulus_Pa")), _num(q.get("speed_of_sound_m_s")), _num(q.get("pressure_Pa")),
                               _num(f.get("aspect_ratio")), _num(f.get("taper_ratio")), _num(f.get("thickness_ratio")), _num(f.get("epsilon")))
            if not _in(_rel(q.get("flutter_m_s"), vf), RECOMPUTE_TOL):
                probs.append(f"{f.get('name')} t {q.get('t_s')}: {q.get('flutter_m_s')} vs {vf}")
                break
            v = _num(q.get("airspeed_m_s"))
            if v > 0:
                ms.append(vf / v - 1.0)
        m = _num(f.get("min_margin"))
        if not ms or not _in(abs(m - min(ms)), 1e-6 * max(1.0, abs(min(ms)))):
            probs.append(f"{f.get('name')}: smallest margin {f.get('min_margin')} vs {min(ms) if ms else None}")
        want = "pass" if m >= FLUTTER_POOR else ("warn" if m >= FLUTTER_UNSAFE else "fail")
        if f.get("verdict") != want:
            probs.append(f"{f.get('name')}: verdict {f.get('verdict')} at margin {m:.3f} (want {want})")
    vs = {f.get("verdict") for f in fins}
    if not {"pass", "fail"} <= vs:
        probs.append(f"verdicts seen {sorted(map(str, vs))}: a stiff and a thin fin are needed")
    if probs:
        return _fail(probs)
    return True, f"{len(fins)} fin sets along their trajectories recomputed; verdicts {sorted(vs)}"


def k1(eng):
    p, why = need(eng, "buckling")
    if not p:
        return False, why
    probs = []
    sh = p.get("shell") or []
    if len(sh) < 4:
        probs.append(f"{len(sh)} shell cases (>= 4)")
    for r in sh:
        w = sp8007(_num(r.get("radius_m")), _num(r.get("thickness_m")), _num(r.get("E_Pa")), _num(r.get("poisson")))
        for k, v in w.items():
            if not _in(_rel(r.get(k), v), RECOMPUTE_TOL):
                probs.append(f"r/t {_num(r.get('radius_m')) / _num(r.get('thickness_m')):.0f}: {k} {r.get(k)} vs {v}")
    for r in p.get("euler") or [{}]:
        v = math.pi ** 2 * _num(r.get("E_Pa")) * _num(r.get("I_m4")) / (_num(r.get("k")) * _num(r.get("length_m"))) ** 2
        if not _in(_rel(r.get("load_N"), v), RECOMPUTE_TOL):
            probs.append(f"Euler {r.get('load_N')} vs {v}")
    for r in p.get("interaction") or [{}]:
        v = _num(r.get("axial_N")) / _num(r.get("axial_critical_N")) + _num(r.get("moment_N_m")) / _num(r.get("moment_critical_N_m"))
        if not _in(_rel(r.get("ratio"), v), RECOMPUTE_TOL):
            probs.append(f"{r.get('name')}: interaction {r.get('ratio')} vs {v}")
    js = p.get("joints") or []
    if not js:
        probs.append("no coupler or joint")
    for j in js:
        for k in ("shear_N", "moment_N_m", "axial_N"):
            scale = max(abs(_num(j.get(f"{k}_max"))), 1e-9)
            if not _in(abs(_num(j.get(k)) - _num(j.get(f"{k}_diagram"))) / scale, EQUILIBRIUM_TOL):
                probs.append(f"joint {j.get('name')}: {k} {j.get(k)} vs the diagram's {j.get(k + '_diagram')}")
    if probs:
        return _fail(probs)
    return True, f"{len(sh)} shells and Euler's load recomputed; {len(js)} joints carry the diagrams' loads"


def h1(eng, root: Path = ROOT):
    p, why = need(eng, "heating")
    if not p:
        return False, why
    case = _case(root, "V-AERO-04") or {}
    tol = _num((case.get("tolerance") or {}).get("recovery_factor_rel"))
    idt = _num((case.get("tolerance") or {}).get("identity_rel"))
    got = {(r.get("prandtl"), r.get("N"), r.get("mach")): r.get("r") for r in p.get("table") or []}
    probs, worst, n = [], 0.0, 0
    for row in case.get("table") or []:
        for m, v in zip(case["mach"], row["r"]):
            d = _rel(got.get((row["prandtl"], row["N"], m)), v)
            n += 1
            if not _in(d, tol):
                probs.append(f"Pr {row['prandtl']} N {row['N']} Mach {m}: {got.get((row['prandtl'], row['N'], m))} vs {v}")
            else:
                worst = max(worst, d)
    if n < 48:
        probs.append(f"{n} table values (48)")
    ident = p.get("identities") or {}
    for k, v in (("total_over_static_mach2", 1.8), ("laminar_pr072", 0.72 ** 0.5), ("turbulent_low_pr072", 0.72 ** (1.0 / 3.0))):
        if not _in(_rel(ident.get(k), v), idt):
            probs.append(f"{k}: {ident.get(k)} vs {v}")
    tr = p.get("trajectory") or {}
    t0 = [_num(q.get("T_K")) * (1.0 + 0.2 * _num(q.get("mach")) ** 2) for q in tr.get("points") or []]
    tw = [_num(q.get("T_K")) * (1.0 + 0.2 * _num(q.get("recovery_factor")) * _num(q.get("mach")) ** 2) for q in tr.get("points") or []]
    for k, xs in (("max_total_K", t0), ("max_recovery_K", tw)):
        if len(xs) < FLUTTER_POINTS_MIN or not _in(_rel(tr.get(k), max(xs) if xs else math.nan), RECOMPUTE_TOL):
            probs.append(f"trajectory {k}: {tr.get(k)} vs {max(xs) if xs else None} ({len(xs)} points)")
    if "screening" not in str(p.get("label", "")).lower():
        probs.append("the result does not say 'screening'")
    if probs:
        return _fail(probs)
    return True, f"{n} recovery factors within {100 * worst:.2f} % of TN 2296's table; identities; trajectory maxima recomputed; labelled screening"


def i1(eng):
    p, why = need(eng, "imports")
    if not p:
        return False, why
    probs = []
    for eng_name in ("3dof", "6dof"):
        r = (p.get("round_trip") or {}).get(eng_name) or {}
        for k in ("apogee_m", "max_speed_m_s"):
            if not _in(_rel(r.get(f"{k}_imported"), r.get(f"{k}_builtin")), IMPORT_TOL):
                probs.append(f"{eng_name}: {k} {r.get(k + '_imported')} imported vs {r.get(k + '_builtin')} built-in")
        c = (p.get("cd_up_20") or {}).get(eng_name) or {}
        if not _num(c.get("apogee_m")) < _num(c.get("apogee_builtin_m")):
            probs.append(f"{eng_name}: CD +20 % gives apogee {c.get('apogee_m')} vs {c.get('apogee_builtin_m')}")
    s = p.get("cna_down_20") or {}
    if not _num(s.get("min_margin_cal")) < _num(s.get("min_margin_builtin_cal")):
        probs.append(f"CN_alpha -20 % gives a smallest margin of {s.get('min_margin_cal')} vs {s.get('min_margin_builtin_cal')} cal")
    for k in ("per_curve_choice", "default_builtin", "source_named_in_flight", "rasaero_headers_read", "plain_headers_read", "percent_or_cp_read"):
        if p.get(k) is not True:
            probs.append(f"{k}: {p.get(k)}")
    errs = p.get("errors") or {}
    for code in IMPORT_ERRORS:
        if errs.get(code) != code:
            probs.append(f"malformed file for {code} gives {errs.get(code)}")
    if probs:
        return _fail(probs)
    return True, f"our table imported flies the same flight in both engines; each curve's source its own; {len(IMPORT_ERRORS)} malformed files refused by name"


def a9(eng):
    p, why = need(eng, "high_alpha")
    if not p:
        return False, why
    probs = []
    for r in p.get("body") or [{}]:
        a = math.radians(_num(r.get("alpha_deg")))
        v = _num(r.get("base_area_ratio")) * math.sin(2 * a) * math.cos(a / 2) + _num(r.get("eta_cdn")) * _num(r.get("planform_ratio")) * math.sin(a) ** 2
        if not _in(abs(_num(r.get("cn")) - v), RECOMPUTE_TOL * max(1.0, abs(v))):
            probs.append(f"alpha {r.get('alpha_deg')}: body CN {r.get('cn')} vs {v}")
    s = p.get("small") or {}
    if _num(s.get("alpha_deg")) != ALPHA_SMALL_DEG or not _in(abs(_num(s.get("cp_x_m")) - _num(s.get("cp_linear_m"))) / _num(s.get("length_m")), CP_SMALL_TOL):
        probs.append(f"CP at {s.get('alpha_deg')} deg {s.get('cp_x_m')} vs linear {s.get('cp_linear_m')} m")
    al = [_num(x) for x in p.get("alpha_deg") or []]
    if not al or al[0] != 0.0 or max(al) < ALPHA_MAX_MIN or len(p.get("cp_x_m") or []) != len(al) or len(p.get("cn") or []) != len(al):
        probs.append(f"CP and CN against alpha: {len(al)} angles to {max(al) if al else None} deg")
    elif any(not math.isfinite(_num(x)) for x in list(p["cp_x_m"]) + list(p["cn"])):
        probs.append("CP or CN against alpha holds a value that is not a number")
    if probs:
        return _fail(probs)
    return True, f"Jorgensen's normal force recomputed at {len(p['body'])} angles; CP joins the linear one at small angles; curves to {max(al):g} deg"


def a10(eng):
    p, why = need(eng, "misalignment")
    if not p:
        return False, why
    probs = []
    if _num(p.get("angle_deg")) != ROLL_ANGLE_DEG:
        probs.append(f"angle {p.get('angle_deg')} (want {ROLL_ANGLE_DEG})")
    for r in p.get("rows") or [{}]:
        if not (_num(r.get("roll_rate_rad_s")) > 0 and _in(_rel(r.get("roll_rate_rad_s"), r.get("roll_model_rad_s")), ROLL_TOL)):
            probs.append(f"speed {r.get('speed_m_s')}: {r.get('roll_rate_rad_s')} vs the roll model's {r.get('roll_model_rad_s')} rad/s")
        if not _in(_rel(r.get("half_angle_rad_s"), 0.5 * _num(r.get("roll_rate_rad_s"))), 1e-3):
            probs.append(f"speed {r.get('speed_m_s')}: half the angle gives {r.get('half_angle_rad_s')}")
    if _num(p.get("zero_angle_rad_s")) != 0.0:
        probs.append(f"no misalignment gives {p.get('zero_angle_rad_s')} rad/s")
    if p.get("resonance_judged") is not True:
        probs.append("roll-pitch resonance not judged with the misalignment's roll rate")
    if probs:
        return _fail(probs)
    return True, f"{len(p['rows'])} speeds: the roll rate of {ROLL_ANGLE_DEG} deg equals the roll model's; proportional; zero for none"


def a11(eng):
    p, why = need(eng, "weathercock")
    if not p:
        return False, why
    probs, n = [], 0
    for r in p.get("rows") or [{}]:
        w, v = _num(r.get("wind_m_s")), _num(r.get("speed_m_s"))
        d = abs(math.radians(_num(r.get("angle_deg"))) - math.atan2(w, v))
        n += 1
        if not _in(d, WEATHERCOCK_TOL):
            probs.append(f"wind {w}, speed {v}: {r.get('angle_deg')} deg")
    if n < 20:
        probs.append(f"{n} grid points (>= 20)")
    if probs:
        return _fail(probs)
    return True, f"{n} points: the angle is atan(wind / speed)"


def d1(eng):
    p, why = need(eng, "old_projects")
    if not p:
        return False, why
    probs = []
    ps = [x for x in p.get("projects") or [] if isinstance(x, dict)]
    if len(ps) < OLD_PROJECTS_MIN:
        probs.append(f"{len(ps)} projects (>= {OLD_PROJECTS_MIN})")
    if not str(p.get("base_commit") or "").strip():
        probs.append("the commit compared with is not recorded")
    if not {"3dof", "6dof"} <= {x.get("engine") for x in ps}:
        probs.append("3-DOF and 6-DOF are both needed")
    for x in ps:
        for k in ("aero", "design", "flight"):
            b, n = (x.get("base") or {}).get(k), (x.get("now") or {}).get(k)
            if not b or b != n or str(b).startswith("error"):
                probs.append(f"{x.get('name')} ({x.get('engine')}): {k} {str(n)[:12]} vs before {str(b)[:12]}")
    if probs:
        return _fail(probs)
    return True, f"{len(ps)} projects: aerodynamics, mass and flight as before T22, bit for bit"


def m1(eng):
    p, why = need(eng, "module")
    if not p:
        return False, why
    keys = ("structures_solves", "structures_after_flight", "stale_on_design_change", "worst_instant_in_result", "flutter_in_result",
            "buckling_in_result", "heating_in_result", "import_one_undo", "source_one_undo", "undo_restores", "addon_one_undo",
            "addon_mass_counted", "addon_survives_save_and_open")
    bad = [k for k in keys if p.get(k) is not True]
    if bad:
        return False, f"not shown: {', '.join(bad)}"
    return True, "structures solves after the flight and goes stale with the design; import, source and add-on are one undo step each"


# ----------------------------------------------------------------------------- page run

def p1(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    probs = []
    cov = u.get("ids") or {}
    for i in T22_IDS:
        a = cov.get(i) or []
        if not a:
            probs.append(f"{i}: no assertion")
        elif any(x.get("ok") is not True for x in a):
            probs.append(f"{i}: {sum(1 for x in a if x.get('ok') is not True)} failed")
    feat = u.get("features") or {}
    for f in UI_FEATURES:
        if feat.get(f) is not True:
            probs.append(f"feature {f}: {feat.get(f)}")
    if u.get("console_errors") != 0:
        probs.append(f"{u.get('console_errors')} console errors")
    if u.get("external_requests") != 0:
        probs.append(f"{u.get('external_requests')} external requests")
    if probs:
        return _fail(probs)
    return True, f"{len(T22_IDS)} IDs and {len(UI_FEATURES)} features asserted, none failed; 0 console errors, 0 external requests"


def p2(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    sw = u.get("page_switch") or {}
    probs, worst = [], 0.0
    for key in NEW_TABS:
        r = sw.get(key) or {}
        first, rest = _num(r.get("first_ms")), [_num(x) for x in r.get("later_ms") or []]
        if not (math.isfinite(first) and first < PAGE_SWITCH_MS):
            probs.append(f"{key}: first visit {r.get('first_ms')} ms (< {PAGE_SWITCH_MS:g})")
        if len(rest) < LATER_VISITS_MIN:
            probs.append(f"{key}: {len(rest)} later visits (>= {LATER_VISITS_MIN})")
        elif not all(math.isfinite(x) and x < PAGE_SWITCH_MS for x in rest):
            probs.append(f"{key}: later worst {max(rest):.1f} ms (< {PAGE_SWITCH_MS:g})")
        else:
            worst = max(worst, first, *rest)
    if probs:
        return _fail(probs)
    return True, f"{len(NEW_TABS)} tabs, first and {LATER_VISITS_MIN}+ later visits: worst {worst:.1f} ms (< {PAGE_SWITCH_MS:g})"


def p3(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    probs = []
    c = u.get("contrast") or {}
    for th in THEMES:
        t = c.get(th) or {}
        n = int(_num(t.get("samples")) if math.isfinite(_num(t.get("samples"))) else 0)
        if n < CONTRAST_SAMPLES_MIN:
            probs.append(f"{th}: {n} samples (>= {CONTRAST_SAMPLES_MIN})")
        if not (_num(t.get("worst_text")) >= TEXT_CONTRAST):
            probs.append(f"{th}: text {t.get('worst_text')} ({t.get('worst_text_where')}) (>= {TEXT_CONTRAST})")
        if not (_num(t.get("worst_line")) >= LINE_CONTRAST):
            probs.append(f"{th}: lines {t.get('worst_line')} ({t.get('worst_line_where')}) (>= {LINE_CONTRAST})")
        missing = set(NEW_TABS) - set(t.get("tabs") or [])
        if missing:
            probs.append(f"{th}: not sampled on {sorted(missing)}")
    if probs:
        return _fail(probs)
    return True, f"{len(THEMES)} themes on every new tab: text >= {TEXT_CONTRAST}, lines >= {LINE_CONTRAST}"


def p4(ui):
    u, why = need_ui(ui)
    if not u:
        return False, why
    k = u.get("keyboard") or {}
    probs = []
    for key, r in (k.get("tabs") or {}).items():
        if not (int(_num(r.get("reached"))) == int(_num(r.get("focusable"))) and int(_num(r.get("focusable"))) > 0):
            probs.append(f"{key}: {r.get('reached')} of {r.get('focusable')} controls reached by Tab")
    missing = set(NEW_TABS) - set((k.get("tabs") or {}).keys())
    if missing:
        probs.append(f"not walked: {sorted(missing)}")
    if k.get("instant_picker_keyboard") is not True:
        probs.append("the worst-instant picker does not move from the keyboard")
    if probs:
        return _fail(probs)
    return True, f"{len(k.get('tabs') or {})} tabs: every control reached by Tab; the instant picker moves from the keyboard"


# ----------------------------------------------------------------------------- repository checks

def x1(root: Path = ROOT):
    probs = []
    for cid in CASES:
        d = root / "validation" / "cases" / cid
        if not (d / "case.yaml").is_file() or not (d / "source.md").is_file():
            probs.append(f"{cid}: case.yaml or source.md missing")
            continue
        case = _case(root, cid)
        if case is None:
            probs.append(f"{cid}: case.yaml is not JSON (JSON is YAML 1.2)")
            continue
        src = (d / "source.md").read_text(encoding="utf-8")
        if not case.get("tolerance"):
            probs.append(f"{cid}: no tolerance in case.yaml")
        for k in ("Citation:", "Table or figure:", "How the numbers were read:"):
            if k not in src:
                probs.append(f"{cid}: source.md has no '{k}' line")
        if case.get("reference_status") == "digitised" and ("Digitisation method:" not in src or "Read error:" not in src):
            probs.append(f"{cid}: digitised figure without its method and read error")
        for f in d.iterdir():
            if f.name not in ("case.yaml", "source.md"):
                probs.append(f"{cid}: file {f.name} (only our own case.yaml and source.md belong here)")
    for base in ("tools/t22", "data/structures", "examples"):
        b = root / base
        for f in (b.rglob("*") if b.is_dir() else []):
            if f.is_file() and f.suffix.lower() in THIRD_PARTY_SUFFIXES:
                probs.append(f"{base}: third-party file type {f.name}")
    if probs:
        return _fail(probs)
    return True, f"{len(CASES)} cases: citation, table or figure, reading method; our transcription only"


def x2(root: Path = ROOT):
    p = root / "data" / "structures" / "materials.json"
    if not p.is_file():
        return False, "data/structures/materials.json missing"
    doc = json.loads(p.read_text(encoding="utf-8"))
    src, probs, n, empty = doc.get("sources") or {}, [], 0, 0
    props = ("E_Pa", "G_Pa", "poisson", "tension_Pa", "compression_Pa", "shear_Pa", "service_K")
    for m in doc.get("materials") or []:
        for k in props:
            e = m.get(k)
            if e is None:
                empty += 1
                continue
            n += 1
            if not (isinstance(e, dict) and _num(e.get("value")) > 0 and e.get("source") in src):
                probs.append(f"{m.get('name')}: {k} {e} has no value or no listed source")
    for k, s in src.items():
        if not (str(s.get("citation") or "").strip() and str(s.get("where") or "").strip()):
            probs.append(f"source {k}: no citation or place")
    if n < 20:
        probs.append(f"{n} sourced values (>= 20)")
    if probs:
        return _fail(probs)
    return True, f"{n} values, each with its source; {empty} left empty"


def n1(root: Path = ROOT):
    import ast
    files = sorted((root / "engine" / "rocketstudio" / "structures").glob("*.py"))
    files += [root / "engine" / "rocketstudio" / "aero" / f"{f}.py" for f in ("addons", "imported", "extensions")]
    files += [root / "engine" / "rocketstudio" / "api" / "t22.py"] + sorted((root / "tools" / "t22").glob("*.py"))
    probs, n = [], 0
    for f in files:
        if not f.is_file():
            probs.append(f"{f.relative_to(root).as_posix()} missing")
            continue
        n += 1
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = [node.module]
            probs += [f"{f.relative_to(root).as_posix()} imports {nm}" for nm in names
                      if any(nm == m or nm.startswith(m + ".") for m in NET_MODULES)]
    if n < 9:
        probs.append(f"{n} files (>= 9)")
    if probs:
        return _fail(probs)
    return True, f"{n} files (structures package, aero add-ons, import and extensions, api/t22.py, tools/t22): no network module imported"


def q2(root: Path = ROOT):
    probs = []
    t6 = (root / "tools" / "run_T6.ps1").read_text(encoding="utf-8")
    m = re.search(r"function Stage-T2Measure \{(.*?)\n\}\n", t6, re.S)
    body = m.group(1) if m else ""
    if not re.search(r"Get-NetAdapter -Physical[^\n]*Status -in @\('Up', 'Disconnected'\)", body):
        probs.append("run_T6.ps1 t2measure no longer switches off every enabled physical adapter (Up or Disconnected)")
    if not re.search(r"if \(\$left -gt 0\)\s*\{.{0,400}?Fail", body, re.S):
        probs.append("run_T6.ps1 t2measure does not stop when a default route is left")
    p22 = root / "tools" / "run_T22.ps1"
    t22 = p22.read_text(encoding="utf-8") if p22.is_file() else ""
    if not t22:
        probs.append("tools/run_T22.ps1 missing")
    km = re.search(r"\$KnownFailures\s*=\s*@\{([^}]*)\}", t22)
    pairs = dict(re.findall(r"'(verify_T\d+)'\s*=\s*@\(([^)]*)\)", km.group(1))) if km else {}
    got = {k: sorted(re.findall(r"'(\w+)'", v)) for k, v in pairs.items()}
    if got != KNOWN_FAILURES:
        probs.append(f"run_T22.ps1 known failures {got} (must be exactly {KNOWN_FAILURES})")
    if "known_failures.json" not in t22:
        probs.append("run_T22.ps1 does not write logs/known_failures.json")
    env = re.search(r"function Stage-Env \{(.*?)\n\}\n", t22, re.S)
    if not env or not re.search(r"run_T2\.ps1'\s*@\('-Stage',\s*'venv'\)", env.group(1)):
        probs.append("run_T22.ps1's env stage does not refresh the build venv (run_T2 -Stage venv)")
    if "$env:ROCKETSTUDIO_TC_BUNDLE = 'required'" not in t22 or "'tcbundle'  = { Stage-TcBundle }" not in t22:
        probs.append("run_T22.ps1 can build an installer without T18's ThrustCurve.org snapshot (tcbundle stage, ROCKETSTUDIO_TC_BUNDLE)")
    for v in ("'verify_T21'", "'verify_T22'", "'verify_all'"):
        if v not in t22:
            probs.append(f"run_T22.ps1's verify stage does not run {v}")
    plan = (root / "PLAN.md").read_text(encoding="utf-8")
    for row in PLAN_ROWS:
        line = next((ln for ln in plan.splitlines() if ln.startswith("| " + row)), "")
        if "frozen at T22" not in line or "proposed" in line:
            probs.append(f"PLAN row '{row}' is not frozen at T22")
    spec = root / "app" / "sidecar" / "rocketstudio-sidecar.spec"
    st = spec.read_text(encoding="utf-8") if spec.is_file() else ""
    if "structures" not in st:
        probs.append("the sidecar spec does not ship data/structures")
    if any(c in st for c in CASES):
        probs.append("the sidecar spec ships a validation case file (only the app's own data ships)")
    try:
        app = json.loads((root / "shared" / "constants.json").read_text(encoding="utf-8")).get("APP_NAME")
    except (OSError, ValueError):
        app = None
    out = root / "results" / "T22"
    if app and out.is_dir():
        for f in out.rglob("*"):
            if f.is_file() and f.suffix.lower() in (".json", ".md", ".txt", ".csv", ".jsonl"):          # raw .log files aside (Tauri's names the installer), as verify_T0 C4
                if app in f.read_text(encoding="utf-8", errors="replace"):
                    probs.append(f"APP_NAME in {f.relative_to(root).as_posix()} (verify_T0 C4)")
    if probs:
        return _fail(probs)
    return True, ("run_T22 accepts only FR-T15-01, FR-T17-01, FR-T19-02 and FR-T20-01 and ships the ThrustCurve.org snapshot; build venv "
                  "refreshed; t2measure fix kept; APP_NAME not in results/T22 (raw .log files aside); PLAN's T22 rows frozen; data/structures shipped")


def _pytest(files: list[str], tag: str):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "engine"))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *files],
                       capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / f"pytest_{tag}.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    tail = (p.stdout.strip().splitlines() or ["(no output)"])[-1]
    return p.returncode, tail


def u1():
    unit = ROOT / "engine" / "tests" / "unit"
    tests = sorted(str(p) for p in unit.glob("test_t22_*.py"))
    if len(tests) < 3:
        return False, f"only {len(tests)} T22 test files"
    code, tail = _pytest(tests + [str(ROOT / "tools" / "t22" / "test_verify_T22.py")], "t22")
    ok = code == 0 and "skipped" not in tail and "error" not in tail and "failed" not in tail and "passed" in tail
    return ok, tail


def t1(eng, ui):
    probs = []
    for name, doc, src in (("engine.json", eng, SOURCE), ("ui.json", ui, UI_SOURCE)):
        if not doc:
            probs.append(f"{name} not measured")
        elif not counts(doc, src):
            probs.append(f"{name} from {doc.get('source')!r} (only {src!r} counts)")
    if probs:
        return _fail(probs)
    return True, f"engine.json from {eng['source']}, ui.json from the installed app ({ui['source']})"


def h2(m):
    from run_T22 import code_hash
    if not m:
        return False, f"results/T22/metrics.json missing ({RUN_HINT})"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, (f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})"))


def checks(eng, ui, m):
    return [
        ("A13 add-on drag vs NACA TM 1299 (AER-13, V-AERO-03)", lambda: a13(eng)),
        ("B13 add-on parts in the drag build-up (AER-13)", lambda: b13(eng)),
        ("R1 RASAero II's published case beside ours (V-AERO-02)", lambda: r1(eng)),
        ("L1 load diagrams in equilibrium; closed forms (STR-01)", lambda: l1(eng)),
        ("L2 stresses and fin root loads (STR-01)", lambda: l2(eng)),
        ("F1 flutter worked example (STR-02, V-STR-01)", lambda: f1(eng)),
        ("F2 flutter along the trajectory (STR-02)", lambda: f2(eng)),
        ("K1 buckling, couplers and joints (STR-10)", lambda: k1(eng)),
        ("H1 recovery temperature and heating (AER-12, V-AERO-04)", lambda: h1(eng)),
        ("I1 imported tables and the flight's source (AER-04)", lambda: i1(eng)),
        ("A9 body lift at higher angle of attack (AER-09)", lambda: a9(eng)),
        ("A10 fin misalignment roll (AER-10)", lambda: a10(eng)),
        ("A11 weathercocking (AER-11)", lambda: a11(eng)),
        ("D1 old projects as before T22, bit for bit", lambda: d1(eng)),
        ("M1 module and API", lambda: m1(eng)),
        ("P1 page run: T22 IDs and features, 0 console errors", lambda: p1(ui)),
        ("P2 page switch < 150 ms on every new tab", lambda: p2(ui)),
        ("P3 contrast in four themes", lambda: p3(ui)),
        ("P4 keyboard reachable", lambda: p4(ui)),
        ("X1 validation cases", x1),
        ("X2 material data sourced", x2),
        ("N1 no network module in the T22 code", n1),
        ("Q2 carry-overs: known failures, build venv, t2measure, APP_NAME, frozen rows", q2),
        ("U1 T22 unit tests", u1),
        ("T1 only laptop measurements count", lambda: t1(eng, ui)),
        ("H2 results current", lambda: h2(m)),
    ]


def main() -> int:
    eng, ui, m = load("engine.json"), load("ui.json"), load("metrics.json")
    ok_all = True
    for label, fn in checks(eng, ui, m):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        ok_all &= bool(ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T22: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
