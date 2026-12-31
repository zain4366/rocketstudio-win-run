"""verify_T26: the liquid engine engine (PLAN 11 T26 "Checks first"; PLAN 8.16; ADR-029).

Run with the engine venv's Python (tools/verify_T26.ps1). Reads what tools/run_T26.py measured (results/T26/engine.json); runs the repository checks
and the unit tests itself. The liquid pages are T27: there is no page check here.

The published numbers stand in this file, in the units they were printed in, and the errors are worked out here: the measurement only hands over what the
engine answered, so it cannot grade itself. Every threshold was written in the commit "T26: checks", before any engine code (ADR-029). Never loosened
(PLAN 11.0 rule 4).

Checks
  L1  Apollo lunar module ascent engine (V-LIQ-01): Isp, flows, throat, exit and tanks from thrust, Pc, O/F and area ratio, against NASA's numbers
  L2  Huzel and Huang, NASA SP-125, sample calculations (1-2) and (1-3) (V-LIQ-02), within HH_TOL
  L3  one sizing target at a time (LIQ-02): the engine found from each of the five targets is the same engine (TARGET_TOL)
  L4  the coupled chamber, injector and feed solve (LIQ-03): converged on every design, mass balance <= MASS_TOL; a design that cannot run says so
  L5  injector, feed budget, tanks and pressurant (LIQ-05, 06, 10, STR-03) against formulas worked out here (HAND_TOL)
  H1  regenerative cooling (LIQ-14): the RL10A-3-3A jacket (V-LIQ-03), coolant temperature rise against the engine test, wall and flux against three
      published predictions
  H2  regenerative cooling (LIQ-14): NASA Lewis channel-wall cylinder at its throat (V-LIQ-04)
  H3  heat balance of the channel march and its convergence with the number of stations
  H4  film cooling (LIQ-15): the published formulas evaluated here, no film = no change, more film = cooler wall and less Isp
  C1  pumps and turbines (LIQ-17): pump power = rho g H Q / eta and turbine power = pump power, at every solved point of all five cycles
  C2  published cycle power balances (V-LIQ-05): the RL10A-3-3A cycle table and the MIT expander example, within CYCLE_TOL
  C3  published engines (V-LIQ-06): RL10A-3-3A on the test stand (expander), J-2 and F-1 (gas generator)
  C4  a cycle that cannot balance is refused with the reason; the screening label on every cycle; no turbomachinery geometry in any answer
  S1  acoustic modes and chugging (LIQ-12) against closed forms worked out here, for a liquid engine and a hybrid motor
  S2  separation flags (LIQ-07) are the nozzle module's own; expansion named rightly at five altitudes
  M1  dry mass (LIQ-16): within a factor of MASS_FACTOR of three published engines, and in the vehicle mass budget (DES-14) with its label
  A1  every route and command in API_FEATURES answered as it should
  V1  the golden cases V-LIQ-01 to V-LIQ-07 pass
  Z1  projects from before T26: saved bytes, input hashes and solved values equal the code before T26, bit for bit
  P1  time of one full solve
  K1  no network module in the new code
  Q2  PLAN rows frozen at T26; ADR-029; each case has its source.md; no product name in results/T26
  U1  T26 unit tests: 0 failed, 0 skipped
  H   results current: the code hash in results/T26/metrics.json equals the hash of the code now

Prints one line per check and "verify_T26: PASS" only if all pass.
"""

from __future__ import annotations

import ast
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "T26"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

# ---- units of the printed numbers
LBF, LB, PSI, IN, FT, RANKINE = 4.4482216152605, 0.45359237, 6894.757293168361, 0.0254, 0.3048, 5.0 / 9.0
FT3, HP, BTU_LB, ATM, G0 = FT ** 3, 745.6998715822702, 2326.0, 101325.0, 9.80665
BTU_S_IN2 = 1055.05585262 / IN ** 2

# ---- published numbers and thresholds (written in "T26: checks", before any engine code; ADR-029; never loosened, PLAN 11.0 rule 4)
# L1: {quantity: (published value in SI, relative tolerance)}; sources in validation/cases/V-LIQ-01/source.md
LM_REF = {
    "isp_vac_s": (311.8, 0.03),                                   # Apollo 16 evaluation, MSC-07230 suppl. 3
    "mdot_oxidizer_kg_s": (6.9 * LB, 0.03), "mdot_fuel_kg_s": (4.3 * LB, 0.03),      # LM-9 handbook, MP-2
    "throat_area_m2": (16.44 * IN ** 2, 0.05),                    # the handbook's Pc is 120 psia, flights measured 122 to 124: the area carries that
    "exit_diameter_m": (31.0 * IN, 0.05),
    "oxidizer_tank_volume_m3": (36.0 * FT3, 0.03), "fuel_tank_volume_m3": (36.0 * FT3, 0.03),
    "helium_bottle_mass_kg": (6.5 * LB, 0.03)}
LM_HELIUM_LOADED_KG = 13.0 * LB                                    # must lie between the isothermal and the adiabatic estimate
# L2: NASA SP-125 as printed; the actual vacuum thrust (108,500 lb) does not follow from its own printed Isp and flow and is left out (source.md)
HH_TOL = 0.01
HH_REF = {
    "cstar_ideal_m_s": 5830 * FT, "cstar_m_s": 5650 * FT, "cf_ideal_sl": 1.5918, "cf_ideal_vac": 1.7682, "cf_sl": 1.566, "cf_vac": 1.7424, "isp_ideal_sl_s": 288.4,
    "isp_ideal_vac_s": 319.6, "isp_sl_s": 275.0, "isp_vac_s": 306.0, "thrust_sl_N": 99200 * LBF, "throat_area_m2": 63.4 * IN ** 2, "exit_area_m2": 760.8 * IN ** 2,
    "pe_Pa": 9.85 * PSI, "te_K": 3025 * RANKINE, "mach_exit": 3.43, "throat_p_Pa": 564 * PSI, "throat_t_K": 5945 * RANKINE}
