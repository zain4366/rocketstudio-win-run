"""verify_T32a: nine improvements before T33 (PLAN 11 T32a "Checks first"; PLAN 8.24; ADR-037).

Run with the engine venv's Python. Reads what tools/run_T32a.py measured (results/T32a/engine.json) and the page run tools/t32a/e2e_T32a.cjs (results/T32a/ui.json); runs the repository checks and the unit tests itself.
Results measured in the cloud count (the owner asked for the tests there, 2027-01-01).

The measurements give plain numbers; the limits stand here. Every threshold was written in the commit "T32a: checks", before the engine code (ADR-037). Never loosened (PLAN 11.0 rule 4).

Checks
  D1  ARCAS, power off: our CD with its thin fins against NASA's tunnel at all seven supersonic Mach numbers
  D2  wave drag of thin sections against exact shock-expansion theory, written for the check
  D3  no step in CD: as verify_T12 K1, for all four fin sections; D4 "square" and "rounded" give the bits of before T32a
  M1  own hybrid and own liquid engine fly: curve, impulse and masses in the flight are the engine's
  M2  the same engine through its .eng file and directly: apogee and rail exit speed
  M3  centre of gravity of the engine, full and empty, against the sum of its parts done by hand
  R1  RocketPy 1.14.0 pinned; impact without a parachute within the limit of verify_T15 B1 as it stands
  R2  rail exit with the moment between the buttons: quick model against RocketPy 1.14.0
  N1  all ten burn-rate ranges of KNSB and KNDX against Nakka's tables
  B1  bench, board flies the rocket: a perfect board gives the planned flight; B2 wrong boards give the flights that RocketPy flies with those parachutes
  B3  the stream does not stop when the flight changes, and nothing jumps
  P1  Monte Carlo with plugins: without scatter it is the plugin flight itself; P2 the same bits with 1 and 3 workers
  P3  refusals: off, not trusted, changed; a plugin that hangs or reaches out; P4 a Monte Carlo without plugins as before, bit for bit
  T1  the new tank model against the published test, with the limits of verify_T19 B1 as they stand; T2 balances and step size
  T3  the equilibrium tank gives the bits of before T32a
  F1  turbulent flat plate: friction against van Driest II; F2 velocity profile against the law of the wall
  F3  32-bit graphics code against the 64-bit engine; F4 Euler and laminar as before, bit for bit; F5 a turbulent nozzle run
  I1  igniter: hand calculation, free volume, published example
  O1  .ork export: ten examples read back by our reader; O2 opened by OpenRocket 24.12 itself
  S1  signing: steps, refusals and the words "not signed"; X1 the Mac shell compiles for Apple silicon and Intel
  C1  comparison up to date; no claim that is not true
  Z1  projects from before T32a: bytes and input hashes as before
  A1  every new route answered as it should; U2 page run; U1 unit tests; H1 results current; Q1 plan, ADR, licences, help

Prints one line per check and "verify_T32a: PASS" only if all pass.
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
OUT = ROOT / "results" / "T32a"
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "engine")]

from verify_T28 import _fail, _le, _num, _rel, _true, pytest_summary  # noqa: E402

# ---- thresholds (written in "T32a: checks", before the engine code; ADR-037; never loosened, PLAN 11.0 rule 4)
# D
ARCAS_MACHS = (1.19, 1.49, 1.80, 2.29, 2.96, 3.95, 4.66)
ARCAS_EACH, ARCAS_MEAN = 0.20, 0.12
WAVE_TOL, WAVE_POINTS_MIN = 0.10, 12                       # t/c 3 to 6 %, Mach 1.5 to 4, double wedge, biconvex and bevelled plate
STEP_MAX = 0.02                                            # between two Mach numbers 0.001 apart (verify_T12 K1)
SECTIONS = ("square", "rounded", "airfoil", "bevelled")
# M
ENGINES = ("hybrid", "liquid")
CURVE_TOL, IMPULSE_TOL, MASS_TOL_KG = 1e-9, 1e-3, 1e-9
ENG_APOGEE, ENG_RAIL = 0.01, 0.01                          # .eng holds rounded numbers and no centre of gravity
CG_TOL_M = 1e-6
# R
ROCKETPY = "1.14.0"
RAIL_RATE_TOL = 0.05                                       # pitch rate when the lower button leaves, quick model against RocketPy
# N
RANGES, RATE_TOL = 5, 0.005
# B
LAND_TIME, LAND_PLACE, LAND_SPEED = 0.05, 0.10, 0.05       # of the flight time, of the drift (or 20 m), of the landing speed
LAND_PLACE_M = 20.0
BENCH_PROJECTS = ("l2-generic-j", "l3-generic-m", "knsb-dual-deploy")
WRONG_BOARDS = ("main at apogee", "drogue only", "nothing")
LATE_99_MS, JUMP_M, JUMP_M_S = 2.0, 0.05, 0.05             # B3: verify_T30a J1's limit; the new flight starts where the old one is
# P
PLUGIN_RUNS = 12
REFUSED = {"off": "PLUGINS_OFF", "not trusted": "PLUGIN_NOT_TRUSTED", "changed": "PLUGIN_CHANGED"}
# T
TANK_P, TANK_BURN, TANK_POINTS_MIN, TANK_FLOOR = 0.10, 0.10, 15, 0.25          # verify_T19 B1
BALANCE, HALF_STEP = 1e-6, 0.005
# F
PLATES = ("low", "supersonic")
CF_TOL, LAW_TOL, CF_POINTS_MIN = 0.10, 0.05, 5
F32_TOL, THRUST_LOSS = 2e-3, (0.0005, 0.03)
# I, O
CHARGE_TOL, FREE_TOL, EXAMPLE_TOL = 1e-3, 5e-3, 0.05
ORK_BACK, ORK_MASS, ORK_CG, ORK_CP, EXAMPLES = 1e-3, 0.01, 0.005, 0.01, 10      # CG and CP of the rocket's length
MAC_TARGETS = ("aarch64-apple-darwin", "x86_64-apple-darwin")
# pages and repository
UI_FEATURES = ("bevelled_fin", "bevel_length", "own_hybrid_chosen", "own_hybrid_flies", "own_liquid_chosen", "own_liquid_flies", "engine_changed_flight_outdated", "liquid_eng_file", "bench_loop_choice",
               "bench_loop_result", "bench_ballistic_named", "mc_plugin_marked", "tank_model_choice", "flow_turbulent_choice", "igniter_card", "igniter_warning", "ork_export", "ork_export_report")
API_FEATURES = ("own_hybrid", "own_liquid", "liquid_eng", "liquid_rse", "bench_loop", "mc_plugins", "igniter", "igniter_bad_input_said", "ork_export")
TEXT_CONTRAST, LINE_CONTRAST = 4.5, 3.0
SOURCES = ("cloud", "github-windows", "laptop")
UNIT_FILES_MIN = 8
PLAN_ROWS = ("Thin-fin wave drag", "Own engines in flight", "Board flies the rocket", "Plugins in the Monte Carlo", "Tank with two temperatures", "Turbulent flow", "Igniter sizing", ".ork export")
RUN_HINT = "tools/run_T32a.py"


def need(eng, part: str):
    if not eng:
        return None, f"results/T32a/engine.json not measured yet ({RUN_HINT})"
    p = eng.get(part)
    if not p:
        return None, f"part {part} not measured yet ({RUN_HINT} {part})"
    if p.get("error"):
        return None, f"part {part} failed: {str(p['error'])[:300]}"
    if p.get("source") not in SOURCES:
        return None, f"part {part} from {p.get('source')!r}, not one of {', '.join(SOURCES)}"
    return p, ""


def part(name):
    """A check that judges one measured part."""
    def deco(fn):
        def run(eng):
            p, why = need(eng, name)
            if p is None:
                return False, why
            r = fn(p)
            return _fail(r) if isinstance(r, list) else (True, r)
        return run
    return deco


def _same(rows, least: int, what: str):
    probs = [f"{r.get('what')}: differs" for r in rows if not r.get("before") or r.get("before") != r.get("now")]
    if len(rows) < least:
        probs.append(f"{len(rows)} {what} compared (>= {least})")
    return probs


# ----------------------------------------------------------------------------- drag

@part("drag")
def d1(p):
    rows = {r["mach"]: _rel(r.get("ours"), r.get("tunnel")) for r in p.get("arcas") or []}
    probs = [f"Mach {m}: not measured" for m in ARCAS_MACHS if m not in rows]
    probs += [f"Mach {m}: {e:+.1%} (<= {ARCAS_EACH:.0%})" for m, e in rows.items() if not _le(e, ARCAS_EACH)]
    mean = sum(abs(e) for e in rows.values()) / max(len(rows), 1)
    if not _le(mean, ARCAS_MEAN):
        probs.append(f"mean {mean:.1%} (<= {ARCAS_MEAN:.0%})")
    return probs or f"{len(rows)} Mach numbers: worst {max(abs(e) for e in rows.values()):.1%} (<= {ARCAS_EACH:.0%}), mean {mean:.1%} (<= {ARCAS_MEAN:.0%})"


@part("drag")
def d2(p):
    rows = p.get("wave") or []
    probs = [f"{r.get('section')} t/c {r.get('t_c')} Mach {r.get('mach')}: {_rel(r.get('ours'), r.get('exact')):+.1%}" for r in rows if not _le(_rel(r.get("ours"), r.get("exact")), WAVE_TOL)]
    if len(rows) < WAVE_POINTS_MIN or {r.get("section") for r in rows} != {"double wedge", "biconvex", "bevelled"}:
        probs.append(f"{len(rows)} points of {sorted({str(r.get('section')) for r in rows})}")
    return probs or f"{len(rows)} points: worst {max(abs(_rel(r['ours'], r['exact'])) for r in rows):.1%} (<= {WAVE_TOL:.0%})"


@part("drag")
def d3(p):
    s = p.get("step") or {}
    probs = [f"{k}: step {s.get(k)}" for k in SECTIONS if not _le(s.get(k), STEP_MAX)]
    return probs or f"largest step {max(_num(s[k]) for k in SECTIONS):.2%} (<= {STEP_MAX:.0%}) in {len(SECTIONS)} sections"


@part("drag")
def d4(p):
    return _same(p.get("unchanged") or [], 20, "curves") or f"{len(p['unchanged'])} drag curves of square and rounded fins as before, bit for bit"


# ----------------------------------------------------------------------------- own engines

@part("own_engines")
def m1(p):
    probs = []
    for e in ENGINES:
        r = p.get(e) or {}
        if not _le(r.get("curve_worst_rel"), CURVE_TOL) or not _num(r.get("curve_points")) >= 20:
            probs.append(f"{e}: curve {r.get('curve_worst_rel')} over {r.get('curve_points')} points")
        if not _le(_rel(r.get("impulse_flown_Ns"), r.get("impulse_engine_Ns")), IMPULSE_TOL):
            probs.append(f"{e}: impulse {r.get('impulse_flown_Ns')} vs {r.get('impulse_engine_Ns')} N s")
        for k in ("dry_mass", "propellant_mass"):
            if not _le(_num(r.get(f"{k}_flown_kg")) - _num(r.get(f"{k}_engine_kg")), MASS_TOL_KG):
                probs.append(f"{e}: {k} {r.get(f'{k}_flown_kg')} vs {r.get(f'{k}_engine_kg')} kg")
        probs += _true(r, ("flies_6dof", "flies_3dof", "outdated_after_change"), e)
    return probs or "hybrid and liquid: curve, impulse and masses in the flight are the engine's; both flight models; a changed engine makes the flight outdated"


@part("own_engines")
def m2(p):
    probs, text = [], []
    for e in ENGINES:
        r = p.get(e) or {}
        a, v = _rel(r.get("apogee_direct_m"), r.get("apogee_eng_m")), _rel(r.get("rail_direct_m_s"), r.get("rail_eng_m_s"))
        if not _le(a, ENG_APOGEE) or not _le(v, ENG_RAIL):
            probs.append(f"{e}: apogee {a:+.2%}, rail exit {v:+.2%}")
        text.append(f"{e} apogee {a:+.2%}, rail exit {v:+.2%}")
    return probs or "; ".join(text) + f" (<= {ENG_APOGEE:.0%})"


@part("own_engines")
def m3(p):
    probs, worst = [], 0.0
    for e in ENGINES:
        for s in ("full", "empty"):
            d = _num((p.get(e) or {}).get(f"cg_{s}_m")) - _num((p.get(e) or {}).get(f"cg_{s}_hand_m"))
            worst = max(worst, abs(d))
            if not _le(d, CG_TOL_M):
                probs.append(f"{e} {s}: {d} m")
    return probs or f"four centres of gravity within {worst:.1e} m of the hand sums"


# ----------------------------------------------------------------------------- RocketPy 1.14, burn rates

@part("rocketpy")
def r1(p):
    from verify_T15 import BALLISTIC_TOL
    probs = [] if p.get("version") == ROCKETPY else [f"RocketPy {p.get('version')}"]
    if f"rocketpy=={ROCKETPY}" not in (ROOT / "engine" / "requirements.txt").read_text(encoding="utf-8").lower():
        probs.append("the pin in engine/requirements.txt")
    rows = p.get("ballistic") or []
    probs += [f"{r.get('case')}: {_num(r.get('rel')):.2%} (<= {BALLISTIC_TOL:.0%})" for r in rows if not _le(r.get("rel"), BALLISTIC_TOL)]
    if len(rows) != 2:
        probs.append(f"{len(rows)} flights")
    return probs or ", ".join(f"{r['case']} {_num(r['rel']):.2%}" for r in rows) + f" (<= {BALLISTIC_TOL:.0%}, as verify_T15 B1)"


@part("rocketpy")
def r2(p):
    rows = p.get("rail") or []
    probs = [f"{r.get('case')}: {_rel(r.get('quick'), r.get('rocketpy')):+.1%} ({r.get('quick')} vs {r.get('rocketpy')} rad/s)" for r in rows if not _le(_rel(r.get("quick"), r.get("rocketpy")), RAIL_RATE_TOL)]
    if len(rows) < 2:
        probs.append(f"{len(rows)} flights (>= 2)")
    return probs or f"{len(rows)} flights: pitch rate at the lower button's exit within {max(abs(_rel(r['quick'], r['rocketpy'])) for r in rows):.1%} (<= {RAIL_RATE_TOL:.0%})"


@part("burn_rates")
def n1(p):
    probs, worst = [], 0.0
    for prop in ("KNSB", "KNDX"):
        rows = p.get(prop) or []
        if len(rows) != RANGES:
            probs.append(f"{prop}: {len(rows)} ranges")
        for r in rows:
            e = _num(r.get("worst_rel"))
            worst = max(worst, e)
            if not _le(e, RATE_TOL) or r.get("verified") is not True:
                probs.append(f"{prop} {r.get('range')}: {e:.2%}, verified {r.get('verified')}")
    return probs or f"ten ranges within {worst:.2%} of the tables (<= {RATE_TOL:.1%}), all marked as checked"


# ----------------------------------------------------------------------------- bench

def _landing(r) -> list[str]:
    name, out = f"{r.get('project')}, {r.get('board')}", []
    dt, dv = _rel(r.get("time_s"), r.get("ref_time_s")), _rel(r.get("speed_m_s"), r.get("ref_speed_m_s"))
    off, lim = _num(r.get("place_off_m")), max(LAND_PLACE * _num(r.get("ref_drift_m")), LAND_PLACE_M)
    if not _le(dt, LAND_TIME):
        out.append(f"{name}: landing time {dt:+.1%}")
    if not _le(dv, LAND_SPEED):
        out.append(f"{name}: landing speed {dv:+.1%}")
    if not _le(off, lim):
        out.append(f"{name}: {off:.0f} m from the place (<= {lim:.0f})")
    return out


@part("bench")
def b1(p):
    rows = {r.get("project"): r for r in p.get("perfect") or []}
    probs = [f"{x}: not flown" for x in BENCH_PROJECTS if x not in rows] + [q for r in rows.values() for q in _landing(r)]
    return probs or f"{len(rows)} flights with a board that does everything right land as planned (time {LAND_TIME:.0%}, speed {LAND_SPEED:.0%}, place {LAND_PLACE:.0%})"


@part("bench")
def b2(p):
    rows = p.get("wrong") or []
    probs = [f"{w}: not flown" for w in WRONG_BOARDS if not any(r.get("board") == w for r in rows)] + [q for r in rows for q in _landing(r)]
    probs += [f"{r.get('project')}: a board that fires nothing is not called ballistic" for r in rows if r.get("board") == "nothing" and r.get("ballistic_said") is not True]
    return probs or f"{len(rows)} flights with wrong boards land where RocketPy lands them with those parachutes"


@part("bench")
def b3(p):
    s = p.get("stream") or {}
    probs = [] if _le(s.get("late_99_ms"), LATE_99_MS) else [f"{s.get('late_99_ms')} ms late (<= {LATE_99_MS:g})"]
    if not _num(s.get("lines")) >= 500 or s.get("received") != s.get("lines") or s.get("out_of_order") != 0:
        probs.append(f"{s.get('received')} of {s.get('lines')} lines, {s.get('out_of_order')} out of order")
    if not _le(s.get("jump_m"), JUMP_M) or not _le(s.get("jump_m_s"), JUMP_M_S):
        probs.append(f"a jump of {s.get('jump_m')} m, {s.get('jump_m_s')} m/s")
    return probs or f"{s['lines']} lines without a gap, 99 % within {_num(s['late_99_ms']):.2f} ms; the new flight starts within {_num(s['jump_m']) * 1000:.1f} mm of the old one"


# ----------------------------------------------------------------------------- plugins in the Monte Carlo

@part("plugins")
def p1(p):
    probs = [f"{r.get('what')}: {r.get('mc')} vs {r.get('flight')}" for r in p.get("zero_scatter") or [] if r.get("mc") is None or r.get("mc") != r.get("flight")]
    if len(p.get("zero_scatter") or []) < 5:
        probs.append("fewer than 5 numbers compared")
    if p.get("differs_from_without") is not True:
        probs.append("the plugin changed nothing")
    return probs or f"{len(p['zero_scatter'])} numbers of a run without scatter equal the flight with the plugin, bit for bit"


@part("plugins")
def p2(p):
    d = p.get("digests") or {}
    probs = [] if p.get("runs") == PLUGIN_RUNS and p.get("ok") == PLUGIN_RUNS else [f"{p.get('ok')} of {p.get('runs')} runs"]
    if not d.get("1") or d.get("1") != d.get("3") or d.get("1") != d.get("again"):
        probs.append(f"digests {d}")
    probs += _true(p, ("random_plugin_repeats", "marked", "files_thrown_away"), "plugins")
    return probs or f"{PLUGIN_RUNS} runs: the same bits with 1 and 3 workers and again, also for a plugin that uses random numbers; marked"


@part("plugins")
def p3(p):
    r = p.get("refused") or {}
    probs = [f"{k}: {r.get(k)}, not {v}" for k, v in REFUSED.items() if r.get(k) != v]
    probs += _true(p, ("hang_named", "network_named", "others_go_on", "app_workers_never_load"), "plugins")
    return probs or "off, not trusted and changed are refused; a plugin that hangs or connects fails its run by name and the others go on"


@part("plugins")
def p4(p):
    return _same(p.get("unchanged") or [], 2, "Monte Carlos") or f"{len(p['unchanged'])} Monte Carlos without plugins as before, bit for bit"


# ----------------------------------------------------------------------------- tank

@part("tank")
def t1(p):
    p0 = _num(p.get("p0_measured_Pa"))
    pts = [q for q in p.get("points") or [] if _num(q.get("p_meas_Pa")) >= TANK_FLOOR * p0]
    probs = [f"t {q.get('t_s')} s: {_rel(q.get('p_model_Pa'), q.get('p_meas_Pa')):+.1%}" for q in pts if not _le(_rel(q.get("p_model_Pa"), q.get("p_meas_Pa")), TANK_P)]
    if len(pts) < TANK_POINTS_MIN:
        probs.append(f"{len(pts)} points")
    tb = _rel((p.get("burn_time") or {}).get("model_s"), (p.get("burn_time") or {}).get("measured_s"))
    if not _le(tb, TANK_BURN):
        probs.append(f"burn time {tb:+.1%}")
    if p.get("fitted") != []:
        probs.append(f"constants fitted to this test: {p.get('fitted')}")
    return probs or f"{len(pts)} points: worst {max(abs(_rel(q['p_model_Pa'], q['p_meas_Pa'])) for q in pts):.1%} (<= {TANK_P:.0%}); burn time {tb:+.1%}; no constant fitted to this test"


@part("tank")
def t2(p):
    probs = [f"{k} {p.get(k)}" for k in ("mass_balance_rel", "energy_balance_rel") if not _le(p.get(k), BALANCE)]
    if not _le(p.get("half_step_rel"), HALF_STEP):
        probs.append(f"half the step changes the pressure by {p.get('half_step_rel')}")
    return probs or f"mass and energy within {BALANCE:g}; half the step: {_num(p['half_step_rel']):.3%} (<= {HALF_STEP:.1%})"


@part("tank")
def t3(p):
    return _same(p.get("unchanged") or [], 3, "motors") or f"{len(p['unchanged'])} motors with the equilibrium tank as before, bit for bit"


# ----------------------------------------------------------------------------- turbulence

@part("turbulence")
def f1(p):
    probs, text = [], []
    for name in PLATES:
        rows = (p.get(name) or {}).get("cf") or []
        probs += [f"{name}, Re {_num(r.get('re_x')):.2g}: {_rel(r.get('ours'), r.get('van_driest_2')):+.1%}" for r in rows if not _le(_rel(r.get("ours"), r.get("van_driest_2")), CF_TOL)]
        if len(rows) < CF_POINTS_MIN:
            probs.append(f"{name}: {len(rows)} points (>= {CF_POINTS_MIN})")
        elif not probs:
            text.append(f"Mach {(p[name]).get('mach')}: worst {max(abs(_rel(r['ours'], r['van_driest_2'])) for r in rows):.1%}")
    return probs or "; ".join(text) + f" (<= {CF_TOL:.0%})"


@part("turbulence")
def f2(p):
    probs = []
    for name in PLATES:
        r = p.get(name) or {}
        if not _le(r.get("law_worst_rel"), LAW_TOL) or not _num(r.get("law_points")) >= 5:
            probs.append(f"{name}: {r.get('law_worst_rel')} over {r.get('law_points')} points")
    return probs or "both plates: u+ within " + " and ".join(f"{_num(p[n]['law_worst_rel']):.1%}" for n in PLATES) + f" of the law of the wall (<= {LAW_TOL:.0%})"


@part("turbulence")
def f3(p):
    rows = p.get("f32_f64") or []
    probs = [f"{r.get('what')}: {r.get('rel')}" for r in rows if not _le(r.get("rel"), F32_TOL)]
    if len(rows) < 4:
        probs.append(f"{len(rows)} numbers compared")
    return probs or f"{len(rows)} numbers within {max(_num(r['rel']) for r in rows):.1e} (<= {F32_TOL:g})"


@part("turbulence")
def f4(p):
    return _same(p.get("unchanged") or [], 4, "runs") or f"{len(p['unchanged'])} Euler and laminar runs as before, bit for bit"


@part("turbulence")
def f5(p):
    r = p.get("nozzle") or {}
    probs = [] if r.get("converged") is True else [f"not converged: {r.get('reason')}"]
    loss = _num(r.get("friction_loss"))
    if not THRUST_LOSS[0] <= loss <= THRUST_LOSS[1]:
        probs.append(f"friction takes {loss:.3%} of the thrust")
    if not _num(r.get("friction_loss")) > _num(r.get("laminar_loss")):
        probs.append("less friction than laminar")
    return probs or f"converged; friction takes {loss:.2%} of the thrust (laminar {_num(r['laminar_loss']):.2%})"


# ----------------------------------------------------------------------------- smaller gaps

@part("igniter")
def i1(p):
    probs = [f"{n}: {p.get(k)}" for n, k, lim in (("charge against the hand calculation", "charge_rel", CHARGE_TOL), ("free volume", "free_volume_rel", FREE_TOL), ("published example", "example_rel", EXAMPLE_TOL))
             if not _le(p.get(k), lim)]
    probs += _true(p, ("source_named", "says_estimate", "no_recipe"), "igniter")
    return probs or f"charge {_num(p['charge_rel']):.1e}, free volume {_num(p['free_volume_rel']):.1e}, published example {_num(p['example_rel']):.1%}"


@part("ork")
def o1(p):
    rows = p.get("back") or []
    probs = [f"{r.get('case')} {k}: {r.get(k)}" for r in rows for k in ("mass_rel", "cg_rel", "cp_rel", "length_rel") if not _le(r.get(k), ORK_BACK)]
    if len(rows) != EXAMPLES:
        probs.append(f"{len(rows)} examples")
    return probs or f"{len(rows)} examples read back: mass, centre of gravity, centre of pressure and length within {ORK_BACK:.1%}"


@part("ork")
def o2(p):
    rows, probs = p.get("openrocket") or [], []
    for r in rows:
        probs += [f"{r.get('case')} {k}: {_num(r.get(k)):+.2%}" for k, lim in (("mass_rel", ORK_MASS), ("cg_of_length", ORK_CG), ("cp_of_length", ORK_CP)) if not _le(r.get(k), lim)]
    if len(rows) != EXAMPLES or p.get("openrocket_version") != "24.12":
        probs.append(f"{len(rows)} examples in OpenRocket {p.get('openrocket_version')}")
    return probs or f"OpenRocket 24.12 opens all {len(rows)}: mass within {ORK_MASS:.0%}, centre of gravity {ORK_CG:.1%} and of pressure {ORK_CP:.0%} of the length"


@part("signing")
def s1(p):
    probs = _true(p, ("signs_all_three", "verifies_after", "unsigned_said", "no_secret_in_log", "no_secret_in_repo", "bad_certificate_stops"), "signing")
    return probs or "program, engine and installer are signed and looked at again; without a certificate the build says so; no secret in the log or the repository"


@part("mac")
def x1(p):
    probs = [f"{t}: {(p.get('check') or {}).get(t)}" for t in MAC_TARGETS if (p.get("check") or {}).get(t) != "ok"]
    probs += _true(p, ("bundle_config", "engine_paths", "engine_ends_with_app", "workflow_ready"), "mac")
    return probs or "the shell compiles for Apple silicon and Intel; bundle, paths and the end of the engine with the app are ready; the build on a Mac is a step of its own"


def c1():
    text = (ROOT / "docs" / "competitive_v1.0.md").read_text(encoding="utf-8")
    probs = [] if "26.11" in text else ["OpenRocket 26.11 is not named"]
    row = next((ln for ln in text.splitlines() if "| Hybrid motor |" in ln), "")
    if "T32a" not in row:
        probs.append("the hybrid's row does not name the check of its claim")
    return _fail(probs) if probs else (True, "names OpenRocket 26.11; the rows of our own engines name their check")


# ----------------------------------------------------------------------------- repository

@part("unchanged")
def z1(p):
    return _same(p.get("rows") or [], 20, "digests") or f"{len(p['rows'])} digests of files and inputs equal {str(p.get('before_commit'))[:7]}"


@part("api")
def a1(p):
    return _true(p, API_FEATURES, "api") or f"{len(API_FEATURES)} features answered as they should"


def u2(ui):
    if not ui:
        return False, "results/T32a/ui.json not measured yet (tools/t32a/e2e_T32a.cjs)"
    f = ui.get("features") or {}
    probs = [f"{k}: {f.get(k)}" for k in UI_FEATURES if f.get(k) is not True]
    probs += [f"{ui.get(k)} {k.replace('_', ' ')}" for k in ("console_errors", "external_requests", "stray_words") if ui.get(k) != 0]
    for th, c in (ui.get("contrast") or {}).items():
        if not _num(c.get("worst_text")) >= TEXT_CONTRAST or not _num(c.get("worst_line")) >= LINE_CONTRAST:
            probs.append(f"{th}: text {c.get('worst_text')}, lines {c.get('worst_line')}")
    if len(ui.get("contrast") or {}) != 4:
        probs.append("contrast not measured in four themes")
    return _fail(probs) if probs else (True, f"{len(UI_FEATURES)} features shown; 0 console errors, 0 external requests; contrast in four themes")


def u1():
    tests = sorted(str(p) for p in (ROOT / "engine" / "tests" / "unit").glob("test_t32a_*.py"))
    if len(tests) < UNIT_FILES_MIN:
        return False, f"only {len(tests)} T32a test files (>= {UNIT_FILES_MIN})"
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *tests], capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=str(ROOT / "engine")),
                       cwd=str(ROOT), encoding="utf-8", errors="replace")
    tail = pytest_summary(p.stdout)
    return p.returncode == 0 and "passed" in tail and not any(w in tail for w in ("skipped", "error", "failed")), tail


def q1():
    plan, probs = (ROOT / "PLAN.md").read_text(encoding="utf-8"), []
    probs += [f"PLAN row '{r}' is not frozen at T32a" for r in PLAN_ROWS if "frozen at T32a" not in next((ln for ln in plan.splitlines() if ln.startswith("| " + r)), "")]
    if not re.search(r"^\| T32b \|", plan, re.M):
        probs.append("the owner's hand check has no row T32b")
    if not list((ROOT / "docs" / "adr").glob("ADR-037*.md")):
        probs.append("ADR-037 missing")
    for f in ("NOTICE.md", "docs/licences.md"):
        if ROCKETPY not in (ROOT / f).read_text(encoding="utf-8"):
            probs.append(f"{f} does not name RocketPy {ROCKETPY}")
        if "platformdirs" not in (ROOT / f).read_text(encoding="utf-8"):                                               # the package it brings along
            probs.append(f"{f} does not name platformdirs")
    return _fail(probs) if probs else (True, f"{len(PLAN_ROWS)} PLAN rows frozen at T32a, T32b named, ADR-037, licences")


def h1(eng):
    from run_T32a import stale
    old = stale(eng or {})
    return (not old and bool(eng)), ("every part was measured on this code" if eng and not old else f"measured on other code: {', '.join(old) or 'nothing measured'}")


# 32a on the machines that it is made for (ADR-037 decision 32): measured by tools/ci/public on GitHub's Windows and Mac machines, kept in results/T32a/windows and results/T32a/mac
ON_WINDOWS = (d1, d2, d3, d4, m1, m2, m3, r1, r2, n1, b1, b2, b3, p1, p2, p3, p4, t1, t2, t3, f1, f2, f3, f4, f5, i1, o1, o2, z1, a1)
MACS = ("arm64", "x86_64")


def w1():
    """Every measured part is a Windows machine's (engine.json; signing and mac use Linux tools), where "as before" compares with the code before T32a on that same machine; signtool; the pages in the installed app."""
    win, sign, ui = load("engine.json"), load("windows/signing.json"), load("windows/ui.json")
    if not win or not sign or not ui:
        return False, "results/T32a: engine.json, windows/signing.json or windows/ui.json is missing"
    bad = []
    for fn in ON_WINDOWS:
        try:
            ok, msg = fn(win)
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"{type(exc).__name__}: {exc}"
        if ok is not True:
            bad.append(f"{fn.__name__.upper()}: {msg}")
    bad += [f"{k}: {p.get('source')!r}" for k, p in win.items() if isinstance(p, dict) and k not in ("signing", "mac", "ci") and p.get("source") != "github-windows"]
    bad += _true(sign, ("from_a_file", "from_the_store", "wrong_password_stops", "password_never_shown", "changed_file_noticed"), "signtool")
    ok, msg = u2(ui)
    bad += [] if ok is True else [f"U2: {msg}"]
    return _fail(bad) if bad else (True, f"{len(ON_WINDOWS)} measured checks, the page run in the installed app, and Windows' own signtool {sign.get('signtool')} with a certificate from a file and from the store")


