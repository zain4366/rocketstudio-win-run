"""verify_T12: Aerodynamics (PLAN 11.0 rule 4; T12 "Checks first"; AER-01, AER-02, AER-03, AER-05, AER-06,
AER-07, AER-08, UX-AE1..AE3, CERT-05 (CP and margin part); PLAN 8.6, 8.7, 8.13).

Run with the engine venv's Python (tools/verify_T12.ps1). Reads what tools/run_T12.py measured (results/T12:
engine.json, cert05.json, or_aero_reference.json, ui/e2e.json; source "laptop"), OpenRocket's CP reference
from T11 (results/T11/or_reference.json, source "laptop"), T3's re-run of its 10-rocket set with the 3-DOF
pitch term (results/T3/metrics.json), and runs the code checks and unit tests itself. Cloud dry runs carry
other source names and never count. Thresholds are PLAN's, written here before the first measured run, and
never loosened.
Results of the same measurements from a named run on GitHub's Windows machines count too, under their own labels (owner's decision
2026-12-24, ADR-020 decision 20; tools/measured_on.py). No limit changed.

Validation (T12 prompt "Checks first", PLAN 8.6)
  B1  Barrowman worked example: the TIR-33 examples in validation/cases/V-AERO-01 (source.md cites the
      report and its pages): our CP within 0.5 % of the rocket length of the printed CP, every example
  C1  CERT-05 CP and margin (PLAN 8.6): every OpenRocket 24.12 example and every one of its flight
      configurations: CP within 1 % of the rocket length and launch stability margin within 0.1 cal of
      OpenRocket's (Mach 0.3, alpha 0); a miss passes only with an entry in docs/cert05_explanations.json
      naming the file, the quantity ("cp" or "margin") and a cause
  D1  Cd at Mach 0.3 vs OpenRocket (T12 prompt): total zero-alpha drag coefficient within 10 % of
      OpenRocket's, every example and configuration (explained misses as C1, quantity "cd")
  R1  OpenRocket aero reference provenance: results/T12/or_aero_reference.json from source "laptop",
      OpenRocket 24.12, every example in the program (>= 17), 0 errors, Cd vs Mach total and per
      component (friction, pressure, base) on a grid that includes Mach 0.3, the same example files as
      T11's reference (SHA-256), built from the current tools/or_aero_reference source
  E1  transonic values carry ESTIMATE (T12 prompt, PLAN 8.6, 8.13): every CP, CN_alpha and Cd result at
      0.8 <= Mach <= 1.2 (and supersonic) is badged ESTIMATE; subsonic with alpha <= 10 deg and L/D >= 6
      VERIFIED; outside that OUTSIDE VALIDATED RANGE
Methods (closed forms, Niskanen 2013)
  K1  compressibility (AER-01, AER-02): subsonic fin CN_alpha equals eq. 3.40 with beta = sqrt(1 - M^2)
      (<= 1e-9 relative, Mach 0.05..0.9); supersonic equals Barrowman's FIN for a flat fin (Mach 1.5..3; until
      2026-12-23 this compared with Niskanen's eq. 3.49, which counts one side of the fin: FR-T12-01, same limit);
      CN_alpha, CP and every drag component continuous over Mach 0.01..3 (no step > 2 % between samples 0.001 apart)
  K2  supersonic fin lift against independent references (V-AERO-05, FR-T12-01): a wind-tunnel wing at Mach 1.53
      (NACA RM A8E05) within 5 %, the exact flat plate (shock and expansion, 2 and 5 deg) within 1 %, closed forms of
      linear theory within 1e-4, linear theory of four swept fins within 10 % from Mach 2 (Mach 1.5 reported)
  F1  drag build-up (AER-02, AER-07): skin friction (eqs. 3.78-3.85, roughness from data/aero/roughness.json,
      Table 3.2 cited), nose and transition pressure (3.86-3.88, B.1-B.9), fins (3.89-3.93), base power-off
      and power-on (3.94; motor area removed while thrusting, p. 50-51: base equal to the motor gives 0),
      launch lugs and rail buttons (3.95-3.96): each vs its closed form <= 1e-9 relative; power-on <= power-off
  L1  roll forcing and damping (AER-03): eqs. 3.66, 3.69-3.71 and 3.73 for trapezoidal and elliptical fins
      vs the strip sums (<= 1e-4 relative)
  Y1  pitch damping and dynamic stability (AER-03, AER-08): Niskanen eqs. 3.58-3.60; corrective and damping
      moment coefficients, natural frequency and damping ratio vs closed form (<= 1e-9) for a constructed
      case; a roll-pitch resonance warning when the roll rate crosses the pitch natural frequency, none when
      it does not
  S1  stability through the burn and at the wind-induced angle (AER-05): margin at t = 0 and at burnout equal
      the launch and burnout margins (<= 1e-9 cal); alpha_wind = atan(w / v) (<= 1e-12); CN_alpha and CP at
      that alpha include body lift
  W1  validity warnings (AER-06, AER-01): alpha > 10 deg, L/D < 6, transonic, supersonic, more than one fin
      set ("approximate"), tube fins each warned by name; a clean slender subsonic one-fin-set rocket at
      alpha 2 deg warns nothing
  V1  sweep tool (AER-03): any coefficient vs Mach, alpha or roll rate; CSV with units in the header that
      reads back to the same numbers
Flight (T12 prompt, from T3; PLAN 8.7)
  G1  own 3-DOF with the pitch (weathercocking) term from CN_alpha and the static margin: T3's 10-rocket set
      re-run (results/T3/metrics.json current): every row flown with the pitch term, worst |apogee error| vs
      RocketPy <= 3.07 % (T3's worst, not to grow), our static margin vs RocketPy's <= 0.1 cal on every
      rocket; no wind and a vertical rail give the same apogee as the T3 gravity turn (<= 1e-6)
UI (UX-AE1..AE3)
  U1  Aerodynamics page run in the installed app (source "webview2"): AE1 component table at a chosen Mach / alpha / roll rate
      with sliders, AE2 sweep with CSV export and "source used by flight", AE3 drag breakdown chart; badges
      shown; 0 console errors; screenshots
Code
  X1  GPL separation (PLAN 3 F3, 4.1): engine and app never name OpenRocket's classes or the reference tools;
      tools/or_aero_reference sources carry their GPL-3.0-or-later header; no example .ork in the repository
  T2  T12 unit tests (test_aero_*.py, tools/t12/test_verify_T12.py): 0 failed, 0 skipped
  H1  results current: results/T12/metrics.json code hash equals the hash of the code now

Prints one line per check and "verify_T12: PASS" only if all pass.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T12"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

from measured_on import counts  # noqa: E402

# ---- thresholds (T12 prompt, PLAN 8.6, 8.7; never loosened, PLAN 11.0 rule 4)
TIR33_TOL = 0.005               # PLAN 8.6: Barrowman textbook example CP <= 0.5 % of length
TIR33_MIN = 3                   # examples (configurations) from TIR-33 in V-AERO-01
CP_TOL = 0.01                   # PLAN 8.6 CERT-05: CP <= 1 % of length
MARGIN_TOL = 0.1                # PLAN 8.6 CERT-05: margin <= 0.1 cal
CD_TOL = 0.10                   # T12 prompt: Cd at M 0.3 vs OpenRocket <= 10 %
CD_MACH = 0.3
EXAMPLES_MIN = 17
OR_VERSION = "24.12"
EXPLAIN_CAUSES = ("method", "reference", "unsupported")
EXPLAIN_QTY = ("cp", "margin", "cd")
TRANSONIC = (0.8, 1.2)          # PLAN 8.6
CLOSED_TOL = 1e-9
STRIP_TOL = 1e-4
FIN_LIFT_TOL = {"wind_tunnel": 0.05, "shock_expansion": 0.01, "exact_linear": 1e-4, "swept_linear": 0.10}   # V-AERO-05
FIN_LIFT_MIN = {"wind_tunnel": 1, "shock_expansion": 6, "exact_linear": 12, "swept_linear": 12}               # judged rows
STEP_TOL = 0.02                 # continuity: no step > 2 % between Mach samples 0.001 apart
SET_WORST = 0.0307              # T3: worst +3.07 % (Sport-102, wind); must not grow
SM_TOL = 0.1                    # PLAN 8.7: static margin ours vs RocketPy <= 0.1 cal
SET_SIZE = 10
NOWIND_TOL = 1e-6
DRAG_PIECES = ("friction_turbulent", "friction_rough", "friction_lowre", "compress_sub", "compress_sup_turb",
               "compress_sup_rough", "nose_pressure_sub", "nose_pressure_cone_sup", "nose_pressure_ogive",
               "nose_pressure_haack", "boattail", "shoulder", "fin_le_rounded", "fin_le_square", "fin_te", "base_off",
               "base_on", "base_on_full", "lug", "rail_button", "stagnation", "body_friction_total")
ROLL_CASES = ("forcing_trapezoid", "damping_trapezoid", "damping_elliptical", "equilibrium_trapezoid",
              "forcing_elliptical")
DYN_KEYS = ("c1_corrective", "c2_damping", "natural_frequency", "damping_ratio", "pitch_damping_body",
            "pitch_damping_fins")
WARN_NAMES = ("ALPHA_ABOVE_10", "NOT_SLENDER", "ESTIMATE_TRANSONIC", "ESTIMATE_SUPERSONIC", "MULTIPLE_FIN_SETS",
              "TUBE_FIN_ESTIMATE")
SWEEP_VARS = ("mach", "alpha", "roll_rate")
UX_IDS = ("UX-AE1", "UX-AE2", "UX-AE3")
SHOTS_MIN = 3
SOURCE = "laptop"
UI_SOURCE = "webview2"          # the page run in the installed app over CDP (tools/t6/launch_T6.ps1), as T9 and T10
RUN_HINT = "laptop: tools\\run_T12.ps1 -Stage all"
EXPLAIN_FILE = ROOT / "docs" / "cert05_explanations.json"
CASE_DIR = ROOT / "validation" / "cases" / "V-AERO-01"
TOOLS = ("or_reference", "or_aero_reference")


def load(rel: str, base: Path = OUT):
    p = base / rel
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None


def need(d, what: str, source: str = SOURCE):
    if not d:
        return False, f"{what} not measured yet ({RUN_HINT})"
    if not counts(d, source):
        return False, f"{what} measured in {d.get('source')!r}, needs {source!r}"
    return True, ""


def _num(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return math.nan


def _le(x, tol: float) -> bool:
    v = _num(x)
    return math.isfinite(v) and abs(v) <= tol


def _fail(probs: list[str], n: int = 4):
    return False, "; ".join(probs[:n]) + (f" (+{len(probs) - n} more)" if len(probs) > n else "")


# ----------------------------------------------------------------------------- validation

def b1(eng, case_dir: Path = CASE_DIR):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    probs = []
    src = case_dir / "source.md"
    if not src.is_file():
        probs.append("validation/cases/V-AERO-01/source.md missing")
    else:
        t = src.read_text(encoding="utf-8")
        if "TIR-33" not in t or not re.search(r"\bpp?\. ?\d+", t):
            probs.append("source.md must cite TIR-33 and its pages")
    rows = (eng.get("barrowman_example") or {}).get("rows") or []
    if len(rows) < TIR33_MIN:
        probs.append(f"{len(rows)} TIR-33 examples (>= {TIR33_MIN})")
    worst = 0.0
    for r in rows:
        e = _num(r.get("err_rel_length"))
        if not (math.isfinite(e) and abs(e) <= TIR33_TOL):
            probs.append(f"{r.get('example')}: CP {r.get('ours_cp')} vs printed {r.get('printed_cp')} ({e * 100:+.3f} % of length)")
        elif not str(r.get("page", "")).strip():
            probs.append(f"{r.get('example')}: no page")
        else:
            worst = max(worst, abs(e))
    if probs:
        return _fail(probs)
    return True, (f"{len(rows)} TIR-33 examples ({', '.join(str(r.get('example')) for r in rows)}): worst {worst * 100:.3f} % "
                  f"of length vs 0.5 %")


def explanations(path: Path = EXPLAIN_FILE) -> dict:
    if not path.is_file():
        return {}
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return {}
    out = {}
    for e in d.get("entries", []):
        if isinstance(e, dict) and e.get("cause") in EXPLAIN_CAUSES and len(str(e.get("why", ""))) >= 20:
            out[(e.get("file"), e.get("quantity"))] = e
    return out


def _ref_configs(ref) -> dict:
    out = {}
    for f in (ref or {}).get("files", []):
        for c in f.get("configs", []):
            if (c.get("cp") or {}).get("x_m") is not None:
                out[(f.get("file"), c.get("id"))] = c
    return out


def c1(cert, ref, expl: dict | None = None):
    ok, msg = need(cert, "cert05.json")
    if not ok:
        return ok, msg
    ok, msg = need(ref, "results/T11/or_reference.json")
    if not ok:
        return ok, msg
    expl = explanations() if expl is None else expl
    want = _ref_configs(ref)
    rows = {(r.get("file"), r.get("config")): r for r in cert.get("rows") or []}
    files = {f.get("file") for f in ref.get("files", [])}
    probs, missed, explained = [], [], []
    if len(files) < EXAMPLES_MIN:
        probs.append(f"{len(files)} examples in the reference (>= {EXAMPLES_MIN})")
    missing = [k for k in want if k not in rows]
    if missing:
        probs.append(f"{len(missing)} configurations not compared, e.g. {missing[0]}")
    wc = wm = 0.0
    for k, r in rows.items():
        if r.get("error"):
            probs.append(f"{k[0]}: {r['error']}")
            continue
        cp, mg = _num(r.get("cp_rel_length")), _num(r.get("margin_diff_cal"))
        for qty, v, tol in (("cp", cp, CP_TOL), ("margin", mg, MARGIN_TOL)):
            if not math.isfinite(v):
                probs.append(f"{k[0]} {k[1]} {qty} not computed")
            elif abs(v) > tol:
                (explained if (k[0], qty) in expl else missed).append(f"{k[0]} [{k[1]}] {qty} {v:+.4f}")
            elif qty == "cp":
                wc = max(wc, abs(v))
            else:
                wm = max(wm, abs(v))
    probs += [f"unexplained miss: {x}" for x in missed]
    if probs:
        return _fail(probs, 5)
    tail = f"; {len(explained)} explained misses ({', '.join(explained[:2])})" if explained else "; 0 misses"
    return True, (f"{len(files)} examples, {len(rows)} configurations: worst CP {wc * 100:.3f} % of length vs 1 %, worst margin "
                  f"{wm:.3f} cal vs 0.1{tail}")


def d1(cert, aref, expl: dict | None = None):
    ok, msg = need(cert, "cert05.json")
    if not ok:
        return ok, msg
    ok, msg = need(aref, "or_aero_reference.json")
    if not ok:
        return ok, msg
    expl = explanations() if expl is None else expl
    rows = cert.get("cd_rows") or []
    files = {f.get("file") for f in aref.get("files", []) if not f.get("error")}
    probs, missed, explained = [], [], []
    seen = {r.get("file") for r in rows}
    if len(files) < EXAMPLES_MIN or not files <= seen:
        probs.append(f"{len(files & seen)} of {len(files)} examples with a Cd comparison (>= {EXAMPLES_MIN})")
    worst = 0.0
    for r in rows:
        if _num(r.get("mach")) != CD_MACH:
            probs.append(f"{r.get('file')}: Mach {r.get('mach')} (needs {CD_MACH})")
            continue
        if r.get("error"):
            probs.append(f"{r.get('file')}: {r['error']}")
            continue
        v = _num(r.get("cd_rel"))
        if not math.isfinite(v):
            probs.append(f"{r.get('file')} Cd not computed")
        elif abs(v) > CD_TOL:
            (explained if (r.get("file"), "cd") in expl else missed).append(f"{r.get('file')} [{r.get('config')}] Cd {v * 100:+.1f} %")
        else:
            worst = max(worst, abs(v))
    probs += [f"unexplained miss: {x}" for x in missed]
    if probs:
        return _fail(probs, 5)
    tail = f"; {len(explained)} explained misses" if explained else "; 0 misses"
    return True, f"{len(seen)} examples, {len(rows)} configurations: worst Cd at Mach 0.3 {worst * 100:.2f} % vs 10 %{tail}"


def tool_manifest_ok(tool: str, root: Path = ROOT) -> tuple[bool, str]:
    man = root / "tools" / tool / "dist" / "manifest.json"
    if not man.is_file():
        return False, f"tools/{tool}/dist/manifest.json missing"
    m = json.loads(man.read_text(encoding="utf-8"))
    probs = []
    for rel, sha in (m.get("sources") or {}).items():
        p = root / rel
        if not p.is_file() or hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest() != sha:
            probs.append(f"{rel} changed since the build")
    srcs = sorted(p.relative_to(root).as_posix() for p in (root / "tools" / tool / "src").glob("*.java"))
    if sorted(m.get("sources") or {}) != srcs:
        probs.append("source list differs from the build")
    jar = root / str(m.get("jar", ""))
    if not jar.is_file() or hashlib.sha256(jar.read_bytes()).hexdigest() != m.get("jar_sha256"):
        probs.append("built jar missing or not the one listed")
    return (not probs), ("; ".join(probs) or "built from the current source")


def r1(aref, t11ref, root: Path = ROOT):
    ok, msg = need(aref, "or_aero_reference.json")
    if not ok:
        return ok, msg
    probs = []
    if aref.get("openrocket_version") != OR_VERSION:
        probs.append(f"OpenRocket {aref.get('openrocket_version')} (needs {OR_VERSION})")
    files = aref.get("files") or []
    if len(files) < EXAMPLES_MIN or len(files) < _num(aref.get("examples_in_program", 0)):
        probs.append(f"{len(files)} files (>= {EXAMPLES_MIN} and every example in the program)")
    errs = [f.get("file") for f in files if f.get("error")]
    if errs:
        probs.append(f"errors: {errs[:3]}")
    grid = [_num(m) for m in aref.get("mach_grid") or []]
    if CD_MACH not in grid or len(grid) < 10:
        probs.append(f"Mach grid {grid[:5]}... must include {CD_MACH} (>= 10 values)")
    for f in files:
        if f.get("error"):
            continue
        for c in f.get("configs") or []:
            pts = c.get("drag") or []
            if len(pts) != len(grid):
                probs.append(f"{f.get('file')} [{c.get('name')}]: {len(pts)} Mach points")
                break
            p0 = pts[0]
            if not all(k in p0 for k in ("cd", "friction_cd", "pressure_cd", "base_cd", "components")):
                probs.append(f"{f.get('file')}: total and per-component drag missing")
                break
    shas = {f.get("file"): f.get("sha256") for f in (t11ref or {}).get("files", [])}
    for f in files:
        if shas and shas.get(f.get("file")) != f.get("sha256"):
            probs.append(f"{f.get('file')}: not the example file of T11's reference")
    okd, md = tool_manifest_ok("or_aero_reference", root)
    if not okd:
        probs.append(md)
    return (True, f"OpenRocket {aref.get('openrocket_version')}, {len(files)} examples, 0 errors, {len(grid)} Mach points, total "
                  f"and per component; same files as T11; tool {md}") if not probs else _fail(probs)


def e1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    rows = (eng.get("badges") or {}).get("rows") or []
    probs = []
    if len(rows) < 20:
        probs.append(f"{len(rows)} badge samples (>= 20)")
    lo, hi = TRANSONIC
    n_tr = 0
    for r in rows:
        mach, alpha, sl = _num(r.get("mach")), abs(_num(r.get("alpha_deg"))), _num(r.get("slender"))
        want = "ESTIMATE" if mach >= lo else ("OUTSIDE VALIDATED RANGE" if (alpha > 10 or sl < 6) else "VERIFIED")
        n_tr += lo <= mach <= hi
        for q in ("cp", "cna", "cd"):
            if r.get(q) != want:
                probs.append(f"Mach {mach} alpha {alpha} L/D {sl}: {q} {r.get(q)!r}, needs {want!r}")
    if n_tr < 5:
        probs.append(f"{n_tr} transonic samples (>= 5)")
    if (eng.get("badges") or {}).get("api_rows_carry_badge") is not True:
        probs.append("results returned by the API do not carry their badge")
    return (True, f"{len(rows)} samples ({n_tr} transonic): ESTIMATE from Mach 0.8, VERIFIED subsonic inside alpha <= 10 deg "
                  f"and L/D >= 6, OUTSIDE VALIDATED RANGE otherwise; API rows carry the badge") if not probs else _fail(probs)


# ----------------------------------------------------------------------------- methods

def k1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    k = eng.get("compressibility") or {}
    probs = []
    if not _le(k.get("subsonic_fin_rel_max"), CLOSED_TOL) or int(_num(k.get("subsonic_samples")) or 0) < 10:
        probs.append(f"subsonic fin CN_alpha vs eq. 3.40: {k.get('subsonic_fin_rel_max')} over {k.get('subsonic_samples')}")
    if not _le(k.get("supersonic_fin_rel_max"), CLOSED_TOL) or int(_num(k.get("supersonic_samples")) or 0) < 10:
        probs.append(f"supersonic fin CN_alpha vs Barrowman's FIN: {k.get('supersonic_fin_rel_max')}")
    steps = k.get("max_step") or {}
    for q in ("cna", "cp", "cd_total", "cd_friction", "cd_pressure", "cd_base"):
        if not _le(steps.get(q), STEP_TOL):
            probs.append(f"{q} step {steps.get(q)} > {STEP_TOL}")
    return (True, f"fin CN_alpha vs eq. 3.40 worst {_num(k['subsonic_fin_rel_max']):.1e}, vs Barrowman's FIN worst "
                  f"{_num(k['supersonic_fin_rel_max']):.1e}; largest step over Mach 0.01..3: "
                  + ", ".join(f"{q} {_num(v) * 100:.2f} %" for q, v in steps.items())) if not probs else _fail(probs)


def k2(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    rows = (eng.get("fin_lift") or {}).get("rows") or []
    probs, worst = [], dict.fromkeys(FIN_LIFT_TOL, 0.0)
    for kind, tol in FIN_LIFT_TOL.items():
        mine = [r for r in rows if r.get("kind") == kind and r.get("judged")]
        if len(mine) < FIN_LIFT_MIN[kind]:
            probs.append(f"{kind}: {len(mine)} judged values (>= {FIN_LIFT_MIN[kind]})")
        for r in mine:
            ref = _num(r.get("reference"))
            e = abs(_num(r.get("ours")) / ref - 1.0) if ref else math.nan
            if not e <= tol:
                probs.append(f"{r.get('name')} at Mach {r.get('mach')}: {r.get('ours')} vs {r.get('reference')} (> {tol * 100:g} %)")
            else:
                worst[kind] = max(worst[kind], e)
    rep = [abs(_num(r.get("rel"))) for r in rows if not r.get("judged")]
    return (True, f"wind-tunnel wing {worst['wind_tunnel'] * 100:.1f} % (<= 5), exact flat plate {worst['shock_expansion'] * 100:.2f} % (<= 1), "
                  f"linear theory closed forms {worst['exact_linear']:.1e} (<= 1e-4), swept fins from Mach 2 {worst['swept_linear'] * 100:.1f} % "
                  f"(<= 10); reported at Mach 1.5: up to {max(rep, default=0.0) * 100:.0f} %") if not probs else _fail(probs)


def f1(eng, root: Path = ROOT):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    d = eng.get("drag_closed_forms") or {}
    probs = []
    worst = 0.0
    for k in DRAG_PIECES:
        c = d.get(k)
        if not c:
            probs.append(f"{k} missing")
            continue
        if not _le(c.get("rel"), CLOSED_TOL):
            probs.append(f"{k}: {c.get('ours')} vs {c.get('closed')} ({c.get('rel')})")
        else:
            worst = max(worst, abs(_num(c["rel"])))
    po = eng.get("power_on") or {}
    if po.get("on_le_off_everywhere") is not True or not _le(po.get("base_equal_motor_cd"), 1e-15):
        probs.append(f"power-on base drag {po}")
    rp = root / "data" / "aero" / "roughness.json"
    try:
        rd = json.loads(rp.read_text(encoding="utf-8"))
        if "Table 3.2" not in rd.get("source", "") or "p. 44" not in rd.get("source", "") or len(rd.get("table_3_2") or []) < 10:
            probs.append("data/aero/roughness.json: Table 3.2 with its citation and page")
    except (OSError, ValueError):
        probs.append("data/aero/roughness.json missing")
    return (True, f"{len(DRAG_PIECES)} drag pieces vs Niskanen 2013 closed forms, worst {worst:.1e}; power-on <= power-off, "
                  f"base the motor's size 0; roughness Table 3.2 (p. 44) cited") if not probs else _fail(probs)


def l1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    r = eng.get("roll") or {}
    probs = [f"{k}: {(r.get(k) or {}).get('rel')}" for k in ROLL_CASES if not _le((r.get(k) or {}).get("rel"), STRIP_TOL)]
    worst = max([abs(_num((r.get(k) or {}).get("rel"))) for k in ROLL_CASES if (r.get(k) or {}).get("rel") is not None] or [math.nan])
    return (True, f"{len(ROLL_CASES)} roll cases vs eqs. 3.66, 3.69-3.71, 3.73: worst {worst:.1e}") if not probs else _fail(probs)


def y1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    y = eng.get("dynamics") or {}
    probs = [f"{k}: {(y.get(k) or {}).get('rel')}" for k in DYN_KEYS if not _le((y.get(k) or {}).get("rel"), CLOSED_TOL)]
    res = y.get("resonance") or {}
    if res.get("warned_when_crossing") is not True or res.get("silent_when_not") is not True:
        probs.append(f"roll-pitch resonance warning {res}")
    return (True, "pitch damping (eqs. 3.58-3.60), corrective and damping coefficients, natural frequency and damping ratio vs closed "
                  "form; resonance warned when the roll rate crosses the natural frequency, silent otherwise") if not probs else _fail(probs)


def s1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    s = eng.get("stability") or {}
    probs = []
    if not _le(s.get("t0_vs_launch_cal"), 1e-9) or not _le(s.get("burnout_vs_burnout_cal"), 1e-9):
        probs.append(f"margin through the burn: t0 {s.get('t0_vs_launch_cal')}, burnout {s.get('burnout_vs_burnout_cal')}")
    if int(_num(s.get("samples")) or 0) < 10:
        probs.append(f"{s.get('samples')} samples through the burn (>= 10)")
    if not _le(s.get("alpha_wind_rel"), 1e-12):
        probs.append(f"alpha_wind vs atan(w/v): {s.get('alpha_wind_rel')}")
    if s.get("body_lift_included") is not True:
        probs.append("CN_alpha and CP at the wind angle without body lift")
    return (True, f"margin through the burn ({s.get('samples')} samples) equals launch and burnout margins; alpha_wind = atan(w/v); "
                  "body lift at that angle") if not probs else _fail(probs)


def w1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    w = eng.get("warnings") or {}
    probs = []
    for name in WARN_NAMES:
        c = w.get(name) or {}
        if c.get("warned") is not True or c.get("named") is not True:
            probs.append(f"{name}: {c}")
    if w.get("clean_warnings") != 0:
        probs.append(f"clean rocket gave {w.get('clean_warnings')} warnings")
    return (True, f"{len(WARN_NAMES)} conditions warned by name; clean rocket 0 warnings") if not probs else _fail(probs)


def v1(eng):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    v = eng.get("sweep") or {}
    probs = []
    for var in SWEEP_VARS:
        c = v.get(var) or {}
        if int(_num(c.get("points")) or 0) < 10 or c.get("csv_roundtrip") is not True or c.get("units_in_header") is not True:
            probs.append(f"{var}: {c}")
    return (True, "sweeps vs Mach, alpha and roll rate; CSV with units reads back to the same numbers") if not probs else _fail(probs)


# ----------------------------------------------------------------------------- flight

def g1(t3m, eng, t3_now: str | None = None):
    ok, msg = need(eng, "engine.json")
    if not ok:
        return ok, msg
    probs = []
    if not t3m:
        return False, f"results/T3/metrics.json missing ({RUN_HINT})"
    if t3_now is None:
        try:
            from run_T3 import code_hash as t3_hash
            t3_now = t3_hash()
        except Exception as exc:  # noqa: BLE001
            return False, f"T3 code hash not computed: {exc}"
    if t3m.get("code_hash") != t3_now:
        probs.append("results/T3/metrics.json is stale (T3 must re-run its set with the pitch term)")
    rows = t3m.get("set") or []
    if len(rows) < SET_SIZE:
        probs.append(f"{len(rows)} rockets in the set (needs {SET_SIZE})")
    worst, worst_m = 0.0, 0.0
    for r in rows:
        if r.get("attitude") != "pitch":
            probs.append(f"{r.get('id')}: flown with attitude {r.get('attitude')!r}, not the pitch term")
        e = _num(r.get("rel_err"))
        if not (math.isfinite(e) and abs(e) <= SET_WORST):
            probs.append(f"{r.get('id')}: apogee error {e * 100:+.2f} % (worst allowed {SET_WORST * 100:.2f} %)")
        else:
            worst = max(worst, abs(e))
        dm = _num(r.get("margin_ours_cal")) - _num(r.get("static_margin_t0_cal"))
        if not (math.isfinite(dm) and abs(dm) <= SM_TOL):
            probs.append(f"{r.get('id')}: margin ours {r.get('margin_ours_cal')} vs RocketPy {r.get('static_margin_t0_cal')}")
        else:
            worst_m = max(worst_m, abs(dm))
    nw = (eng.get("pitch_term") or {}).get("no_wind_vertical_rel")
    if not _le(nw, NOWIND_TOL):
        probs.append(f"no wind, vertical rail: pitch term vs gravity turn {nw}")
    return (True, f"{len(rows)} rockets with the pitch term: worst |apogee error| {worst * 100:.2f} % vs {SET_WORST * 100:.2f} %; "
                  f"static margin vs RocketPy worst {worst_m:.3f} cal vs 0.1; no wind = gravity turn") if not probs else _fail(probs)


# ----------------------------------------------------------------------------- UI

def u1(ui):
    ok, msg = need(ui, "ui/e2e.json", UI_SOURCE)
    if not ok:
        return ok, msg
    cov = ui.get("coverage") or {}
    probs = []
    for i in UX_IDS:
        a = cov.get(i) or []
        if not a:
            probs.append(f"{i}: no assertion")
        elif any(not x.get("ok") for x in a):
            probs.append(f"{i}: " + "; ".join(str(x.get("name"))[:60] for x in a if not x.get("ok"))[:120])
    if ui.get("console_errors") != 0:
        probs.append(f"{ui.get('console_errors')} console errors")
    shots = [s for s in ui.get("screenshots") or [] if (OUT / "ui" / str(s.get("file"))).is_file()]
    if len(shots) < SHOTS_MIN:
        probs.append(f"{len(shots)} screenshots on disk (>= {SHOTS_MIN})")
    if probs:
        return _fail(probs)
    return True, f"{len(UX_IDS)} IDs, {sum(len(cov[i]) for i in UX_IDS)} assertions, 0 failed; 0 console errors; {len(shots)} screenshots"


# ----------------------------------------------------------------------------- code

JAVA_RE = re.compile(r"info\.openrocket|or_reference|or_aero_reference|ORReference|ORAeroReference")


def gpl_problems(root: Path, ref) -> list[str]:
    probs = []
    for base in ("engine", "app"):
        for p in (root / base).rglob("*"):
            if not p.is_file() or p.suffix.lower() not in (".py", ".js", ".rs", ".spec", ".json", ".toml", ".html", ".cjs"):
                continue
            if "__pycache__" in p.parts or "vendor" in p.parts or "target" in p.parts:
                continue
            try:
                text = p.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            if JAVA_RE.search(text):
                probs.append(f"{p.relative_to(root).as_posix()} names OpenRocket's classes or a reference tool")
    for tool in TOOLS:
        for src in (root / "tools" / tool / "src").glob("*.java"):
            if "SPDX-License-Identifier: GPL-3.0-or-later" not in src.read_text(encoding="utf-8")[:200]:
                probs.append(f"{tool}/{src.name} without its GPL-3.0-or-later header")
    if not list((root / "tools" / "or_aero_reference" / "src").glob("*.java")):
        probs.append("tools/or_aero_reference/src has no source")
    shas = {f.get("sha256") for f in (ref or {}).get("files", []) if f.get("sha256")}
    if shas:
        for p in root.rglob("*"):
            if p.is_file() and ".git" not in p.parts and p.suffix.lower() in (".ork", ".zip", ".xml") \
                    and hashlib.sha256(p.read_bytes()).hexdigest() in shas:
                probs.append(f"{p.relative_to(root).as_posix()} is an OpenRocket example file")
    return probs


def x1(ref, root: Path = ROOT):
    if not (ref and ref.get("files")):
        return False, f"results/T11/or_reference.json needed to know the example files ({RUN_HINT})"
    probs = gpl_problems(root, ref)
    return (True, "engine and app never name OpenRocket's classes or the tools; GPL headers on both tools; no example .ork in the repo") \
        if not probs else _fail(probs)


def _pytest(files: list[str], tag: str):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "engine"))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *files],
                       capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / f"pytest_{tag}.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    tail = (p.stdout.strip().splitlines() or ["(no output)"])[-1]
    return p.returncode, tail


def _no_skips(tail: str) -> bool:
    return "skipped" not in tail and "error" not in tail and "failed" not in tail and "passed" in tail


def t2():
    tests = sorted(str(p) for p in (ROOT / "engine/tests/unit").glob("test_aero_*.py"))
    if len(tests) < 3:
        return False, f"only {len(tests)} T12 test files"
    code, tail = _pytest(tests + [str(ROOT / "tools/t12/test_verify_T12.py")], "t12")
    return code == 0 and _no_skips(tail), tail


def h1(m):
    from run_T12 import code_hash
    if not m:
        return False, f"results/T12/metrics.json missing ({RUN_HINT})"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, (f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})"))


def main() -> int:
    eng, cert, aref, ui, m = load("engine.json"), load("cert05.json"), load("or_aero_reference.json"), load("ui/e2e.json"), load("metrics.json")
    ref = load("or_reference.json", ROOT / "results" / "T11")
    t3m = load("metrics.json", ROOT / "results" / "T3")
    checks = [
        ("B1 Barrowman worked example (TIR-33) CP <= 0.5 % of length", lambda: b1(eng)),
        ("C1 CERT-05 CP <= 1 % of length and margin <= 0.1 cal, every example and configuration", lambda: c1(cert, ref)),
        ("D1 Cd at Mach 0.3 vs OpenRocket <= 10 %", lambda: d1(cert, aref)),
        ("R1 OpenRocket 24.12 aero reference provenance", lambda: r1(aref, ref)),
        ("E1 transonic values carry ESTIMATE", lambda: e1(eng)),
        ("K1 compressibility corrections and continuity", lambda: k1(eng)),
        ("K2 supersonic fin lift vs wind tunnel, exact flat plate and linear theory", lambda: k2(eng)),
        ("F1 drag build-up vs Niskanen 2013, power-on and power-off base drag", lambda: f1(eng)),
        ("L1 roll forcing and damping", lambda: l1(eng)),
        ("Y1 pitch damping and dynamic stability, resonance warning", lambda: y1(eng)),
        ("S1 stability through the burn and at the wind-induced angle", lambda: s1(eng)),
        ("W1 validity warnings", lambda: w1(eng)),
        ("V1 sweep tool and CSV export", lambda: v1(eng)),
        ("G1 3-DOF pitch term: T3 set re-run, margin vs RocketPy", lambda: g1(t3m, eng)),
        ("U1 Aerodynamics page (UX-AE1..AE3)", lambda: u1(ui)),
        ("X1 GPL reference tools kept apart from the app", lambda: x1(ref)),
        ("T2 T12 unit tests", t2),
        ("H1 results current", lambda: h1(m)),
    ]
    ok_all = True
    for label, fn in checks:
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        ok_all &= bool(ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T12: {'PASS' if ok_all else 'FAIL'}")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