TARGETS = ("vacuum_thrust", "mass_flow", "throat_diameter", "injector", "tank_pressure")
TARGET_TOL = 1e-6
MASS_TOL = 0.001                  # PLAN T26: mass balance <= 0.1 %
DESIGNS_MIN = 24
PAIRS_MIN = 6
HAND_TOL = 1e-9
INJECTOR_ELEMENTS = ("doublet", "like_doublet", "triplet", "showerhead", "pintle", "coaxial_swirl")
PRESSURANT_TOL = 0.01             # the pressurant's mass against a tank emptied in small steps here
# H1: coolant rise against the engine test; wall and flux against the mean of the three published predictions (Figures D4, D5 of TM-107318)
RL10_DT_K = (439.32 - 58.0) * RANKINE
RL10_DT_TOL = 0.15                # the report: predictions good to 10 to 20 %, engines differ by about 10 % among themselves
RL10_WALL_K = (2050 + 2000 + 1870) / 3 * RANKINE
RL10_WALL_TOL = 0.15              # the three predictions are 9 % apart
RL10_FLUX = (20.8 + 19.0 + 19.8) / 3 * BTU_S_IN2
RL10_FLUX_TOL = 0.20
# H2: throat of the 72-channel cylinder (TM X-73665; CR-165241 Fig. 17; TM-105679)
LEWIS_WALL_K, LEWIS_WALL_TOL = 778.0, 0.15
LEWIS_FLUX, LEWIS_FLUX_TOL = 54.0e6, 0.20
HEAT_BALANCE_TOL = 0.001
STATIONS_TOL = 0.01               # stations doubled: wall temperature, coolant rise, heat load
FILM_TOL = 1e-9
FILM_FRACTIONS = (0.0, 0.02, 0.05, 0.10)
# C1
CYCLES = ("gas_generator", "expander", "expander_bleed", "staged_combustion", "electric_pump")
CYCLE_POINTS_MIN = 30             # at least 5 of each cycle
POWER_TOL = 0.001                 # PLAN T26: turbine power = pump power <= 0.1 %
IDENTITY_TOL = 1e-9
# C2: <= 5 % (PLAN T26). Table 6.1.1 of TM-107318; torque x speed gives the powers. MIT 16.512 lecture 25, expander example
CYCLE_TOL = 0.05
RPM = math.pi / 30.0
RL10_TABLE = {
    "fuel_pump_1_W": 645.5 * LBF * IN * 31494 * RPM, "fuel_pump_2_W": 700.7 * LBF * IN * 31494 * RPM, "oxidizer_pump_W": 529.1 * LBF * IN * 12598 * RPM,
    "turbine_W": 1577.8 * LBF * IN * 31494 * RPM, "turbine_work_J_kg": 92.02 * BTU_LB, "turbine_pressure_ratio": 1.402, "turbine_exit_K": 360.9 * RANKINE,
    "fuel_pump_discharge_Pa": 1067.3 * PSI}
MIT_TABLE = {"injector_pressure_max_Pa": 78.0 * ATM, "turbine_pressure_ratio_at_max": 2.68}
# C3: the engine on the stand (CR-190786, run 2.01), five throttle and mixture settings: (turbine inlet = venturi inlet less 17.1 psi, fuel pump discharge), psia
RL10_TEST = {"TP1": (800.45, 1061.4), "TP2": (808.56, 1068.9), "TP3": (839.5, 1112.5), "TP4": (860.85, 1143.1), "TP5": (817.10, 1076.9)}
RL10_TEST_TOL = 0.05
GG_REF = {                       # SP-8107 Tables II and III
    "J-2": {"fuel_pump_W": (7977 * HP, 0.05), "oxidizer_pump_W": (2358 * HP, 0.05), "turbine_flow_kg_s": (7.0 * LB, 0.10), "fuel_turbine_pressure_ratio": (7.3, 0.10),
            "oxidizer_turbine_pressure_ratio": (2.5, 0.10), "mdot_oxidizer_kg_s": (460.4 * LB, 0.05), "mdot_fuel_kg_s": (83.6 * LB, 0.05)},
    "F-1": {"fuel_pump_W": (22100 * HP, 0.05), "oxidizer_pump_W": (30200 * HP, 0.05), "turbine_W": (52900 * HP, 0.05), "turbine_flow_kg_s": (171.8 * LB, 0.10)}}
CYCLE_LABEL = "screening: not turbomachinery design"
GEOMETRY_WORDS = ("impeller", "blade", "stator", "volute", "inducer", "diffuser")
# S1
CHUG_TOL = 0.001
BESSEL = {"1T": 1.8411837813406593, "1R": 3.8317059702075125}
# S2
EXPANSION = ("overexpanded", "underexpanded")
# M1: published dry weights (lb): LM-9 handbook 200, J-2 3480 (Saturn V), RL10A-3-3A 310
MASS_FACTOR = 2.0
MASS_REF_KG = {"LM ascent": 200 * LB, "RL10A-3-3A": 310 * LB, "J-2": 3480 * LB}
MASS_LABEL = "rough estimate"
API_FEATURES = ("options", "defaults_solve", "solve_stores_result", "evaluate_changes_nothing", "contour_drawn", "heat_table", "cycle_compare", "stability_liquid", "stability_hybrid",
                "budget_row", "bad_input_refused", "missing_propellant_property_refused", "no_convergence_named", "screening_labels", "agent_reads_result", "cli_solve", "undo_restores",
                "report_section", "nozzle_reads_liquid")
GOLDEN_CASES = tuple(f"V-LIQ-0{i}" for i in range(1, 8))
EXAMPLES = ("knsb-dual-deploy", "l1-generic-h", "l2-generic-j", "l3-generic-m", "rocketpy-valetudo", "three-stage-model")
BEFORE_RESULTS_MIN = 8
FULL_SOLVE_S = 15.0               # regenerative cooling, film, cycle, tanks, stability, coupled solve; median of three
NET_MODULES = ("socket", "urllib", "http.client", "requests", "ftplib", "smtplib", "ssl", "websocket", "aiohttp", "httpx")
ENGINE_SOURCES = ("laptop", "cloud", "github-windows")
RUN_HINT = "tools/run_T26.py engine"
PLAN_ROWS = ("Liquid engine performance (LIQ-01…04, LIQ-07)", "Coupled solve and feed (LIQ-03, LIQ-05, LIQ-06, LIQ-10)", "Regenerative and film cooling (LIQ-08, LIQ-14, LIQ-15)",
             "Turbopump cycles (LIQ-17)", "Combustion stability screening (LIQ-12)", "Engine dry mass (LIQ-16)")