def x2():
    """The built app on both kinds of Mac. How near the examples' results come to the stored ones is said, not judged: the plan has no limit for it."""
    bad, said = [], []
    for m in MACS:
        app, ex, pages = (load(f"mac/{m}/{n}.json") or {} for n in ("check", "examples", "pages"))
        bad += _true(app, ("signature_holds", "engine_in_the_app", "page_shown"), m)
        bad += [f"{m}: {app.get('left_after_kill')} engine processes left"] if app.get("left_after_kill") != 0 else []
        bad += [f"{m}: pages {pages.get(k)}" for k in ("errors", "problems") if pages.get(k) != []] + ([] if len(pages.get("tabs") or []) >= 100 else [f"{m}: {len(pages.get('tabs') or [])} tabs walked"])
        rows, over = ex.get("rows") or [], ex.get("not_the_same") or []
        bad += [f"{m}: {len(rows)} examples"] if len(rows) != EXAMPLES else []
        bad += [f"{m} {r['example']}: {r['wrong']}" for r in rows if r["wrong"]]
        said.append(f"{m}: starts in {(app.get('start_ms') or 0) / 1000:.1f} s, {len(pages.get('tabs') or [])} tabs, {len(rows) - len(over)} of {len(rows)} examples within {100 * (ex.get('limit_rel') or 0):g} % of the stored results"
                    + "".join(f" ({r['example']}: {r['worst']} {100 * r['worst_rel']:.2f} %)" for r in rows if r["example"] in over))
    return _fail(bad) if bad else (True, "; ".join(said))


