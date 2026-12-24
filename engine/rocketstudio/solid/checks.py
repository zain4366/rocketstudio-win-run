"""Reference motors and the comparisons the T8 checks are built from (verify_T8, the V-SOL
validation cases, the unit tests and tools/run_T8.py all call these, so one definition of each
number exists). Nothing here is used by the app at run time.

Published hand calculations (R. Nakka, Experimental Rocketry Web Site, pages read 2026-11-11):
  nakka-bates-kn     "Rocket Motor Design Charts - Chamber Pressure", nakka-rocketry.net/design1.html,
                     Example 2: BATES, 3 segments, OD 75 mm, core 22 mm, length 100 mm, throat 13 mm.
                     Printed: Ab initial 44 960 mm2, max 49 890 mm2 at x = 9.33 mm, final 33 220 mm2;
                     At 133 mm2; Kn 338, 375, 250.
  nakka-kn250-knsu   "Solid Rocket Motor Theory - Two-phase Flow", Example 2,
                     nakka-rocketry.net/th_2phf_ex2.htm: KNSU, Kn 250, throat 12.0 mm, k 1.133,
                     R 197.9 J/kg-K, To 1720 K, density 1890 kg/m3, a 0.0665 in/s/psi^n, n 0.319,
                     exit at 101.3 kPa. Printed: chamber pressure 6.52 MPa, thrust 1202 N.
  nakka-kn350-knsb   "Solid Rocket Motor Theory - Chamber Pressure", Worked Example 8,
                     nakka-rocketry.net/articles/thr_example8.pdf: KNSB, Kn 350, density 1841 kg/m3,
                     k 1.136, To 1600 K, M 39.86 kg/kmol, a 3.907 mm/s/MPa^n, n 0.535 (3.79 to
                     7.03 MPa). Printed: chamber pressure 5 951 425 Pa.
The pressure examples are reproduced with an end-burning grain (constant burning area, so Kn is
the stated value for the whole burn) and the classic quasi-steady solution (`transients` off),
which is the equation the examples evaluate by hand.
"""

from __future__ import annotations

import math
from typing import Any, Mapping

import numpy as np

from ..propellants import ideal
from . import ballistics, burnback, grains, module, motor

NAKKA = "R. Nakka, Experimental Rocketry Web Site, "
CITATIONS = {
    "nakka-bates-kn": NAKKA + "'Rocket Motor Design Charts - Chamber Pressure', nakka-rocketry.net/design1.html, Example 2 (BATES, KNSB)",
    "nakka-kn250-knsu": NAKKA + "'Solid Rocket Motor Theory - Two-phase Flow', Example 2, nakka-rocketry.net/th_2phf_ex2.htm",
    "nakka-kn350-knsb": NAKKA + "'Solid Rocket Motor Theory - Chamber Pressure', Worked Example 8, nakka-rocketry.net/articles/thr_example8.pdf",
}
PSI = 6894.757293168
DEMO_REFERENCE = {"Tc_K": 1600.0, "M_kg_mol": 0.03986, "gamma": 1.136, "pc_Pa": 5.95e6,
                  "source": CITATIONS["nakka-kn350-knsb"] + " (KNSB: k, To, M)"}
SIGMA_DEMO = 0.002         # 1/K, a typical magnitude for demonstrations only (no published value for KNSB)


def demo_propellant(sigma: float | None = SIGMA_DEMO, viscosity: float | None = None) -> dict[str, Any]:
    """KNSB by entered reference values (so no thermochemistry engine is needed) with the library
    burn-rate law."""
    p: dict[str, Any] = {"name": "KNSB (reference values)", "reference": dict(DEMO_REFERENCE), "density_kg_m3": 1841.0,
                         "burn_rate": {"library_id": "KNSB (Nakka)"}}
    if sigma is not None:
        p["burn_rate"]["sigma_p_per_K"] = sigma
    if viscosity is not None:
        p["viscosity_Pa_s"] = viscosity
    return p