UNIT_FILES_MIN = 6


def load(rel: str, base: Path = OUT):
    p = base / rel
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except ValueError:
        return None


def _num(x) -> float:
    if isinstance(x, bool):
        return math.nan
    try:
        return float(x)
    except (TypeError, ValueError):
        return math.nan


def _le(x, tol: float) -> bool:
    """x is a finite number with |x| <= tol (a missing number is not)."""
    v = _num(x)
    return math.isfinite(v) and abs(v) <= tol


def _fail(probs: list[str], n: int = 4):
    return False, "; ".join(probs[:n]) + (f" (+{len(probs) - n} more)" if len(probs) > n else "")


def need(eng, part: str, sources=ENGINE_SOURCES):
    if not eng:
        return None, f"results/T26/engine.json not measured yet ({RUN_HINT})"
    if eng.get("source") not in sources:
        return None, f"engine.json measured in {eng.get('source')!r}, not one of {', '.join(sources)}"
    p = eng.get(part)
    if not p:
        return None, f"engine.json has no '{part}' ({RUN_HINT})"
    if isinstance(p, dict) and p.get("error"):
        return None, f"{part} failed: {str(p['error'])[:200]}"
    return p, ""


def against(ours: dict, refs: dict, tol: float | None = None, where: str = "") -> tuple[list[str], str, float]:
    """(problems, the worst row's text, its error over its tolerance). refs: {quantity: value} with tol, or {quantity: (value, tol)}."""
    probs, worst, share = [], "", -1.0
    for k, r in refs.items():
        ref, t = r if isinstance(r, tuple) else (r, tol)
        v = _num((ours or {}).get(k))
        e = v / ref - 1.0
        if not _le(e, t):
            probs.append(f"{where}{k} {(ours or {}).get(k)} against {ref:.5g} ({e * 100:+.2f} %, allowed {t * 100:g} %)")
        elif abs(e) / t > share:
            worst, share = f"{where}{k} {e * 100:+.2f} % of {t * 100:g} % allowed", abs(e) / t
    return probs, worst, share


# ----------------------------------------------------------------------------- performance and sizing

def l1(eng):
    p, why = need(eng, "lm")
    if p is None:
        return False, why
    o = p.get("ours") or {}
    probs, worst, _ = against(o, LM_REF)
    lo, hi = _num(o.get("helium_isothermal_kg")), _num(o.get("helium_adiabatic_kg"))
    if not lo <= LM_HELIUM_LOADED_KG <= hi:
        probs.append(f"the {LM_HELIUM_LOADED_KG:.2f} kg of helium loaded are not between the isothermal {o.get('helium_isothermal_kg')} and the adiabatic {o.get('helium_adiabatic_kg')} estimate")
    if probs:
        return _fail(probs)
    return True, f"{len(LM_REF)} numbers, worst {worst}; Isp {o['isp_vac_s']:.1f} s (published 311.8); helium loaded lies between the two estimates ({lo:.1f} to {hi:.1f} kg)"


def l2(eng):
    p, why = need(eng, "huzel_huang")
    if p is None:
        return False, why
    probs, worst, _ = against(p.get("ours") or {}, HH_REF, HH_TOL)
    if probs:
        return _fail(probs)
    return True, f"{len(HH_REF)} printed numbers, worst {worst}"


def l3(eng):
    p, why = need(eng, "targets")
    if p is None:
        return False, why
    rows, probs, worst = p.get("rows") or [], [], 0.0
    for d in sorted({r.get("design") for r in rows} | set()):
        for t in TARGETS:
            r = next((x for x in rows if x.get("design") == d and x.get("target") == t), None)
            if not r:
                probs.append(f"{d}: no engine from {t}")
            elif not (_le(r.get("worst_rel"), TARGET_TOL) and _num(r.get("compared")) >= 10):
                probs.append(f"{d} from {t}: {r.get('worst_what')} off by {r.get('worst_rel')} ({r.get('compared')} compared)")
            else:
                worst = max(worst, abs(_num(r["worst_rel"])))
    if len({r.get("design") for r in rows}) < 3:
        probs.append(f"{len({r.get('design') for r in rows})} designs (>= 3)")
    if probs:
        return _fail(probs)
    return True, f"{len({r['design'] for r in rows})} designs, each found from {len(TARGETS)} targets: worst {worst:.1e} (<= {TARGET_TOL:g})"


def l4(eng):
    """The balance is worked out here: what leaves through the throat (Pc At / c*) against what the injector lets in."""
    p, why = need(eng, "coupled")
    if p is None:
        return False, why
    rows, probs, worst = p.get("rows") or [], [], 0.0
    if len(rows) < DESIGNS_MIN:
        probs.append(f"{len(rows)} designs (>= {DESIGNS_MIN})")
    if len({r.get("pair") for r in rows}) < PAIRS_MIN:
        probs.append(f"{len({r.get('pair') for r in rows})} propellant pairs (>= {PAIRS_MIN})")
    if not any(abs(_num(r.get("pc_Pa")) / _num(r.get("pc_design_Pa")) - 1.0) > 0.02 for r in rows):
        probs.append("no design away from its design point: the solve was not asked to move")
    for r in rows:
        if r.get("converged") is not True:
            probs.append(f"{r.get('design')}: not converged")
            continue
        flow_in = _num(r.get("mdot_oxidizer_kg_s")) + _num(r.get("mdot_fuel_kg_s"))
        e = _num(r.get("pc_Pa")) * _num(r.get("throat_area_m2")) / _num(r.get("cstar_m_s")) / flow_in - 1.0
        if not _le(e, MASS_TOL):
            probs.append(f"{r.get('design')}: mass balance {e}")
        else:
            worst = max(worst, abs(e))
        for s in ("oxidizer", "fuel"):                             # the tank's pressure is used up exactly between the tank and the chamber
            q = (r.get("pressure_chain") or {}).get(s) or []
            if len(q) < 3 or not _le(sum(map(_num, q)) / _num(r.get(f"{s}_tank_Pa")) - 1.0, MASS_TOL):
                probs.append(f"{r.get('design')}: {s} pressures do not add up to the tank")
    bad = p.get("refused") or []
    for want in ("tank_below_chamber", "no_flow_split"):
        x = next((b for b in bad if b.get("case") == want), None) or {}
        if not (x.get("status") == "not_converged" or x.get("code")) or not x.get("message"):
            probs.append(f"{want}: not refused with a reason ({x})")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} designs of {len({r['pair'] for r in rows})} propellant pairs converged: mass balance worst {worst:.1e} (<= {MASS_TOL:g}); two impossible feeds refused"