def checks(eng, ui):
    E = lambda f: (lambda: f(eng))  # noqa: E731
    return [
        ("D1 supersonic drag of ARCAS (AER-02)", E(d1)), ("D2 wave drag against exact theory", E(d2)), ("D3 no step in the drag curve", E(d3)), ("D4 square and rounded as before", E(d4)),
        ("M1 own engines fly (HYB-06, LIQ-18)", E(m1)), ("M2 directly and through .eng", E(m2)), ("M3 centres of gravity", E(m3)),
        ("R1 impact without a parachute (verify_T15 B1)", E(r1)), ("R2 rail exit", E(r2)), ("N1 burn rates (PRP-02)", E(n1)),
        ("B1 a board that does everything right (FLT-25)", E(b1)), ("B2 wrong boards", E(b2)), ("B3 the stream goes on", E(b3)),
        ("P1 plugin runs without scatter (FLT-16)", E(p1)), ("P2 the same bits again", E(p2)), ("P3 refusals", E(p3)), ("P4 without plugins as before", E(p4)),
        ("T1 tank against the published test (verify_T19 B1)", E(t1)), ("T2 balances", E(t2)), ("T3 equilibrium tank as before", E(t3)),
        ("F1 turbulent friction (CFD-01)", E(f1)), ("F2 law of the wall", E(f2)), ("F3 32-bit against 64-bit", E(f3)), ("F4 Euler and laminar as before", E(f4)), ("F5 turbulent nozzle", E(f5)),
        ("I1 igniter (SOL-16)", E(i1)), ("O1 .ork read back (DES-13)", E(o1)), ("O2 .ork in OpenRocket 24.12", E(o2)), ("S1 signing", E(s1)), ("X1 Mac", E(x1)), ("X2 built on two Macs", x2), ("W1 on Windows", w1), ("C1 comparison", c1),
        ("Z1 older projects as before", E(z1)), ("A1 API", E(a1)), ("U2 page run", lambda: u2(ui)), ("U1 unit tests", u1), ("Q1 plan, ADR, licences", q1), ("H1 results current", E(h1)),
    ]


def load(name: str):
    try:
        return json.loads((OUT / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def main() -> int:
    eng, ui, failed = load("engine.json"), load("ui.json"), 0
    for label, fn in checks(eng, ui):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        failed += ok is not True
        print(f"[{'PASS' if ok is True else 'FAIL'}] {label}: {msg}", flush=True)
    print(f"verify_T32a: FAIL ({failed} failed)" if failed else "verify_T32a: PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