def bates(od=0.075, core=0.022, length=0.1, n=3, **inh) -> list[dict]:
    return [{"shape": "bates", "outer_diameter_m": od, "length_m": length, "core_diameter_m": core,
             "inhibited": dict(inh)} for _ in range(n)]


SHAPE_EXAMPLES: dict[str, dict[str, Any]] = {
    "bates": {"shape": "bates", "outer_diameter_m": 0.075, "length_m": 0.1, "core_diameter_m": 0.022},
    "tubular": {"shape": "tubular", "outer_diameter_m": 0.075, "length_m": 0.2, "core_diameter_m": 0.03},
    "star": {"shape": "star", "outer_diameter_m": 0.075, "length_m": 0.15, "points": 6, "tip_radius_m": 0.022, "valley_radius_m": 0.009},
    "finocyl": {"shape": "finocyl", "outer_diameter_m": 0.075, "length_m": 0.15, "core_diameter_m": 0.02, "fins": 6,
                "fin_width_m": 0.004, "fin_length_m": 0.012},
    "moon": {"shape": "moon", "outer_diameter_m": 0.075, "length_m": 0.15, "core_diameter_m": 0.02, "core_offset_m": 0.015},
    "c_slot": {"shape": "c_slot", "outer_diameter_m": 0.075, "length_m": 0.15, "slot_width_m": 0.006, "slot_offset_m": 0.005},
    "slotted": {"shape": "slotted", "outer_diameter_m": 0.075, "length_m": 0.15, "slots": 4, "slot_width_m": 0.005,
                "slot_length_m": 0.025, "core_diameter_m": 0.0},
    "end_burner": {"shape": "end_burner", "outer_diameter_m": 0.075, "length_m": 0.1},
    "rod_tube": {"shape": "rod_tube", "outer_diameter_m": 0.075, "length_m": 0.2, "core_diameter_m": 0.05, "rod_diameter_m": 0.03,
                 "support_diameter_m": 0.006},
    "custom": {"shape": "custom", "outer_diameter_m": 0.075, "length_m": 0.15,
               "polygons": [[[-0.012, -0.008], [0.012, -0.008], [0.012, 0.008], [-0.012, 0.008]]]},
}
KN_CASES = (("BATES 75/22", "bates", SHAPE_EXAMPLES["bates"]),
            ("BATES 54/30", "bates", {"shape": "bates", "outer_diameter_m": 0.054, "length_m": 0.09, "core_diameter_m": 0.030}),
            ("Rod and tube 75/50/30", "rod_tube", SHAPE_EXAMPLES["rod_tube"]))


def demo_motors() -> dict[str, dict[str, Any]]:
    """Motors for the convergence and impulse checks (inputs of the solid module)."""
    nz = {"throat_diameter_m": 0.014, "exit_diameter_m": 0.014 * math.sqrt(8.0)}
    return {
        "BATES x3": {"propellant": demo_propellant(), "segments": bates(), "nozzle": dict(nz)},
        "Finocyl": {"propellant": demo_propellant(), "segments": [dict(SHAPE_EXAMPLES["finocyl"], length_m=0.3)],
                    "nozzle": {"throat_diameter_m": 0.012, "exit_diameter_m": 0.012 * math.sqrt(8.0)}},
        "Moon": {"propellant": demo_propellant(), "segments": [dict(SHAPE_EXAMPLES["moon"], length_m=0.3)],
                 "nozzle": {"throat_diameter_m": 0.0085, "exit_diameter_m": 0.0085 * math.sqrt(8.0)}},
        "Star": {"propellant": demo_propellant(), "segments": [dict(SHAPE_EXAMPLES["star"], length_m=0.3)],
                 "nozzle": {"throat_diameter_m": 0.011, "exit_diameter_m": 0.011 * math.sqrt(8.0)}},
        "Rod and tube": {"propellant": demo_propellant(), "segments": [dict(SHAPE_EXAMPLES["rod_tube"])],
                         "nozzle": {"throat_diameter_m": 0.019, "exit_diameter_m": 0.019 * math.sqrt(8.0)}},
        "Tubular": {"propellant": demo_propellant(), "segments": [dict(SHAPE_EXAMPLES["tubular"])],
                    "nozzle": {"throat_diameter_m": 0.0105, "exit_diameter_m": 0.0105 * math.sqrt(8.0)}},
        "End burner": {"propellant": demo_propellant(), "segments": [dict(SHAPE_EXAMPLES["end_burner"])],
                       "nozzle": {"throat_diameter_m": 0.0045, "exit_diameter_m": 0.0045 * math.sqrt(8.0)},
                       "free_volume_m3": 2.0e-5},
    }