def l5(eng):
    p, why = need(eng, "hardware")
    if p is None:
        return False, why
    probs, n = [], 0
    inj = {r.get("element"): r for r in p.get("injector") or []}
    for el in INJECTOR_ELEMENTS:
        r = inj.get(el)
        if not r:
            probs.append(f"{el}: not sized")
            continue
        for s in r.get("streams") or []:
            m = _num(s.get("cd")) * _num(s.get("orifices")) * math.pi / 4.0 * _num(s.get("diameter_m")) ** 2 * math.sqrt(2.0 * _num(s.get("density_kg_m3")) * _num(s.get("dp_Pa"))) \
                if not s.get("area_m2") else _num(s.get("cd")) * _num(s.get("area_m2")) * math.sqrt(2.0 * _num(s.get("density_kg_m3")) * _num(s.get("dp_Pa")))
            n += 1
            if not _le(m / _num(s.get("mdot_kg_s")) - 1.0, HAND_TOL):
                probs.append(f"{el} {s.get('stream')}: flow {m} against {s.get('mdot_kg_s')}")
        a, b = (r.get("streams") or [{}, {}])[:2]
        ratio = _num(a.get("mdot_kg_s")) * _num(a.get("velocity_m_s")) / (_num(b.get("mdot_kg_s")) * _num(b.get("velocity_m_s")))
        n += 1
        if not _le(ratio / _num(r.get("momentum_ratio_ox_fuel")) - 1.0, HAND_TOL):
            probs.append(f"{el}: momentum ratio {r.get('momentum_ratio_ox_fuel')} against {ratio}")
    for r in p.get("packing") or []:                               # orifices on a ring: the web left between two neighbours
        web = 2.0 * _num(r.get("ring_radius_m")) * math.sin(math.pi / _num(r.get("on_ring"))) - _num(r.get("diameter_m"))
        n += 1
        if not _le(web - _num(r.get("ligament_m")), 1e-12) or r.get("warned") is not (web < _num(r.get("needed_m"))):
            probs.append(f"packing {r.get('case')}: web {web} against {r.get('ligament_m')}, warned {r.get('warned')}")
    if {r.get("warned") for r in p.get("packing") or []} != {True, False}:
        probs.append("the packing check never warned, or always did")
    for r in p.get("valves") or []:                                # Q[gpm] = Cv sqrt(dp[psi] / SG)
        gpm = _num(r.get("mdot_kg_s")) / _num(r.get("density_kg_m3")) / 6.30901964e-5
        dp = (gpm / _num(r.get("cv"))) ** 2 * _num(r.get("density_kg_m3")) / 999.016 * PSI
        n += 1
        if not _le(dp / _num(r.get("dp_Pa")) - 1.0, 1e-6):
            probs.append(f"valve Cv {r.get('cv')}: {r.get('dp_Pa')} Pa against {dp}")
    for r in p.get("tanks") or []:
        v = _num(r.get("propellant_kg")) / _num(r.get("density_kg_m3")) / (1.0 - _num(r.get("ullage_fraction")))
        t = {"cylinder": 1.0, "sphere": 0.5}.get(r.get("shape"), math.nan) * _num(r.get("meop_Pa")) * _num(r.get("radius_m")) * _num(r.get("safety_factor")) / _num(r.get("strength_Pa"))
        n += 2
        if not _le(v / _num(r.get("volume_m3")) - 1.0, HAND_TOL) or not _le(t / _num(r.get("wall_required_m")) - 1.0, HAND_TOL):
            probs.append(f"tank {r.get('case')}: volume {r.get('volume_m3')} against {v}, wall {r.get('wall_required_m')} against {t}")
    if len(p.get("valves") or []) < 3 or len(p.get("tanks") or []) < 2 or len(p.get("packing") or []) < 2:
        probs.append("too few valves, tanks or packings measured")
    for r in p.get("pressurant") or []:
        n += 1
        ref = helium_steps(r) if r.get("mode") == "regulated" else blowdown(r)
        if not _le(_num(r.get("answer")) / ref - 1.0, PRESSURANT_TOL):
            probs.append(f"pressurant {r.get('case')}: {r.get('answer')} against {ref}")
    if {r.get("mode") for r in p.get("pressurant") or []} != {"regulated", "blowdown"}:
        probs.append("pressurant: regulated and blowdown were not both measured")
    if probs:
        return _fail(probs)
    return True, f"{n} numbers of {len(inj)} injector elements, valves, tanks and pressurants agree with the formulas worked out here"


def helium_steps(r: dict, steps: int = 4000) -> float:
    """Regulated pressurant, ideal gas: the bottle is emptied in small steps. The gas left in the bottle expands without heat ("adiabatic") or at one temperature
    ("isothermal"); the gas that left it keeps the enthalpy it had, at the tank's pressure. The bottle's gas at the start, kg, that just fills the tank."""
    R, g, T0, p0, p_end, pt, V = (_num(r.get(k)) for k in ("gas_R", "gas_gamma", "temperature_K", "bottle_Pa", "bottle_end_Pa", "tank_Pa", "volume_m3"))
    # per kg of gas at the start: volume filled at tank pressure
    filled, m = 0.0, 1.0
    for i in range(steps):
        p1 = p0 + (p_end - p0) * (i + 1) / steps
        x = p1 / p0
        m1 = x ** (1.0 / g) if r.get("bottle") == "adiabatic" else x
        T = T0 * (0.5 * (p1 + p0 + (p_end - p0) * i / steps) / p0) ** ((g - 1.0) / g) if r.get("bottle") == "adiabatic" else T0
        filled += (m - m1) * R * T / pt
        m = m1
    return V / filled


def blowdown(r: dict) -> float:
    """Pressure at the end of a blowdown: gas of one mass expanding from the first to the last ullage volume."""
    n = _num(r.get("gas_gamma")) if r.get("bottle") == "adiabatic" else 1.0
    return _num(r.get("start_Pa")) * (_num(r.get("ullage_start_m3")) / _num(r.get("ullage_end_m3"))) ** n


