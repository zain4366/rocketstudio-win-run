"""Generate data/credibility/methods.json (HLP-07 data) from measured validation results.

Standard library only. Reads results/T1/metrics.json (errors measured on the laptop in T1),
results/T1/cea_grid.json (area ratios of the published-table points) and the case files in
validation/cases/, and writes one method record per thermochemistry method:

  thermo.cea.rocket.shifting        validated: Cantera cases V-THERMO-10..15, SP-125 tables 20, 21
  thermo.cea.rocket.frozen_chamber  validated: Cantera cases 10..14 (KNSB 15 is refused, FR-T1-02)
  thermo.cea.rocket.frozen_throat   estimate: no independent validation (RP-1311 Example 12 only
                                    verifies the wrapper against CEA itself)

Each validation entry carries the reference, the max relative error per quantity, the frozen
tolerance (PLAN 8.3), pass/fail, and the validated range: the propellant definition, the O/F and
chamber-pressure span of the case and its area ratio(s). Later tasks add their methods here (T8 solid,
T9 nozzle, T19 hybrid, T20 test data, T21 Monte Carlo
sensitivity and throat erosion, T30 optimiser, T30a flight computer bench).

Usage:  python tools/make_credibility.py          (write)
        python tools/make_credibility.py --check  (exit 1 if the file differs from a fresh build)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "validation" / "cases"
OUT = ROOT / "data" / "credibility" / "methods.json"
sys.path.insert(0, str(ROOT / "engine"))


def jl(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def propellant_key(props) -> str:
    from rocketstudio.core.credibility import propellant_key as pk  # same function the app uses
    return pk(props)


def build() -> dict:
    m = jl(ROOT / "results" / "T1" / "metrics.json")
    grid = jl(ROOT / "results" / "T1" / "cea_grid.json")
    measured = f"T1, results/T1/metrics.json (report {m['date']}, code hash {m['code_hash'][:12]})"
    cases = {p.parent.name: jl(p) for p in sorted(CASES.glob("V-THERMO-*/case.yaml"))}

    def verification(models: tuple[str, ...]) -> list[str]:
        out = []
        for cid, c in cases.items():
            if c["kind"] == "rp1311_rocket" and c.get("model") in models:
                out.append(cid)
            elif c["kind"] == "rp1311_equilibrium":
                out.append(cid)
        return out

    def cantera_refs(model: str) -> list[dict]:
        refs = []
        for cid, c in cases.items():
            if c["kind"] != "cantera_rocket" or model not in c["grid"]["models"]:
                continue
            rule = (c.get("scope") or {}).get(model)
            if rule and rule.get("rule") == "refused":
                continue
            rows = [r for r in m["cantera_error_table"] if r["id"] == cid and r["model"] == model]
            if not rows:
                continue
            g = c["grid"]
            refs.append({
                "case_id": cid,
                "reference": f"Cantera {m['cantera_version']}, independent HP equilibrium + isentropic "
                             "expansion (tools/thermo_ref/cantera_ref.py)",
                "passed": all(r["pass"] for r in rows),
                "error": {r["quantity"]: r["max_rel"] for r in rows},
                "tolerance": {r["quantity"]: r["tol"] for r in rows},
                "range": {"propellants": [propellant_key(c["cea"]["propellants"])],
                          "of": [min(g["of"]), max(g["of"])], "pc_Pa": [min(g["pc_Pa"]), max(g["pc_Pa"])],
                          "eps": [g["eps"], g["eps"]], "species_options": ["default"]},
                "measured": measured,
            })
        return refs

    def published_refs() -> list[dict]:
        refs = []
        pts = {p["id"]: p["points"] for p in grid["published"]}
        for pub in m["published"]:
            c = cases[pub["id"]]
            err: dict[str, float] = {}
            for row in pub["rows"]:
                for q, v in row["values"].items():
                    if v["rel"] is not None:
                        err[q] = max(err.get(q, 0.0), v["rel"])
            eps = [p["eps"] for p in pts[pub["id"]]]
            ofs = [r["of"] for r in c["rows"]]
            refs.append({
                "case_id": pub["id"],
                "reference": f"{c['citation']['book'].split(',')[0]} et al., NASA SP-125, "
                             f"{pub['citation']}",
                "passed": pub["status"] == "pass",
                "error": err,
                "tolerance": {q: c["tolerance"] for q in err},
                "range": {"propellants": [propellant_key(c["cea"]["propellants"])],
                          "of": [min(ofs), max(ofs)], "pc_Pa": [c["cea"]["pc_Pa"], c["cea"]["pc_Pa"]],
                          "eps": [min(eps), max(eps)], "species_options": ["default"]},
                "measured": measured,
            })
        return refs

    ref = "Gordon & McBride, NASA RP-1311 (1994, 1996) method, NASA CEA (pip package cea, ADR-002)"
    return {
        "schema": "rocketstudio.credibility/1",
        "description": "Credibility data per computing method (HLP-07, PLAN 8.13). Generated by "
                       "tools/make_credibility.py from measured validation results; do not edit by hand.",
        "methods": [
            {"method_id": "thermo.cea.rocket.shifting", "title": "Chemical equilibrium, shifting expansion",
             "module": "thermo", "kind": "validated", "reference": ref,
             "verification": verification(("shifting",)),
             "validation": cantera_refs("shifting") + published_refs(),
             "notes": "Validated range = the propellant definitions, O/F and chamber-pressure spans and "
                      "area ratios of the cases; anything else is OUTSIDE VALIDATED RANGE."},
            {"method_id": "thermo.cea.rocket.frozen_chamber", "title": "Frozen composition from the chamber",
             "module": "thermo", "kind": "validated", "reference": ref,
             "verification": verification(("frozen_chamber",)),
             "validation": cantera_refs("frozen_chamber"),
             "notes": "Refused for propellants with condensed products (FR-T1-02 option A)."},
            {"method_id": "thermo.cea.rocket.frozen_throat", "title": "Frozen composition from the throat",
             "module": "thermo", "kind": "estimate", "reference": ref,
             "verification": verification(("frozen_throat",)),
             "validation": [],
             "notes": "No independent validation case: RP-1311 Example 12 checks the wrapper against "
                      "CEA itself. Shown as ESTIMATE until a validation case exists."},
            # T7 (PRP-06, PRP-08): the fallback tiers and the loss build-up have no validation case,
            # so PLAN 8.13 makes every result of theirs an ESTIMATE.
            {"method_id": "thermo.table.interpolated", "title": "Embedded table, interpolated",
             "module": "thermo", "kind": "estimate",
             "reference": "NASA CEA values stored in data/propellants/tables (each table names its source), "
                          "three-point interpolation in O/F and ln(pc); nozzle by constant-gamma relations matched to "
                          "the table's vacuum thrust coefficient",
             "verification": [], "validation": [],
             "notes": "Used when NASA CEA is not available (PRP-06). No validation case covers the interpolation."},
            {"method_id": "thermo.screening.ideal", "title": "Screening estimate, ideal constant-gamma rocket",
             "module": "thermo", "kind": "estimate",
             "reference": "Ideal rocket relations (Sutton & Biblarz, Rocket Propulsion Elements, 9th ed., chapter 3) "
                          "with reference chamber temperature, molar mass and gamma from the propellant record",
             "verification": [], "validation": [],
             "notes": "Used when neither NASA CEA nor an embedded table covers the propellant (PRP-06). Pressure and "
                      "mixture-ratio dependence of the chamber state are not modelled."},
            {"method_id": "propellants.losses.buildup", "title": "Delivered-performance loss build-up",
             "module": "thermo", "kind": "estimate",
             "reference": "Divergence: Malina (1940); boundary layer, kinetics, two-phase: Landsbaum, Salinas & Leary, "
                          "J. Spacecraft and Rockets 17(5), 1980 (Solid Performance Program correlations); erosion: "
                          "ideal thrust-coefficient relation (data/propellants/loss_methods.json)",
             "verification": [], "validation": [],
             "notes": "Screening correlations fitted to solid motors; no validation case (PRP-08)."},
            # T8 (SOL-05, SOL-06, SOL-07): the solid motor. Code verification by V-SOL-01..03 (analytic
            # burning area, published hand calculations, impulse identity); there is no validation case
            # against measured firings yet (test data arrives in T20), so PLAN 8.13 makes every motor
            # result an ESTIMATE.
            {"method_id": "solid.ballistics.quasi_steady",
             "title": "Solid motor: quasi-steady internal ballistics on fast-marching burnback",
             "module": "solid", "kind": "estimate",
             "reference": "0-D chamber mass balance with r = a p^n by pressure range (Sutton & Biblarz, Rocket Propulsion "
                          "Elements, 9th ed., chapter 12; R. Nakka, 'Solid Rocket Motor Theory - Chamber Pressure'); burnback "
                          "by fast marching on a 2-D port map (Sethian 1996; scikit-fmm); first-order chamber lag, 0-D "
                          "ignition fill and isothermal tail-off",
             "verification": ["V-SOL-01", "V-SOL-02", "V-SOL-03"], "validation": [],
             "notes": "Verified against closed-form burning areas, three published hand calculations and the impulse "
                      "identity; cross-checked against openMotor in development only. No validation against measured "
                      "firings yet (T20), so results are ESTIMATE."},
            {"method_id": "solid.erosive.mukunda_paul", "title": "Erosive-burning screening, Mukunda and Paul",
             "module": "solid", "kind": "estimate",
             "reference": "H. S. Mukunda and P. J. Paul, Universal behaviour in erosive burning of solid propellants, "
                          "Combustion and Flame 109 (1997) 224-236",
             "verification": [], "validation": [],
             "notes": "Screening only: the ratio is reported, chamber pressure is not corrected (SOL-06)."},
            # T21a (SOL-14, SOL-15; ADR-026)
            {"method_id": "solid.ballistics.mixture", "title": "Solid motor: segments of different propellants in one chamber",
             "module": "solid", "kind": "estimate",
             "reference": "Conservation of mass and energy for ideal gas streams of constant heat capacity mixed by mass flow, no reaction between them; "
                          "each propellant burns by its own law at the common pressure (ADR-026 decision 4)",
             "verification": ["V-SOL-14", "verify_T21a S1", "verify_T21a S2", "verify_T21a S3"], "validation": [],
             "notes": "Compared with a separate solution written outside the engine; no published firing of a motor with two propellants that gives both "
                      "propellants' data was found."},
            {"method_id": "solid.core_mach", "title": "Core Mach number of a grain segment and its guidance alert",
             "module": "solid", "kind": "estimate",
             "reference": "Isentropic area-Mach relation at the aft end of each segment; limits 0.50 and 0.70 from C. E. Rogers, High Power Rocketry 36(1), "
                          "January 2005 (editable)",
             "verification": ["V-SOL-15", "verify_T21a M1", "verify_T21a M2"], "validation": [],
             "notes": "One-dimensional and quasi-steady, from the end of ignition to web burnout. The alert is guidance, not a rule."},
            {"method_id": "solid.case.retention", "title": "Case wall and closure retention screening",
             "module": "solid", "kind": "estimate",
             "reference": "Thin-wall and Lame hoop stress; bolt and snap-ring joints loaded in shear (Budynas & Nisbett, "
                          "Shigley's Mechanical Engineering Design); formulas written from memory of the text",
             "verification": [], "validation": [],
             "notes": "Hand formulas without stress concentration; material strengths are entered by the user (SOL-07)."},
            # T32a (SOL-16)
            {"method_id": "solid.igniter", "title": "Igniter charge that fills the free volume with gas",
             "module": "solid", "kind": "estimate",
             "reference": "Equation of state of a burned charge in a closed volume, NASA SP-8051 (1971), section 2.1.4; beside it the empirical rule of "
                          "G. P. Sutton and O. Biblarz, Rocket Propulsion Elements, 9th ed., 2017, chapter 15",
             "verification": ["verify_T32a I1"], "validation": [],
             "notes": "Heat lost to the cold grain is left out. The igniters of seven published motors (Salama, Belal and Abdalla, 2020) held 0.7 to 5 times "
                      "the charge calculated this way. Always an estimate: confirm with a test firing."},
            # T9 (NOZ-01 to NOZ-04): the nozzle designer. Code verification by V-NOZ-01..03 (isentropic
            # tables, the published bell table, the standard atmosphere). The gas and the operating point
            # come from the motor, which is an ESTIMATE, so every nozzle result is an ESTIMATE too.
            {"method_id": "nozzle.contour", "title": "Nozzle contour: cone or parabolic bell",
             "module": "nozzle", "kind": "estimate",
             "reference": "Cone with circular throat arcs and correction factor (1 + cos a)/2; parabolic bell after G. V. R. Rao, "
                          "Approximation of Optimum Thrust Nozzle Contour, ARS Journal 30(6), 1960, with the wall angles and "
                          "correction factors of G. P. Sutton and O. Biblarz, Rocket Propulsion Elements, 7th ed., Table 3-4 "
                          "(data/nozzle/rao_angles.json)",
             "verification": ["V-NOZ-02", "V-NOZ-03"], "validation": [],
             "notes": "The table covers area ratios 10 to 50 and 60 % to 80 % length; outside it the nearest tabulated angles are "
                      "used and flagged. The table was read from web copies of the book, not the book (verified: false in the data)."},
            # T27 (NOZ-01): the two contours without a table; V-MOC-01 closed forms, V-MOC-02 and 03 published nozzles.
            {"method_id": "nozzle.moc", "title": "Nozzle contour by the method of characteristics: truncated ideal contour and minimum-length nozzle",
             "module": "nozzle", "kind": "estimate",
             "reference": "Perfect gas with one gamma, straight sonic line (Ames Research Staff, NACA Report 1135, 1953; J. L. Tuttle and D. H. Blount, NASA RP-1104, 1983); compared with isentropic flow and with two "
                          "published truncated ideal nozzles (R. Stark, dissertation, RWTH Aachen 2010; F. Bakulu et al., arXiv 2007.04704)",
             "verification": ["V-MOC-01", "V-MOC-02", "V-MOC-03", "verify_T27 M4"], "validation": [],
             "notes": "The exit radius of both published nozzles is met within 1 %. The sonic line behind a rounded throat is really curved: the published opening angle comes out about 3 degrees higher. Without a boundary layer: "
                      "a real wall is made wider by its thickness (ADR-030)."},
            {"method_id": "nozzle.quasi1d", "title": "Quasi-one-dimensional isentropic flow, constant gamma",
             "module": "nozzle", "kind": "estimate",
             "reference": "Area-Mach and pressure relations of a perfect gas (Ames Research Staff, Equations, Tables, and Charts "
                          "for Compressible Flow, NACA Report 1135, 1953); gamma from the motor's combustion properties",
             "verification": ["V-NOZ-01"], "validation": [],
             "notes": "One gamma for the whole nozzle; no boundary layer, two-phase flow or chemistry along the nozzle."},
            {"method_id": "nozzle.screening", "title": "Flow-separation screening: Summerfield and Schmucker",
             "module": "nozzle", "kind": "estimate",
             "reference": "M. Summerfield, C. R. Foster, W. C. Swan, Flow Separation in Overexpanded Supersonic Exhaust Nozzles, "
                          "Jet Propulsion 24(9), 1954 (p_e < about 0.4 p_a); R. H. Schmucker, Flow Processes in Overexpanded "
                          "Chemical Rocket Nozzles, Part 1, NASA TM-77396, 1984 (p_sep / p_a = (1.88 M - 1)^-0.64)",
             "verification": [], "validation": [],
             "notes": "Screening only: says whether a full-flowing nozzle is plausible, not what the separated thrust is. The "
                      "thrust against altitude assumes a full-flowing nozzle (NOZ-03, NOZ-04)."},
        ] + hybrid_methods() + testdata_methods() + mc_methods() + structures_methods() + aero_methods() + liquid_methods() + cfd_methods() + opt_methods() + bench_methods(),
    }


# T28 (CFD-01, CFD-02, CFD-11; ADR-031): the flow field of the nozzle and its plume. Always an ESTIMATE: one gas that does not react.
def cfd_methods() -> list[dict]:
    solver = ("E. F. Toro, M. Spruce and W. Speares, Restoration of the contact surface in the HLL-Riemann solver, Shock Waves 4, 1994; S. F. Davis, Simplified second-order Godunov-type methods, SIAM Journal on Scientific "
              "and Statistical Computing 9(3), 1988; B. van Leer, Towards the ultimate conservative difference scheme V, Journal of Computational Physics 32, 1979; J. Blazek, Computational Fluid Dynamics, 3rd ed., 2015")
    exact = ["V-CFD-01", "V-CFD-02", "V-CFD-04", "V-CFD-05", "verify_T28 S1 to S7", "verify_T28 N1"]
    return [
        {"method_id": "cfd.euler", "title": "Flow field without friction (Euler equations)", "module": "cfd", "kind": "estimate",
         "reference": "Finite volumes, second order, on a mesh fitted to the contour. " + solver, "verification": exact, "validation": [],
         "notes": "One perfect gas that does not react, with the engine's gamma and c*. Not combustion CFD, not conjugate heat transfer. No separation from the wall: the separation screening says when the picture cannot be real."},
        {"method_id": "cfd.laminar", "title": "Flow field with friction and heat conduction, laminar", "module": "cfd", "kind": "estimate",
         "reference": "Navier-Stokes equations with central differences for friction and conduction; checked with Couette flow, the flat plate and the pipe (H. Schlichting and K. Gersten, Boundary-Layer Theory, 9th ed., 2017)",
         "verification": ["V-CFD-03", "verify_T28 L1 to L3"], "validation": [],
         "notes": "A real motor's boundary layer is turbulent and thicker. Viscosity from a power law of temperature, one Prandtl number, adiabatic wall."},
        {"method_id": "cfd.turbulent", "title": "Flow field with friction, heat conduction and turbulence (Spalart-Allmaras)", "module": "cfd", "kind": "estimate",
         "reference": "P. R. Spalart and S. R. Allmaras, A one-equation turbulence model for aerodynamic flows, La Recherche Aerospatiale 1, 1994, without the trip; S. R. Allmaras, F. T. Johnson and P. R. Spalart, ICCFD7-1902, 2012, for the modified "
                      "vorticity and the law of the wall; E. R. van Driest, Turbulent boundary layer in compressible fluids, Journal of the Aeronautical Sciences 18, 1951. Checked with friction on a flat plate at Mach 0.5 and 3 against van Driest's "
                      "second theory as E. J. Hopkins and M. Inouye give it, AIAA Journal 9(6), 1971",
         "verification": ["verify_T32a F1 to F5"], "validation": [],
         "notes": "Steady flow, turbulent everywhere, adiabatic smooth wall. The pressure falls steeply along a nozzle, and a wall law from a flat plate is less certain there. A turbulent plume mixes sooner than measured jets do."},
        {"method_id": "cfd.plume", "title": "Exhaust plume in ambient air at rest", "module": "cfd", "kind": "estimate",
         "reference": "Checked with the length of shock cells (D. C. Pack, A note on Prandtl's formula for the wave-length of a supersonic gas jet, Quarterly Journal of Mechanics and Applied Mathematics 3, 1950) and the place of the Mach "
                      "disk (H. Ashkenas and F. S. Sherman, The structure and utilization of supersonic free jets in low density wind tunnels, Rarefied Gas Dynamics 4, 1966). Settling: E. Akervik and others, Steady solutions of the "
                      "Navier-Stokes equations by selective frequency damping, Physics of Fluids 18, 2006",
         "verification": ["verify_T28 N2", "verify_T28 N3"], "validation": [],
         "notes": "The surrounding air is taken as the exhaust gas at the ambient pressure and temperature. No mixing with air, no afterburning, no wind: the edge of the jet and everything far downstream are drawn too sharp and too long."},
        # T29 (CFD-03, CFD-04, SOL-09; ADR-032)
        {"method_id": "cfd.port", "title": "Flow in a solid motor's port with gas from the burning wall", "module": "cfd", "kind": "estimate",
         "reference": "The burning wall gives the propellant's mass flow and the temperature of its gas. Checked with F. E. C. Culick, Rotational axisymmetric mean flow and damping of acoustic waves in a solid propellant rocket, AIAA Journal 4(8), 1966, "
                      "a profile that R. Dunlap, P. G. Willoughby and R. W. Hermsen measured in a cold-flow motor, AIAA Journal 12(10), 1974; mass flow, forces and total pressure compared with the motor's own simulation",
         "verification": ["V-CFD-08", "verify_T29"], "validation": [],
         "notes": "The grain stands still at one instant. No friction, no turbulence, no particles; the flow does not change the burn rate. A port that is not round is replaced by a round one of the same area, so the flow in slots and corners is not shown. "
                  "The nozzle's inlet is a straight cone with a rounded throat."},
        {"method_id": "cfd.body", "title": "Flow round the rocket's body at zero angle of attack", "module": "cfd", "kind": "estimate",
         "reference": "Euler equations round the bodies on the rocket's axis. Checked with the Prandtl-Meyer expansion and the Taylor-Maccoll cones of NACA Report 1135, 1953, and with ogive noses against R. L. McCoy, MC DRAG: A Computer Program for Estimating "
                      "the Drag Coefficients of Projectiles, ARBRL-TR-02293, 1981",
         "verification": ["V-CFD-06", "V-CFD-07", "V-CFD-09", "verify_T29"], "validation": [],
         "notes": "Pressure drag of nose, transitions and tubes only. Friction, base drag, fins, lugs and rail buttons stay with the drag build-up. The base is followed by a rod of its own size, so the wake is not solved. Between Mach 0.95 and 1.05 the result "
                  "is the least certain."},
    ]


# T30 (OPT-01, OPT-02, OPT-03, OPT-05; ADR-033): the optimiser and the exact slopes. The methods are checked against published problems and
# against each other; what they optimise is the app's own flight, which is an estimate itself, so every result stays an ESTIMATE (PLAN 8.13).
def opt_methods() -> list[dict]:
    return [
        {"method_id": "opt.rocket", "title": "Best rocket for one goal within limits", "module": "opt", "kind": "estimate",
         "reference": "Without gradients: COBYQA, T. M. Ragonneau, Model-Based Derivative-Free Optimization Methods and Software, PhD thesis, The Hong Kong Polytechnic University, 2022. With gradients: SLSQP, D. Kraft, DFVLR-FB 88-28, 1988. "
                      "Checked with problems 35, 43 and 71 of W. Hock and K. Schittkowski, Test Examples for Nonlinear Programming Codes, 1981",
         "verification": ["V-OPT-01", "verify_T30 O1 to O5"], "validation": [],
         "notes": "The best rocket near the start, within the ranges and limits you gave; another start may lead to a better one. Every rocket is flown in three degrees of freedom; the one before and the best one are flown again in six. Strength and flutter are not part of the search."},
        {"method_id": "opt.engine", "title": "Best mixture ratio, expansion ratio and chamber pressure", "module": "opt", "kind": "estimate",
         "reference": "Shifting equilibrium (NASA CEA) times the efficiencies entered on the engine's page. The best mixture ratios of three propellant pairs are compared with D. K. Huzel and D. H. Huang, Design of Liquid Propellant Rocket Engines, NASA SP-125, 1971",
         "verification": ["V-OPT-02", "verify_T30 E1 to E3"], "validation": [],
         "notes": "For the apogee every engine is worked out again with the same thrust and the same propellant burned, and flown in the place of the rocket's motor. Cooling, injector and stability are not part of the search: look at the engine's own page after applying it."},
        {"method_id": "opt.gradients", "title": "Exact slopes of the flight in every input", "module": "opt", "kind": "estimate",
         "reference": "Automatic differentiation in forward mode, A. Griewank and A. Walther, Evaluating Derivatives, 2nd ed., SIAM, 2008. Compared with central differences and with the complex step (W. Squire and G. Trapp, SIAM Review 40, 1998, 110-112)",
         "verification": ["verify_T30 G1 to G5"], "validation": [],
         "notes": "Slopes at one design: a large change of an input bends away from them. They are exact for the app's own flight in three degrees of freedom, and as good as that flight is."},
    ]


# T19 (HYB-01..05, HYB-08; ADR-019): the hybrid engine. Code verification by V-HYB-01, -02, -06, -07 and the N2O
# properties by V-HYB-03; the published-data cases V-HYB-04 (Dyer) and V-HYB-05 (blowdown) are measured on the laptop, and
# V-HYB-05 is a known failure (FR-T19-02). Badges follow PLAN 8.13 in the engine (hybrid/results.py); the records below are
# what the credibility popover shows as the method, its reference and its verification cases.
def hybrid_methods() -> list[dict]:
    feed_note = ("Laptop measurements of the published cases are not in yet (T19's laptop round), so the feed is an ESTIMATE.")
    return [
        {"method_id": "hybrid.regression.single_port", "title": "Hybrid: single circular port, regression law r = a Gox^n",
         "module": "hybrid", "kind": "validated",
         "reference": "Marxman-type power law in the oxidizer flux, one circular port uniform along the grain; laws from "
                      "data/regression_laws.json, each with its published a, n, units, tested flux range and citation (Zilliac and "
                      "Karabeyoglu, AIAA 2006-4504, Table 2; Ito, Kamps and Nagata, J. Propulsion and Power 37(2), 2021); "
                      "custom laws pass the same validation",
         "verification": ["V-HYB-01", "V-HYB-02", "V-HYB-06"], "validation": [],
         "notes": "VERIFIED only while the oxidizer flux stays inside the law's tested range; outside it the record is OUTSIDE "
                  "VALIDATED RANGE with the time span named; a law for another oxidizer makes it an ESTIMATE (HYB-03)."},
        {"method_id": "hybrid.thermo.grid", "title": "Hybrid: thermochemistry from a precomputed O/F x Pc grid",
         "module": "hybrid", "kind": "estimate",
         "reference": "NASA CEA (pip package cea, T1) run by tools/t19/make_grids.py over O/F x ln Pc, four-point Lagrange "
                      "interpolation; nozzle by constant-gamma relations matched to the grid's vacuum thrust coefficient",
         "verification": ["V-HYB-07"], "validation": [],
         "notes": "The oxidizer enters at the library pair's state (N2O gas at 298.15 K); liquid injection lowers c* by about 1 %, "
                  "absorbed by the combustion efficiency. Outside the grid the engine clamps to its edge and warns."},
        {"method_id": "hybrid.feed.n2o_blowdown", "title": "Hybrid feed: self-pressurising N2O blowdown, equilibrium tank",
         "module": "hybrid", "kind": "estimate",
         "reference": "Homogeneous equilibrium tank (mass and internal energy in a fixed volume) with an optional lumped wall; "
                      "N2O properties from CoolProp 8.0.0 (Lemmon and Span 2006, J. Chem. Eng. Data 51, 785-850); vapour phase "
                      "after liquid run-out; compared with Zilliac and Karabeyoglu 2005 test 1 (AIAA 2005-3549, inputs from "
                      "Fernandez 2009, RIT MS thesis)",
         "verification": ["V-HYB-02", "V-HYB-03"], "validation": [],
         "notes": "The equilibrium tank misses the early pressure dip and the vapour-phase decay of the "
                  "published test (V-HYB-05): up to 35 % high in pressure. Every project from before T32a keeps it; the model with liquid and vapour apart passes that test."},
        {"method_id": "hybrid.feed.n2o_blowdown_apart", "title": "Hybrid feed: self-pressurising N2O blowdown, liquid and vapour apart",
         "module": "hybrid", "kind": "estimate",
         "reference": "G. Zilliac and M. A. Karabeyoglu, Modeling of Propellant Tank Pressurization, AIAA 2005-3549, as written in J. E. Zimmerman, B. S. Waxman, B. J. Cantwell and G. Zilliac, Review and Evaluation of Models "
                      "for Self-Pressurizing Propellant Tank Dynamics, AIAA 2013-4045 (eqs. 24 to 29, tables 1 and 4); vapour discharge coefficient 0.84, J. A. Perry, Trans. ASME 71, 1949, 757; N2O properties from CoolProp 8.0.0",
         "verification": ["V-HYB-02", "V-HYB-03", "verify_T32a T1 to T3"], "validation": [],
         "notes": "Within 10 % in pressure at every point of one published test, a 35 litre tank (V-HYB-05), and 4 % in the time the liquid lasts. The evaporation factor is the mean of five published values, which lie "
                  "between 240 and 1000; the value found on that test is left out. With 240 the same test is 13.5 % off, with 1000 it is 8 %: a tank of another shape can differ by as much."},
        {"method_id": "hybrid.feed.gox_regulated", "title": "Hybrid feed: regulated gaseous oxygen",
         "module": "hybrid", "kind": "estimate",
         "reference": "Ideal-gas oxygen at a regulated pressure through a compressible orifice (choked or not), with an optional "
                      "supply bottle in isentropic blowdown once below the set pressure",
         "verification": ["V-HYB-02"], "validation": [],
         "notes": "No published test of this feed is a validation case yet."},
        {"method_id": "hybrid.feed.n2o_pressurant", "title": "Hybrid feed: N2O topped with helium",
         "module": "hybrid", "kind": "estimate",
         "reference": "Subcooled liquid N2O under helium (regulated, or a fixed charge expanding isentropically); ullage N2O "
                      "saturated at the fill temperature; CoolProp 8.0.0 properties",
         "verification": ["V-HYB-02", "V-HYB-03"], "validation": [],
         "notes": "The burn ends at liquid run-out: the gas phase after it is not modelled (stated on the result)."},
        {"method_id": "hybrid.feed.constant", "title": "Hybrid feed: constant oxidizer flow",
         "module": "hybrid", "kind": "estimate",
         "reference": "A given oxidizer mass flow for a given duration or oxidizer mass",
         "verification": ["V-HYB-01", "V-HYB-02"], "validation": [],
         "notes": "An idealised feed for sizing and studies; the motor's other methods set the badge."},
        {"method_id": "hybrid.injector.dyer", "title": "Injector: Dyer non-homogeneous non-equilibrium (NHNE) two-phase flow",
         "module": "hybrid", "kind": "estimate",
         "reference": "Dyer, Doran, Dunn et al., Modeling feed system flow physics for self-pressurizing propellants, AIAA "
                      "2007-5702, in Solomon's corrected form; choked below the HEM critical pressure (FR-T19-01 A); SPI and HEM "
                      "shown beside it; compared with Waxman, Zimmerman, Cantwell and Zilliac, AIAA 2013-3636, injector 3",
         "verification": [], "validation": [],
         "notes": "One published injector (V-HYB-04, verify_T19 D1, measured on the laptop). Cd and the hole area are inputs; "
                  "nothing is fitted."},
    ]


# T20 (TST-03, TST-04, TST-06, TST-07, TST-09; ADR-020): the Test Data module. Reduction is code-verified on planted records
# (verify_T20 R2); the published static fire V-TST-01 is a known failure (FR-T20-01: no same-firing source yet), so every
# reduced or calibrated value is an ESTIMATE (PLAN 8.13).
def testdata_methods() -> list[dict]:
    cal_ref = ("Weighted least squares of a reduced-order design model to the processed record (Pc and thrust inside the burn), "
               "the rate parameter fitted as ln(r_ref); covariance s^2 (J^T J)^-1, Student t intervals, delta method for a")
    return [
        {"method_id": "testdata.reduction", "title": "Test data reduction: c*, Cf, Cd, O/F, Isp, total impulse, class",
         "module": "test_data", "kind": "estimate",
         "reference": "Tare (mean before, or linear before/after), 7-sample Hampel despiking, zero-phase second-order Butterworth "
                      "at fs/20, burn start and end at 5 % of the processed peak (draggable), trapezoid integrals; c* = Pc At / mdot, "
                      "Cf = F / (Pc At), Isp = It / (g0 m); cold-flow Cd as the mean of per-point Cd with its standard error; "
                      "TST-09 trim at 5 % of the peak and reduction to 32 points keeping the peak and the impulse",
         "verification": ["verify_T20 R2", "verify_T20 B1", "verify_T20 D1", "verify_T20 R3"], "validation": [],
         "notes": "Validation against a published static fire is open: V-TST-01's totals are certification values, not the firing's "
                  "(FR-T20-01, known failure until a same-firing source is read)."},
        {"method_id": "testdata.calibration.solid_bates", "title": "Calibration: solid BATES grain (burn-rate a, n; efficiencies)",
         "module": "test_data", "kind": "estimate", "reference": cal_ref + "; BATES grain burnback, the ignition instant a nuisance parameter",
         "verification": ["verify_T20 C1"], "validation": [],
         "notes": "Coverage of the stated 95 % intervals checked on 100 seeded synthetic sets. With thrust only the two "
                  "efficiencies cannot be told apart: the fit refuses unless one is held. The full solid engine is not called "
                  "inside the fit (backlog)."},
        {"method_id": "testdata.calibration.hybrid_single_port",
         "title": "Calibration: hybrid single port (regression a, n; efficiencies)",
         "module": "test_data", "kind": "estimate", "reference": cal_ref + "; exact port integral for any oxidizer history",
         "verification": ["verify_T20 C1"], "validation": [],
         "notes": "As the solid calibration; a and n from one firing are correlated (multi-firing fits are in the backlog)."},
    ]


# T21 (MC-04, MC-06, TST-08; ADR-021): the Monte Carlo's sensitivity and variance split, and the erosion fit. V-MC-01 checks the Sobol
# estimators at 65,536 base samples on an analytic function; a project uses 16 to 4096 base samples on flights that are estimates
# themselves, so its indices are outside that case and stay an ESTIMATE (PLAN 8.13).
def mc_methods() -> list[dict]:
    return [
        {"method_id": "mc.sobol", "title": "Sensitivity: Sobol first-order and total indices",
         "module": "mc", "kind": "estimate",
         "reference": "First order: A. Saltelli et al., Computer Physics Communications 181 (2010) 259-270; total: M. J. W. Jansen, "
                      "Computer Physics Communications 117 (1999) 35-43; outputs centred on their mean; percentile bootstrap over the "
                      "base rows; inputs joined by a correlation form one group",
         "verification": ["V-MC-01", "verify_T21 E1", "verify_T21 S1"], "validation": [],
         "notes": "The estimators are checked on the Ishigami function with 65,536 base samples; a project's indices come from far "
                  "fewer flights: read each one with its 95 % interval."},
        {"method_id": "mc.split", "title": "Monte Carlo: variance split by source",
         "module": "mc", "kind": "estimate",
         "reference": "Least squares of each output on every draw (a linear and a quadratic term each); a source's share = "
                      "Cov(fitted part, output) / Var(output); the rest (interactions) = 1 - R^2 (ADR-021 decision 7)",
         "verification": ["verify_T21 M6"], "validation": [],
         "notes": "The shares add up to 1 exactly. The motor's part is compared with a linearised estimate (verify_T21 M6). Correlated "
                  "inputs of two sources share the variance they have in common."},
        {"method_id": "testdata.erosion.pressure", "title": "Test data: throat erosion coefficient from a static fire",
         "module": "test_data", "kind": "estimate",
         "reference": "openMotor's pressure-linked erosion inverted, c_e = (D_post - D_pre) / (2 integral Pc dt); uncertainty from the "
                      "diameters, the pressure noise and the transducer calibration (GUM)",
         "verification": ["V-SOL-12", "verify_T21 F1"], "validation": [],
         "notes": "Checked on synthetic static fires made by the app's own solver; no published firing with both throat diameters and a "
                  "readable pressure trace was found (backlog)."},
    ]


# T22 (STR-01, STR-02, STR-10, AER-09..12; ADR-022): loads, flutter, heating and the aerodynamic extensions. The formulas are checked
# against closed forms and published examples; no published loads, flutter flight or roll measurement of a rocket like the user's was
# found, so all of them stay an ESTIMATE (PLAN 8.13).
def structures_methods() -> list[dict]:
    return [
        {"method_id": "structures.loads", "title": "Loads, stresses and buckling along the body",
         "module": "structures", "kind": "estimate",
         "reference": "Free body with rigid-body inertial relief; P/A +- M r/I; NASA SP-8007 (rev. 1968) for local buckling; Euler's column",
         "verification": ["verify_T22 L1", "verify_T22 L2", "verify_T22 K1"], "validation": [],
         "notes": "The diagrams close at both ends and match the closed forms of a uniform free body. Couplers and inner tubes carry no "
                  "load of their own, and the gust is the one you enter."},
        {"method_id": "structures.flutter", "title": "Fin flutter (NACA TN 4197)",
         "module": "structures", "kind": "estimate",
         "reference": "D. J. Martin, NACA TN 4197 (1958), eq. 16; J. K. Bennett, Peak of Flight 615 (2023)",
         "verification": ["V-STR-01", "verify_T22 F2"], "validation": [],
         "notes": "Agrees with a published worked example. A screening for a solid, uniform fin clamped at its root, compared with tests up "
                  "to about Mach 1.5."},
        {"method_id": "structures.heating", "title": "Aerodynamic heating screening",
         "module": "structures", "kind": "estimate",
         "reference": "Total temperature; recovery temperature with the turbulent recovery factor of Tucker and Maslen, NACA TN 2296 (1951), eq. 19",
         "verification": ["V-AERO-04", "verify_T22 H1"], "validation": [],
         "notes": "The air's temperature at the surface, not the skin's: how fast a wall heats is left out."},
    ]


def aero_methods() -> list[dict]:
    return [
        {"method_id": "aero.high_alpha", "title": "Body lift at high angle of attack",
         "module": "aero", "kind": "estimate",
         "reference": "L. H. Jorgensen, NASA TR R-474 (1977), eqs. 2.12 and 2.22, Figs. 4 and 5",
         "verification": ["verify_T22 A9"], "validation": [],
         "notes": "The crossflow curves were read from the report's figures by eye (about 5 %). The flight does not use this method."},
        {"method_id": "aero.misalignment", "title": "Roll from a fin misalignment",
         "module": "aero", "kind": "estimate",
         "reference": "S. Niskanen, OpenRocket technical documentation (2013), section 3.4: roll forcing against roll damping",
         "verification": ["verify_T22 A10"], "validation": [],
         "notes": "Every fin turned by the same angle in the same sense: the worst case of a building tolerance."},
        {"method_id": "aero.weathercock", "title": "Weathercocking angle",
         "module": "aero", "kind": "estimate",
         "reference": "NASA Glenn Research Center, Beginner's Guide to Rockets, Rocket Weather Cocking",
         "verification": ["verify_T22 A11"], "validation": [],
         "notes": "The largest angle by which a stable rocket turns into the wind as it leaves the rail."},
    ]


# T26 (LIQ-01..17, ADR-029): the liquid engine. Everything is a screening or an estimate; the numbers behind each line are in results/T26.
def liquid_methods() -> list[dict]:
    m = "liquid"
    return [
        {"method_id": "liquid.performance", "title": "Liquid engine: performance, flows, throat, tanks", "module": m, "kind": "estimate",
         "reference": "NASA CEA shifting equilibrium times one efficiency on c* and one on the vacuum thrust coefficient; chamber by characteristic length and contraction ratio (NASA SP-125); compared with the "
                      "Apollo lunar module ascent engine (NASA TN D-7082, MSC-07230)",
         "verification": ["V-LIQ-01", "V-LIQ-02", "verify_T26 L3"], "validation": [],
         "notes": "The Apollo engine is met with the app's default efficiencies, not with its own measured ones: thrust per flow, flows, throat, tanks and helium within 3 %. One engine is a check, not a validated range."},
        {"method_id": "liquid.coupled", "title": "Liquid engine: chamber, injector and feed solved together", "module": m, "kind": "estimate",
         "reference": "Incompressible orifice, valve (Cv) and pipe friction against the throat's flow; Newton's method with a step limit (ADR-029)",
         "verification": ["verify_T26 L4"], "validation": [],
         "notes": "Steady state. An operating point that does not converge is named and gives no numbers."},
        {"method_id": "liquid.heat", "title": "Wall temperature and coolant: one-dimensional jacket", "module": m, "kind": "estimate",
         "reference": "Bartz's heat flux in enthalpy form; Gnielinski's equation for the coolant with Krasnoshchekov and Protopopov's property correction above the critical pressure; ribs as fins; real-fluid coolant (CoolProp); "
                      "compared with the RL10A-3-3A at test point 1 (NASA TM-107318) and the hydrogen-cooled channel-wall cylinder of NASA Lewis (NASA TM X-73665, CR-165241)",
         "verification": ["V-LIQ-03", "V-LIQ-04", "verify_T26 H3"], "validation": [],
         "notes": "Screening. Nothing is fitted: the RL10's coolant rise is met within 15 %, wall and flux within 20 %. The jacket's pressure drop is not validated: for the RL10 it comes out at 41 psi against 226 psi in the test. Curvature of the throat, coking and boiling are left out."},
        {"method_id": "liquid.film", "title": "Film cooling (entrainment model)", "module": m, "kind": "estimate",
         "reference": "NASA SP-8124, Liquid Rocket Engine Self-Cooled Combustion Chambers (1977), Appendices A and B",
         "verification": ["verify_T26 H4"], "validation": [],
         "notes": "Screening. The film's entrainment multiplier is yours to change; the impulse lost is that of a film that never mixes, so it is the greatest loss."},
        {"method_id": "liquid.cycle", "title": "Turbopump cycle power balance", "module": m, "kind": "estimate",
         "reference": "Isentropic pump head of the real fluid; turbine work from the drive gas's heat capacity (NASA CEA; NASA SP-8110 Table III for kerosene); compared with the RL10A-3-3A (NASA CR-190786), J-2 and F-1 (NASA SP-8107)",
         "verification": ["V-LIQ-05", "V-LIQ-06", "verify_T26 C1"], "validation": [],
         "notes": "Screening: not turbomachinery design. Efficiencies are inputs. A cycle that does not balance is refused with the greatest chamber pressure that would."},
        {"method_id": "liquid.stability", "title": "Acoustic modes and chugging", "module": m, "kind": "estimate",
         "reference": "Closed cylinder modes (NASA SP-194, chapter 3); one dead time and one residence time per chamber (Summerfield 1951, NASA TN D-3080)",
         "verification": ["V-LIQ-07"], "validation": [],
         "notes": "Screening for liquid and hybrid motors: it says which frequencies to look for and which way to change the injector's pressure drop. It cannot say that an engine is stable."},
        {"method_id": "liquid.dry_mass", "title": "Engine dry mass (rough estimate)", "module": m, "kind": "estimate",
         "reference": "Shells, injector plate and turbopumps from geometry, materials and power; compared with the lunar module ascent engine, RL10A-3-3A and J-2",
         "verification": ["verify_T26 M1"], "validation": [],
         "notes": "Within a factor of two of three published engines. It enters the rocket's mass budget only when you choose it."},
    ]


# T30a (FLT-25; ADR-035): what the bench sends is read back by receivers that were not written with it; the sensors are models, so the result stays an ESTIMATE.
def bench_methods() -> list[dict]:
    return [
        {"method_id": "flight.bench", "title": "Simulated sensors sent to a flight computer", "module": "flight", "kind": "estimate",
         "reference": "The solved flight in six degrees of freedom read by sensor models with noise, offset and resolution, each line sent at its own moment. Text lines read back by two independent receivers, MAVLink by pymavlink (common messages, HIL_SENSOR and HIL_GPS)",
         "verification": ["verify_T30a C1, C2, J1, J2, E1 to E3"], "validation": [],
         "notes": "Open loop: the flight was worked out before the test, and what the computer fires has no effect on it. The noise is the one you set, not that of the real sensor; vibration, drift with temperature and wind at the pressure ports are left out. Tried with software at the other end and through virtual serial ports, not yet with a flight computer."},
    ]


def text() -> str:
    return json.dumps(build(), indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str]) -> int:
    t = text()
    if "--check" in argv:
        same = OUT.is_file() and OUT.read_text(encoding="utf-8") == t
        print(f"methods.json {'matches' if same else 'DIFFERS from'} a fresh build from results/T1")
        return 0 if same else 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(t, encoding="utf-8", newline="\n")
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