CONVERGENCE_MOTORS = ("BATES x3", "Finocyl", "Moon", "Star")
IMPULSE_MOTORS = ("BATES x3", "Rod and tube", "Tubular", "End burner")     # grains without slivers


def solve(inputs: Mapping[str, Any], settings: Mapping[str, Any] | None = None, ctx: Any = None):
    """Validated solve of solid module inputs; returns the SolverOutput."""
    return module.solve(module.SolidInputs.model_validate(dict(inputs)), {}, dict(settings or {}), ctx)


def kn_vs_analytic(seg: Mapping[str, Any], map_size: int = burnback.MAP_DEFAULT, backend: str = "auto",
                   points: int = 200, web_fraction: float = 0.98) -> dict[str, Any]:
    """Burning area of a closed-form shape through the fast-marching path against its formula
    (Kn differs from burning area only by the throat area). Points within 1.5 map cells of a
    web where a surface burns out are left out: the map can place that step only to a cell."""
    burnback.clear_cache()
    tm = burnback.segment_table(seg, map_size=map_size, force_map=True, backend=backend)
    ta = burnback.segment_table(seg)
    h = seg["outer_diameter_m"] / (map_size - 5)
    w = np.linspace(0.0, web_fraction * ta.web_burnout, points)
    keep = np.ones_like(w, dtype=bool)
    for b in ta.cs.breaks:
        keep &= np.abs(w - b) > 1.5 * h
    a_map, a_ref = tm.burning_area(w)[keep], ta.burning_area(w)[keep]
    rel = np.abs(a_map - a_ref) / a_ref
    return {"path": tm.cs.path, "backend": tm.cs.backend, "map": map_size, "points": int(keep.sum()),
            "web_fraction": web_fraction, "max_rel": float(rel.max()), "mean_rel": float(rel.mean()),
            "closure": tm.cs.closure, "web": w[keep].tolist(), "area_map": a_map.tolist(), "area_analytic": a_ref.tolist()}


def backend_agreement(seg: Mapping[str, Any], map_size: int = burnback.MAP_DEFAULT, points: int = 200) -> float:
    """Largest relative difference in burning area between scikit-fmm and our own fast marching."""
    out = []
    ta = burnback.segment_table(seg, map_size=map_size, force_map=True, backend="own")
    w = np.linspace(0.0, 0.95 * ta.web_burnout, points)
    for b in ("own", "scikit-fmm"):
        burnback.clear_cache()
        out.append(burnback.segment_table(seg, map_size=map_size, force_map=True, backend=b).burning_area(w))
    return float(np.max(np.abs(out[0] - out[1]) / np.maximum(out[1], 1e-300)))


def _end_burner_motor(kn: float, throat: float, reference: dict, density: float, law_id: str, eps: float,
                      ambient: float) -> dict[str, Any]:
    return {"propellant": {"reference": reference, "density_kg_m3": density, "burn_rate": {"library_id": law_id},
                           "thermo_pressure_Pa": reference["pc_Pa"]},
            "segments": [{"shape": "end_burner", "outer_diameter_m": throat * math.sqrt(kn), "length_m": 0.05}],
            "nozzle": {"throat_diameter_m": throat, "exit_diameter_m": throat * math.sqrt(eps), "half_angle_rad": 0.0},
            "ambient_p_Pa": ambient}