# ----------------------------------------------------------------------------- cooling

def h1(eng):
    p, why = need(eng, "rl10_jacket")
    if p is None:
        return False, why
    o = p.get("ours") or {}
    probs, worst, _ = against(o, {"coolant_rise_K": (RL10_DT_K, RL10_DT_TOL), "wall_max_K": (RL10_WALL_K, RL10_WALL_TOL), "flux_max_W_m2": (RL10_FLUX, RL10_FLUX_TOL)})
    if o.get("fitted_factor") != 1.0:
        probs.append(f"a fitted factor of {o.get('fitted_factor')} was used: the equation is judged as published")
    if probs:
        return _fail(probs)
    return True, (f"coolant rise {o['coolant_rise_K']:.0f} K (test {RL10_DT_K:.0f}), hottest wall {o['wall_max_K']:.0f} K (published predictions {RL10_WALL_K:.0f}), "
                  f"greatest flux {o['flux_max_W_m2'] / 1e6:.1f} MW/m2 ({RL10_FLUX / 1e6:.1f}); worst {worst}; jacket pressure drop {_num(o.get('pressure_drop_Pa')) / PSI:.0f} psi (test 226, not judged)")


def h2(eng):
    p, why = need(eng, "lewis_cylinder")
    if p is None:
        return False, why
    o = p.get("ours") or {}
    probs, worst, _ = against(o, {"wall_K": (LEWIS_WALL_K, LEWIS_WALL_TOL), "flux_W_m2": (LEWIS_FLUX, LEWIS_FLUX_TOL)})
    if probs:
        return _fail(probs)
    return True, f"throat wall {o['wall_K']:.0f} K (published 778), flux {o['flux_W_m2'] / 1e6:.1f} MW/m2 (54); worst {worst}"


def h3(eng):
    p, why = need(eng, "cooling_numerics")
    if p is None:
        return False, why
    rows, probs, wb, ws = p.get("rows") or [], [], 0.0, 0.0
    if len(rows) < 3:
        probs.append(f"{len(rows)} cooled chambers (>= 3)")
    for r in rows:
        e = _num(r.get("heat_from_flux_W")) / _num(r.get("heat_into_coolant_W")) - 1.0
        if not _le(e, HEAT_BALANCE_TOL):
            probs.append(f"{r.get('case')}: heat balance {e}")
        else:
            wb = max(wb, abs(e))
        for k in ("wall_max_K", "coolant_rise_K", "heat_into_coolant_W"):
            s = _num(r.get(k)) / _num((r.get("doubled") or {}).get(k)) - 1.0
            if not _le(s, STATIONS_TOL):
                probs.append(f"{r.get('case')}: {k} moves by {s} with twice the stations")
            else:
                ws = max(ws, abs(s))
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} chambers: heat balance worst {wb:.1e} (<= {HEAT_BALANCE_TOL:g}); stations doubled worst {ws * 100:.2f} % (<= {STATIONS_TOL * 100:g} %)"


def film_effectiveness(r: dict) -> float:
    """NASA SP-8124, Appendix A: entrainment flow ratio and effectiveness, for a film injected as gas."""
    psi = _num(r.get("entrainment_fraction")) * _num(r.get("effective_distance_m")) / _num(r.get("injection_radius_m"))
    ratio = (1.0 - _num(r.get("fraction"))) / _num(r.get("fraction")) * (2.0 * psi - psi * psi)
    if ratio < 0.06:
        return 1.0
    shape = 0.758 if ratio > 1.4 else 1.0 / 1.06 + (0.758 - 1.0 / 1.06) * (ratio - 0.06) / (1.4 - 0.06)
    return min(1.0, 1.0 / (shape * (1.0 + ratio)))


def h4(eng):
    p, why = need(eng, "film")
    if p is None:
        return False, why
    probs, pts, rows = [], p.get("points") or [], p.get("rows") or []
    if len(pts) < 12 or not any(_num(r.get("effectiveness")) < 0.5 for r in pts) or not any(_num(r.get("effectiveness")) > 0.9 for r in pts):
        probs.append(f"{len(pts)} points of the film's effectiveness (>= 12, from below 0.5 to above 0.9)")
    for r in pts:
        if not _le(film_effectiveness(r) - _num(r.get("effectiveness")), FILM_TOL):
            probs.append(f"effectiveness {r.get('effectiveness')} against {film_effectiveness(r)} at {r.get('effective_distance_m')} m")
    if tuple(r.get("fraction") for r in rows) != FILM_FRACTIONS:
        probs.append(f"film fractions {[r.get('fraction') for r in rows]}")
    for a, b in zip(rows, rows[1:]):
        for k in ("wall_max_K", "heat_load_W", "isp_vac_s"):
            if not _num(b.get(k)) < _num(a.get(k)):
                probs.append(f"{k} does not fall from {a.get('fraction')} to {b.get('fraction')} of film")
    if p.get("zero_film_identical") is not True:
        probs.append("a film of zero changes the answer")
    if p.get("labelled") is not True:
        probs.append("the film's numbers are not labelled screening")
    if probs:
        return _fail(probs)
    return True, f"{len(pts)} points equal the published formulas; {FILM_FRACTIONS[-1] * 100:g} % of film: wall {rows[0]['wall_max_K']:.0f} to {rows[-1]['wall_max_K']:.0f} K, Isp {rows[0]['isp_vac_s']:.1f} to {rows[-1]['isp_vac_s']:.1f} s"


# ----------------------------------------------------------------------------- turbopump cycles

def c1(eng):
    p, why = need(eng, "cycles")
    if p is None:
        return False, why
    rows, probs, wi, wp = p.get("rows") or [], [], 0.0, 0.0
    if len(rows) < CYCLE_POINTS_MIN:
        probs.append(f"{len(rows)} solved points (>= {CYCLE_POINTS_MIN})")
    for c in CYCLES:
        if sum(r.get("cycle") == c for r in rows) < 5:
            probs.append(f"{c}: {sum(r.get('cycle') == c for r in rows)} points (>= 5)")
    for r in rows:
        where, total = f"{r.get('cycle')} {r.get('case')}", 0.0
        for q in r.get("pumps") or []:
            w = _num(q.get("density_kg_m3")) * G0 * _num(q.get("head_m")) * _num(q.get("volume_flow_m3_s")) / _num(q.get("efficiency"))
            total += _num(q.get("power_W"))
            if not _le(w / _num(q.get("power_W")) - 1.0, IDENTITY_TOL) or not _num(q.get("power_W")) > 0:
                probs.append(f"{where}: {q.get('name')} power {q.get('power_W')} against {w}")
            else:
                wi = max(wi, abs(w / q["power_W"] - 1.0))
        if len(r.get("pumps") or []) < 2:
            probs.append(f"{where}: {len(r.get('pumps') or [])} pumps")
        drive = sum(_num(t.get("mdot_kg_s")) * _num(t.get("work_J_kg")) for t in r.get("turbines") or []) * _num(r.get("mechanical_efficiency")) if r.get("cycle") != "electric_pump" \
            else _num(r.get("battery_power_W")) * _num(r.get("electric_efficiency"))
        if not _le(drive / total - 1.0, POWER_TOL):
            probs.append(f"{where}: drive {drive} W against pumps {total} W")
        else:
            wp = max(wp, abs(drive / total - 1.0))
        if r.get("cycle") == "gas_generator" and not _num(r.get("isp_loss_s")) > 0:
            probs.append(f"{where}: no Isp loss ({r.get('isp_loss_s')})")
        if r.get("cycle") == "electric_pump" and not _num(r.get("battery_mass_kg")) > 0:
            probs.append(f"{where}: no battery mass")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} points of {len(CYCLES)} cycles: pump power identity worst {wi:.1e} (<= {IDENTITY_TOL:g}), turbine against pumps worst {wp:.1e} (<= {POWER_TOL:g})"


def c2(eng):
    p, why = need(eng, "published_cycles")
    if p is None:
        return False, why
    a, wa, sa = against(p.get("rl10_table") or {}, RL10_TABLE, CYCLE_TOL, "RL10 ")
    b, wb, sb = against(p.get("mit_expander") or {}, MIT_TABLE, CYCLE_TOL, "MIT ")
    if a or b:
        return _fail(a + b)
    return True, f"{len(RL10_TABLE)} numbers of the RL10A-3-3A cycle table and {len(MIT_TABLE)} of the MIT example, worst {wa if sa > sb else wb}"


def c3(eng):
    p, why = need(eng, "published_engines")
    if p is None:
        return False, why
    probs, best = [], ("", -1.0)
    for tp, (venturi, discharge) in RL10_TEST.items():
        q, w, s = against((p.get("rl10_test") or {}).get(tp) or {}, {"turbine_inlet_Pa": (venturi - 17.1) * PSI, "fuel_pump_discharge_Pa": discharge * PSI}, RL10_TEST_TOL, f"RL10 {tp} ")
        probs += q
        best = max(best, (w, s), key=lambda x: x[1])
    for e, ref in GG_REF.items():
        q, w, s = against(p.get(e) or {}, ref, where=f"{e} ")
        probs += q
        best = max(best, (w, s), key=lambda x: x[1])
    if probs:
        return _fail(probs)
    return True, f"RL10A-3-3A at {len(RL10_TEST)} test points, J-2 and F-1: worst {best[0]}"


def c4(eng):
    p, why = need(eng, "cycle_limits")
    if p is None:
        return False, why
    probs = []
    for c in ("expander_too_much_pressure", "gas_generator_no_drop", "staged_too_much_pressure"):
        x = (p.get("refused") or {}).get(c) or {}
        if not (x.get("code") and x.get("message") and x.get("fix")):
            probs.append(f"{c}: not refused with a reason and a way out ({x})")
    for c in CYCLES:
        if (p.get("labels") or {}).get(c) != CYCLE_LABEL:
            probs.append(f"{c}: label {(p.get('labels') or {}).get(c)!r}")
    words = [w for w in GEOMETRY_WORDS if w in str(p.get("keys") or "").lower()]
    if not p.get("keys") or words:
        probs.append(f"turbomachinery geometry in an answer: {words or 'no keys recorded'}")
    if probs:
        return _fail(probs)
    return True, f"3 impossible cycles refused with a reason; '{CYCLE_LABEL}' on all {len(CYCLES)}; no turbomachinery geometry among {len(p['keys'])} keys"


# ----------------------------------------------------------------------------- stability, separation, mass

def chug_limit(ratio: float) -> float:
    """1 + s t + K exp(-s d) = 0 with one dead time d and gas residence time t: at the limit w t = sqrt(K^2 - 1), w d = pi - atan(w t). d / t at the limit for K > 1."""
    w = math.sqrt(ratio * ratio - 1.0)
    return (math.pi - math.atan(w)) / w


def s1(eng):
    p, why = need(eng, "stability")
    if p is None:
        return False, why
    probs, n = [], 0
    kinds = set()
    for r in p.get("modes") or []:
        kinds.add(r.get("motor"))
        a, d, length = _num(r.get("sound_speed_m_s")), _num(r.get("diameter_m")), _num(r.get("length_m"))
        for m, f in (("1L", a / (2.0 * length)), ("1T", BESSEL["1T"] * a / (math.pi * d)), ("1R", BESSEL["1R"] * a / (math.pi * d))):
            n += 1
            if not _le(_num((r.get("modes_Hz") or {}).get(m)) / f - 1.0, HAND_TOL):
                probs.append(f"{r.get('case')} {m}: {(r.get('modes_Hz') or {}).get(m)} Hz against {f}")
    if kinds != {"liquid", "hybrid"}:
        probs.append(f"modes measured for {sorted(map(str, kinds))}, not for a liquid engine and a hybrid motor")
    chug = p.get("chug") or []
    if len(chug) < 6:
        probs.append(f"{len(chug)} chugging limits (>= 6)")
    for r in chug:
        n += 1
        if not _le(_num(r.get("dead_over_residence")) / chug_limit(_num(r.get("gain"))) - 1.0, CHUG_TOL):
            probs.append(f"chug gain {r.get('gain')}: limit {r.get('dead_over_residence')} against {chug_limit(_num(r.get('gain')))}")
    for k in ("stable_when_gain_below_one", "low_injector_drop_flagged", "coupling_flagged", "labelled", "hybrid_result_unchanged"):
        if p.get(k) is not True:
            probs.append(f"{k}: {p.get(k)}")
    if probs:
        return _fail(probs)
    return True, f"{n} frequencies and limits agree with the closed forms (modes {HAND_TOL:g}, chugging {CHUG_TOL:g}); liquid and hybrid; flags as they should be"