def hand_calculations() -> list[dict[str, Any]]:
    """The three published examples: rows of (quantity, ours, published)."""
    out = []
    # --- BATES Kn (geometry only)
    geo = burnback.motor_geometry(bates(), web_steps=1000)
    At = 0.25 * math.pi * 0.013 ** 2
    ab = geo.burning_area
    live = ab > 0
    k = int(ab.argmax())
    out.append({"id": "nakka-bates-kn", "citation": CITATIONS["nakka-bates-kn"], "rows": [
        {"quantity": "burning area, initial, mm2", "ours": float(ab[0]) * 1e6, "published": 44960.0},
        {"quantity": "burning area, maximum, mm2", "ours": float(ab[k]) * 1e6, "published": 49890.0},
        {"quantity": "burning area, final, mm2", "ours": float(ab[live][-1]) * 1e6, "published": 33220.0},
        {"quantity": "regression at maximum, mm", "ours": float(geo.w[k]) * 1e3, "published": 9.33},
        {"quantity": "Kn initial", "ours": float(ab[0] / At), "published": 338.0},
        {"quantity": "Kn maximum", "ours": float(ab[k] / At), "published": 375.0},
        {"quantity": "Kn final", "ours": float(ab[live][-1] / At), "published": 250.0}]})
    # --- KNSU, Kn 250: chamber pressure and thrust
    g, pa, p_pub = 1.133, 101300.0, 6.52e6
    eps = ideal.area_ratio(ideal.mach_from_pressure_ratio(pa / p_pub, g), g)
    ref = {"Tc_K": 1720.0, "M_kg_mol": ideal.R_UNIVERSAL / 197.9, "gamma": g, "pc_Pa": p_pub,
           "source": CITATIONS["nakka-kn250-knsu"] + " (k, R, To)"}
    r = solve(_end_burner_motor(250.0, 0.012, ref, 1890.0, "KNSU (Nakka)", eps, pa), {"transients": False}).values["nominal"]
    out.append({"id": "nakka-kn250-knsu", "citation": CITATIONS["nakka-kn250-knsu"], "rows": [
        {"quantity": "chamber pressure, Pa", "ours": r["pc_max_Pa"], "published": p_pub},
        {"quantity": "thrust, N", "ours": r["peak_thrust_N"], "published": 1202.0}]})
    # --- KNSB, Kn 350: chamber pressure with the burn rate picked by pressure range
    ref = {"Tc_K": 1600.0, "M_kg_mol": 0.03986, "gamma": 1.136, "pc_Pa": 5.95e6, "source": CITATIONS["nakka-kn350-knsb"] + " (k, To, M)"}
    v = solve(_end_burner_motor(350.0, 0.010, ref, 1841.0, "KNSB (Nakka)", 8.0, 101325.0), {"transients": False}).values
    out.append({"id": "nakka-kn350-knsb", "citation": CITATIONS["nakka-kn350-knsb"], "rows": [
        {"quantity": "chamber pressure, Pa", "ours": v["nominal"]["pc_max_Pa"], "published": 5951425.0}],
        "range_used_Pa": [x for x in v["burn_rate"]["ranges"] if x["p_min_Pa"] <= v["nominal"]["pc_max_Pa"] < x["p_max_Pa"]]})
    for e in out:
        for row in e["rows"]:
            row["rel"] = abs(row["ours"] - row["published"]) / abs(row["published"])
    return out