def s2(eng):
    p, why = need(eng, "separation")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    if len(rows) < 5:
        probs.append(f"{len(rows)} altitudes (>= 5)")
    for r in rows:
        want = "overexpanded" if _num(r.get("pe_Pa")) < _num(r.get("pa_Pa")) else "underexpanded"
        if r.get("expansion") != want:
            probs.append(f"{r.get('altitude_m')} m: {r.get('expansion')}, not {want}")
        if r.get("summerfield") is not (_num(r.get("pe_Pa")) < 0.4 * _num(r.get("pa_Pa"))):
            probs.append(f"{r.get('altitude_m')} m: Summerfield {r.get('summerfield')}")
        if r.get("schmucker") is not (_num(r.get("pe_Pa")) < (1.88 * _num(r.get("mach_exit")) - 1.0) ** -0.64 * _num(r.get("pa_Pa"))):
            probs.append(f"{r.get('altitude_m')} m: Schmucker {r.get('schmucker')}")
    if {r.get("summerfield") for r in rows} != {True, False} or {r.get("expansion") for r in rows} != set(EXPANSION):
        probs.append("the altitudes do not show both answers")
    if probs:
        return _fail(probs)
    return True, f"{len(rows)} altitudes: expansion, Summerfield and Schmucker flags as worked out here"


def m1(eng):
    p, why = need(eng, "dry_mass")
    if p is None:
        return False, why
    probs, said = [], []
    for e, ref in MASS_REF_KG.items():
        v = _num((p.get("engines") or {}).get(e))
        if not 1.0 / MASS_FACTOR <= v / ref <= MASS_FACTOR:
            probs.append(f"{e}: {v} kg against {ref:.0f} kg")
        else:
            said.append(f"{e} {v:.0f} kg (published {ref:.0f})")
    if not _le(sum(_num(x) for x in (p.get("parts_kg") or [math.nan])) / _num(p.get("total_kg")) - 1.0, HAND_TOL):
        probs.append(f"the parts add up to {sum(_num(x) for x in p.get('parts_kg') or [])}, not {p.get('total_kg')}")
    b = p.get("budget") or {}
    if not (_le(_num(b.get("row_kg")) / _num(p.get("total_kg")) - 1.0, HAND_TOL) and _le((_num(b.get("mass_after_kg")) - _num(b.get("mass_before_kg"))) / _num(b.get("row_kg")) - 1.0, HAND_TOL)):
        probs.append(f"the vehicle's budget does not take the engine up: {b}")
    if b.get("label") != MASS_LABEL or b.get("off_when_not_chosen") is not True:
        probs.append(f"budget label {b.get('label')!r}, off when not chosen {b.get('off_when_not_chosen')}")
    if probs:
        return _fail(probs)
    return True, "; ".join(said) + f"; in the vehicle's budget as '{MASS_LABEL}'"


# ----------------------------------------------------------------------------- app and repository

def a1(eng):
    p, why = need(eng, "api")
    if p is None:
        return False, why
    probs = [f"{f}: {p.get(f)}" for f in API_FEATURES if p.get(f) is not True]
    if probs:
        return _fail(probs)
    return True, f"{len(API_FEATURES)} features answered"


def v1(eng):
    p, why = need(eng, "golden")
    if p is None:
        return False, why
    rows = {r.get("case"): r for r in p.get("rows") or []}
    probs = [f"{c}: {(rows.get(c) or {}).get('status')} {(rows.get(c) or {}).get('summary', '')}" for c in GOLDEN_CASES if (rows.get(c) or {}).get("status") != "pass"]
    if probs:
        return _fail(probs)
    return True, f"{GOLDEN_CASES[0]} to {GOLDEN_CASES[-1]} pass"


def z1(eng):
    p, why = need(eng, "unchanged")
    if p is None:
        return False, why
    rows, probs = p.get("rows") or [], []
    if not re.fullmatch(r"[0-9a-f]{40}", str(p.get("before_commit"))):
        probs.append("the commit compared with is not recorded")
    solved = [r for r in rows if r.get("what") == "result"]
    if len(solved) < BEFORE_RESULTS_MIN or not any("hybrid" in str(r.get("case")) for r in solved):
        probs.append(f"{len(solved)} solved results (>= {BEFORE_RESULTS_MIN}, with a hybrid)")
    for c in EXAMPLES:
        for k in ("input_hash", "file", "budget"):
            if not any(r.get("case") == c and r.get("what") == k for r in rows):
                probs.append(f"{c} {k}: not compared")
    probs += [f"{r.get('case')} {r.get('what')}: differs" for r in rows if not r.get("before") or r.get("before") != r.get("now")]
    if probs:
        return _fail(probs)
    return True, f"{len(EXAMPLES)} projects and {len(solved)} results, {len(rows)} digests equal {p['before_commit'][:7]}"


def p1(eng):
    p, why = need(eng, "speed")
    if p is None:
        return False, why
    v, on = _num(p.get("full_solve_s")), p.get("switched_on") or []
    missing = [k for k in ("regenerative", "film", "cycle", "tanks", "stability", "coupled") if k not in on]
    return 0 < v <= FULL_SOLVE_S and not missing, f"{v:.2f} s for a full solve (<= {FULL_SOLVE_S:g} s)" + (f"; without {', '.join(missing)}" if missing else "")


def new_code(root: Path) -> list[Path]:
    pkg = root / "engine" / "rocketstudio"
    return sorted((pkg / "liquid").glob("*.py")) + [pkg / "api" / "t26.py"]


def k1(root: Path = ROOT):
    probs, files = [], new_code(root)
    if len(files) < 8:
        probs.append(f"{len(files)} new engine files (>= 8)")
    for f in files:
        if not f.is_file():
            probs.append(f"{f.name} missing")
            continue
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else ([node.module] if isinstance(node, ast.ImportFrom) and node.module and node.level == 0 else [])
            probs += [f"{f.name} imports {nm}" for nm in names if any(nm == m or nm.startswith(m + ".") for m in NET_MODULES)]
    if probs:
        return _fail(probs)
    return True, f"{len(files)} engine files import no network module"


def q2(root: Path = ROOT):
    probs = []
    lines = (root / "PLAN.md").read_text(encoding="utf-8").splitlines()
    for row in PLAN_ROWS:
        if "frozen at T26" not in next((ln for ln in lines if ln.startswith("| " + row)), ""):
            probs.append(f"PLAN row '{row}' is not frozen at T26")
    if not list((root / "docs" / "adr").glob("ADR-029*.md")):
        probs.append("ADR-029 missing")
    for c in GOLDEN_CASES:
        f = root / "validation" / "cases" / c / "source.md"
        if not f.is_file() or "Citation:" not in f.read_text(encoding="utf-8"):
            probs.append(f"{c}: source.md without a citation")
    try:
        app = json.loads((root / "shared" / "constants.json").read_text(encoding="utf-8")).get("APP_NAME")
    except (OSError, ValueError):
        app = None
    out = root / "results" / "T26"
    for f in (out.rglob("*") if out.is_dir() else []):
        if f.is_file() and f.suffix.lower() in (".json", ".md", ".txt", ".csv", ".jsonl") and app and app in f.read_text(encoding="utf-8", errors="replace"):
            probs.append(f"APP_NAME in {f.relative_to(root).as_posix()} (verify_T0 C4)")
    if probs:
        return _fail(probs)
    return True, f"{len(PLAN_ROWS)} PLAN rows frozen at T26; ADR-029; {len(GOLDEN_CASES)} cases with their sources"


def pytest_summary(out: str) -> str:
    """pytest's own last line. NASA CEA writes its warnings through a buffer of its own that is emptied when the program ends, after that line."""
    lines = out.strip().splitlines()
    return next((ln for ln in reversed(lines) if re.search(r"\b\d+ (passed|failed|errors?|skipped)\b.* in [\d.]+s", ln)), lines[-1] if lines else "(no output)")


def u1():
    unit = ROOT / "engine" / "tests" / "unit"
    tests = sorted(str(p) for p in unit.glob("test_t26_*.py"))
    if len(tests) < UNIT_FILES_MIN:
        return False, f"only {len(tests)} T26 test files (>= {UNIT_FILES_MIN})"
    env = dict(os.environ, PYTHONPATH=str(ROOT / "engine"))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", *tests, str(ROOT / "tools" / "t26" / "test_verify_T26.py")],
                       capture_output=True, text=True, env=env, cwd=str(ROOT), encoding="utf-8", errors="replace")
    (OUT / "logs").mkdir(parents=True, exist_ok=True)
    (OUT / "logs" / "pytest_t26.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    tail = pytest_summary(p.stdout)
    return p.returncode == 0 and "passed" in tail and not any(w in tail for w in ("skipped", "error", "failed")), tail


def h_current(m):
    from run_T26 import code_hash
    if not m:
        return False, f"results/T26/metrics.json missing ({RUN_HINT})"
    now = code_hash()
    same = m.get("code_hash") == now
    return same, f"metrics {str(m.get('code_hash'))[:12]} vs code {now[:12]}" + ("" if same else f" (stale: re-run; {RUN_HINT})")


def checks(eng, m):
    return [
        ("L1 Apollo LM ascent engine (V-LIQ-01)", lambda: l1(eng)),
        ("L2 Huzel and Huang sample calculations (V-LIQ-02)", lambda: l2(eng)),
        ("L3 one sizing target at a time (LIQ-02)", lambda: l3(eng)),
        ("L4 coupled solve and mass balance (LIQ-03)", lambda: l4(eng)),
        ("L5 injector, feed, tanks, pressurant (LIQ-05, 06, 10, STR-03)", lambda: l5(eng)),
        ("H1 RL10A-3-3A cooling jacket (LIQ-14, V-LIQ-03)", lambda: h1(eng)),
        ("H2 NASA Lewis channel-wall cylinder (LIQ-14, V-LIQ-04)", lambda: h2(eng)),
        ("H3 heat balance and station convergence", lambda: h3(eng)),
        ("H4 film cooling (LIQ-15)", lambda: h4(eng)),
        ("C1 pump and turbine power at every point (LIQ-17)", lambda: c1(eng)),
        ("C2 published cycle power balances (LIQ-17, V-LIQ-05)", lambda: c2(eng)),
        ("C3 published expander and gas-generator engines (LIQ-17, V-LIQ-06)", lambda: c3(eng)),
        ("C4 cycle limits, labels, no geometry (LIQ-17, LIQ-09)", lambda: c4(eng)),
        ("S1 acoustic modes and chugging (LIQ-12)", lambda: s1(eng)),
        ("S2 expansion and separation flags (LIQ-07)", lambda: s2(eng)),
        ("M1 dry mass and the vehicle's budget (LIQ-16, DES-14)", lambda: m1(eng)),
        ("A1 API and command line", lambda: a1(eng)),
        ("V1 golden cases", lambda: v1(eng)),
        ("Z1 projects as before T26, bit for bit", lambda: z1(eng)),
        ("P1 time of a full solve", lambda: p1(eng)),
        ("K1 nothing reaches out", k1),
        ("Q2 frozen rows, ADR-029, sources", q2),
        ("U1 T26 unit tests", u1),
        ("H  results current", lambda: h_current(m)),
    ]


def verdict(rows: list[tuple[str, object, str]], eng) -> tuple[str, int]:
    failed = [r[0] for r in rows if r[1] is not True]
    if failed:
        return f"verify_T26: FAIL ({len(failed)} failed)", 1
    return f"verify_T26: PASS (engine: {(eng or {}).get('source')})", 0


def main() -> int:
    eng, m = load("engine.json"), load("metrics.json")
    rows = []
    for label, fn in checks(eng, m):
        try:
            ok, msg = fn()
        except Exception as exc:  # noqa: BLE001 - a crashing check is a failing check
            ok, msg = False, f"check crashed: {type(exc).__name__}: {exc}"
        rows.append((label, ok, msg))
        print(f"[{'PASS' if ok is True else 'FAIL'}] {label}: {msg}", flush=True)
    text, code = verdict(rows, eng)
    print(text)
    return code


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