def impulse_row(name: str, inputs: Mapping[str, Any], transients: bool, settings: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Vacuum impulse from the thrust curve against c* x Cf,vac x geometric propellant mass."""
    n = solve(inputs, dict(settings or {}, transients=transients)).values["nominal"]
    ref = n["cstar_effective_m_s"] * n["cf_vac_delivered"] * n["propellant_mass_kg"]
    return {"motor": name, "transients": transients, "it_vac_Ns": n["total_impulse_vac_Ns"], "cstar_m_s": n["cstar_effective_m_s"],
            "cf_vac": n["cf_vac_delivered"], "m_prop_geometry_kg": n["propellant_mass_kg"], "mass_expelled_kg": n["mass_expelled_kg"],
            "rel": abs(n["total_impulse_vac_Ns"] - ref) / ref}


def convergence_row(name: str, inputs: Mapping[str, Any], key: str, coarse: int, fine: int, base: Mapping[str, Any] | None = None) -> dict[str, Any]:
    its = []
    for val in (coarse, fine):
        burnback.clear_cache()
        its.append(solve(inputs, dict(base or {}, **{key: val})).values["nominal"]["total_impulse_Ns"])
    return {"motor": name, "coarse": coarse, "fine": fine, "it_coarse_Ns": its[0], "it_fine_Ns": its[1],
            "rel": abs(its[1] - its[0]) / its[1]}


def cancel_samples(kind: str, samples: int = 5, backend: str = "auto", map_size: int = burnback.MAP_DEFAULT,
                   seed: int = 8, max_tries: int = 40) -> dict[str, Any]:
    """Cancel latency of a burnback map ("burnback": a finocyl at the default map size, a fresh
    geometry each time so the cache cannot answer) or a sizing run ("sizing") as jobs: the
    cancel is sent after a random delay within the job's run time; latency is the time from the
    cancel request to the job reaching a terminal state. Runs that finish before the cancel
    lands are not samples."""
    import random
    import time

    from ..core import jobs
    from . import jobs as solid_jobs
    rng = random.Random(seed)
    jm = jobs.JobManager(max_workers=1)
    out: dict[str, Any] = {"cancel_ms": [], "ended": None, "result_stored": False, "finished_before_cancel": 0,
                           "backend": None, "map_size": map_size}

    def params(i: int) -> tuple[Any, dict]:
        if kind == "burnback":
            seg = dict(SHAPE_EXAMPLES["finocyl"], core_diameter_m=0.02 + 1e-5 * (i + 1))
            m = {"propellant": demo_propellant(), "segments": [seg, dict(seg, length_m=0.1)],
                 "nozzle": {"throat_diameter_m": 0.012, "exit_diameter_m": 0.034}}
            return solid_jobs.job_simulate, {"inputs": m, "settings": {"map_size": map_size, "fmm_backend": backend}}
        t = {"total_impulse_Ns": 2000.0 + i, "burn_time_s": 2.0, "max_pc_Pa": 6.0e6, "grain_od_m": 0.070}
        return solid_jobs.job_size, {"inputs": {"propellant": demo_propellant(), "sizing": t}, "settings": {}}

    fn, p = params(-1)
    t0 = time.perf_counter()
    jm.wait(jm.submit(f"solid.{kind}", fn, **p), timeout=600)
    full = time.perf_counter() - t0
    out["full_run_s"] = full
    from . import fmm as fmm_mod
    out["backend"] = fmm_mod.resolve_backend(backend) if kind == "burnback" else None
    i = 0
    while len(out["cancel_ms"]) < samples and i < max_tries:
        burnback.clear_cache()
        fn, p = params(i)
        i += 1
        jid = jm.submit(f"solid.{kind}", fn, **p)
        time.sleep(rng.uniform(0.05, 0.8) * full)
        tc = time.perf_counter()
        if not jm.cancel(jid):
            out["finished_before_cancel"] += 1
            jm.wait(jid, timeout=600)
            continue
        job = jm.wait(jid, timeout=600)
        dt = (time.perf_counter() - tc) * 1e3
        if job.state == "done":
            out["finished_before_cancel"] += 1
            continue
        out["cancel_ms"].append(dt)
        out["ended"] = job.state
        out["result_stored"] = out["result_stored"] or job.result is not None
    jm.shutdown() if hasattr(jm, "shutdown") else None
    return out
