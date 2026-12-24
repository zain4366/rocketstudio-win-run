"""Write validation/cases/V-THERMO-xx/case.yaml and source.md for T1. Standard library only.

case.yaml files are written as JSON, which is valid YAML 1.2, so every tool can read them
with the standard library (no PyYAML dependency).  Re-running this script regenerates the
files byte-identically; edit the tables here, not the generated files.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "validation" / "cases"
ING = json.loads((ROOT / "data" / "propellants" / "ingredients.json").read_text(encoding="utf-8"))
ING = {r["id"]: r for r in ING["ingredients"]}
AW = {"H": 1.008, "C": 12.011, "N": 14.007, "O": 15.999, "K": 39.0983}

PSIA = 6894.757293168          # Pa per psia (CEA's own conversion gives 68.9473044580956 bar
                               # for 1000 psia; RP-1311 cases use the printed chamber value)

# PLAN 8.3 tolerances (proposed, frozen at G1). Relative errors.
TOL_CANTERA = {"Tc_K": 0.005, "M_kg_mol": 0.005, "gamma_s": 0.01, "cstar_m_s": 0.005,
               "Isp_vac_s": 0.01}
TOL_PUBLISHED = 0.015
# T1 proposal for the wrapper check (same solver, legacy interface vs our Python wrapper):
# printed 15-digit values; baselines last regenerated at CEA v3.3.3, the 3.3.4 changelog
# notes small equilibrium changes, hence 5e-4 rather than round-off.
TOL_WRAPPER = 5.0e-4
TOL_WRAPPER_TRANSPORT = 5.0e-4
TOL_WRAPPER_X = 1.0e-3          # mole fractions >= 1e-3, relative

# Database reactant enthalpies used by the Cantera side (from NASA thermo.inp as shipped
# with CEA 3.3.4: the assigned-enthalpy records of the reactant species).
DB = {
    "RP-1":  {"formula": {"C": 1.0, "H": 1.95}, "h_J_per_mol": -24717.7, "T": 298.15,
              "source": "thermo.inp RP-1 (Mehta et al. AIAA 95-2962), h = -24717.700 J/mol at 298.15 K"},
    "O2(L)": {"formula": {"O": 2.0}, "h_J_per_mol": -12979.0, "T": 90.17,
              "source": "thermo.inp O2(L) (McBride 1996), h = -12979.000 J/mol at 90.170 K"},
    "H2(L)": {"formula": {"H": 2.0}, "h_J_per_mol": -9012.0, "T": 20.27,
              "source": "thermo.inp H2(L) (McBride 1996), h = -9012.000 J/mol at 20.270 K"},
    "CH4(L)": {"formula": {"C": 1.0, "H": 4.0}, "h_J_per_mol": -89233.0, "T": 111.643,
               "source": "thermo.inp CH4(L) (McBride 1996), h = -89233.000 J/mol at 111.643 K"},
    "N2O":   {"formula": {"N": 2.0, "O": 1.0}, "h_J_per_mol": 81600.0, "T": 298.15,
              "source": "thermo.inp N2O gas (Gurvich 1989), dHf(298.15) = 81600.000 J/mol"},
}


def ing_h_J_per_mol(rec):
    if rec.get("dHf_kJ_per_mol") is not None:
        return rec["dHf_kJ_per_mol"] * 1000.0
    fw = sum(n * AW[e] for e, n in rec["formula"].items())
    return rec["dHf_kJ_per_kg"] * fw          # kJ/kg * g/mol = J/mol


def cantera_reactant(name, role, fraction=1.0):
    if name in DB:
        d = DB[name]
        return {"role": role, "fraction": fraction, "cea_name": name, "formula": d["formula"],
                "h_J_per_mol": d["h_J_per_mol"], "T_K": d["T"], "source": d["source"]}
    rec = ING[name]
    return {"role": role, "fraction": fraction, "cea_name": name, "formula": rec["formula"],
            "h_J_per_mol": ing_h_J_per_mol(rec), "T_K": rec["T_K"],
            "source": "data/propellants/ingredients.json: " + rec["source"]}


def write(case_id, case, source_md):
    d = CASES / case_id
    d.mkdir(parents=True, exist_ok=True)
    case = {"id": case_id, **case}
    (d / "case.yaml").write_text(json.dumps(case, indent=2) + "\n", encoding="utf-8")
    (d / "source.md").write_text(source_md.strip() + "\n", encoding="utf-8")


OMIT_5 = [
    "COOH", "C2", "C2H", "CHCO,ketyl", "C2H2,vinylidene", "CH2CO,ketene", "C2H3,vinyl",
    "CH3CO,acetyl", "C2H4O,ethylen-o", "CH3CHO,ethanal", "CH3COOH", "(HCOOH)2",
    "C2H5", "C2H6", "CH3N2CH3", "CH3OCH3", "C2H5OH", "CCN", "CNC", "C2N2",
    "C2O", "C3", "C3H3,propargyl", "C3H4,allene", "C3H4,propyne", "C3H4,cyclo-",
    "C3H5,allyl", "C3H6,propylene", "C3H6,cyclo-", "C3H6O", "C3H7,n-propyl",
    "C3H7,i-propyl", "C3H8", "C3H8O,1propanol", "C3H8O,2propanol", "C3O2",
    "C4", "C4H2", "C4H4,1,3-cyclo-", "C4H6,butadiene", "C4H6,2-butyne", "C4H6,cyclo-",
    "C4H8,1-butene", "C4H8,cis2-buten", "C4H8,tr2-butene", "C4H8,isobutene", "C4H8,cyclo-",
    "(CH3COOH)2", "C4H9,n-butyl", "C4H9,i-butyl", "C4H9,s-butyl", "C4H9,t-butyl",
    "C4H10,isobutane", "C4H10,n-butane", "C4N2", "C5", "C5H6,1,3cyclo-", "C5H8,cyclo-",
    "C5H10,1-pentene", "C5H10,cyclo-", "C5H11,pentyl", "C5H11,t-pentyl", "C5H12,n-pentane",
    "C5H12,i-pentane", "CH3C(CH3)2CH3", "C6H2", "C6H5,phenyl", "C6H5O,phenoxy",
    "C6H6", "C6H5OH,phenol", "C6H10,cyclo-", "C6H12,1-hexene", "C6H12,cyclo-",
    "C6H13,n-hexyl", "C7H7,benzyl", "C7H8", "C7H8O,cresol-mx", "C7H14,1-heptene",
    "C7H15,n-heptyl", "C7H16,n-heptane", "C8H8,styrene", "C8H10,ethylbenz",
    "C8H16,1-octene", "C8H17,n-octyl", "C8H18,isooctane", "C8H18,n-octane",
    "C9H19,n-nonyl", "C10H8,naphthale", "C10H21,n-decyl", "C12H9,o-bipheny", "C12H10,biphenyl",
    "Jet-A(g)", "HNCO", "HNO", "HNO2", "HNO3", "HCCN", "HCHO,formaldehy", "HCOOH",
    "NH", "NH2", "NH2OH", "NCN", "N2H2", "NH2NO2", "N2H4", "H2O2",
    "(HCOOH)2", "C6H6(L)", "C7H8(L)", "C8H18(L),n-octa", "Jet-A(L)", "H2O(s)", "H2O(L)",
]

RP1311_SOURCE = """# {id} source

- Problem: NASA RP-1311 Example {ex} (Gordon & McBride, NASA RP-1311, 1994/1996), input
  `test/main_interface/example{ex}.inp` in github.com/nasa/cea.
- Reference values: `example{ex}.out` (copied here unchanged, sha256 in reference.json), the
  output of NASA CEA's legacy text interface, last regenerated in the CEA repository at
  v3.3.3 (commit 059439a, 2026-08-24). Extracted to SI by `tools/thermo_ref/extract_rp1311.py`.
- Licence: NASA CEA is Apache-2.0; the example files are redistributed with attribution
  (see NOTICE.md).
- What this checks: our Python wrapper (`rocketstudio.thermo`) against the same solver run
  through a different interface: input handling, station mapping and every unit conversion.
  It does not check physics; V-THERMO-10..15 (Cantera) and 20..21 (published tables) do.
- Tolerance: {tol} relative (T1 proposal, written before the first run; see case.yaml).
{extra}"""


def rp1311_cases():
    common_tol = {"thermo": TOL_WRAPPER, "transport": TOL_WRAPPER_TRANSPORT,
                  "mole_fraction": TOL_WRAPPER_X, "mole_fraction_floor": 1.0e-3}
    write("V-THERMO-01", {
        "title": "RP-1311 Example 8: LH2/LOX rocket, IAC, shifting equilibrium",
        "kind": "rp1311_rocket", "reference_table": "rocket_equilibrium", "model": "shifting",
        "inputs": {"propellants": {"fuel": [["H2(L)", 1.0, 20.27]], "oxidizer": [["O2(L)", 1.0, 90.17]]},
                   "of": 5.55157, "pc_from_reference": True, "transport": False},
        "columns": [{"col": 2, "pe_ratio": 10.0}, {"col": 3, "pe_ratio": 100.0},
                    {"col": 4, "pe_ratio": 1000.0}, {"col": 5, "skip": "subsonic area ratio (not exposed)"},
                    {"col": 6, "eps": 25.0}, {"col": 7, "eps": 50.0}, {"col": 8, "eps": 75.0}],
        "tolerance": common_tol,
    }, RP1311_SOURCE.format(id="V-THERMO-01", ex=8, tol=TOL_WRAPPER, extra=""))
    write("V-THERMO-02", {
        "title": "RP-1311 Example 11: Li/F2 rocket with ions and transport properties",
        "kind": "rp1311_rocket", "reference_table": "rocket_equilibrium", "model": "shifting",
        "inputs": {"propellants": {"fuel": [["Li(cr)", 1.0, 298.15]], "oxidizer": [["F2(L)", 1.0, 85.02]]},
                   "of_from_reference": True, "pc_from_reference": True, "ions": True,
                   "transport": True},
        "columns": [{"col": 2, "pe_ratio": 68.0457}, {"col": 3, "skip": "subsonic area ratio (not exposed)"},
                    {"col": 4, "eps": 10.0}, {"col": 5, "eps": 20.0}, {"col": 6, "eps": 100.0}],
        "tolerance": common_tol,
    }, RP1311_SOURCE.format(id="V-THERMO-02", ex=11, tol=TOL_WRAPPER,
                            extra="- Also checks viscosity (millipoise -> Pa s), conductivity and Prandtl number.\n"))
    write("V-THERMO-03", {
        "title": "RP-1311 Example 12: MMH/N2O4 rocket, frozen composition from the throat",
        "kind": "rp1311_rocket", "reference_table": "rocket_frozen", "model": "frozen_throat",
        "inputs": {"propellants": {"fuel": [["CH6N2(L)", 1.0, None]], "oxidizer": [["N2O4(L)", 1.0, None]]},
                   "of": 2.5, "pc_from_reference": True, "transport": False,
                   "only": ["CO", "CO2", "H", "HNO", "HO2", "H2", "H2O", "H2O2", "N", "NO", "NO2",
                            "N2", "N2O", "O", "OH", "O2", "HCO", "NH", "CH4", "NH2", "NH3",
                            "H2O(L)", "C(gr)"]},
        "columns": [{"col": 2, "pe_ratio": 68.0457}] + [
            {"col": 3 + i, "eps": e} for i, e in enumerate([5.0, 10.0, 25.0, 50.0, 75.0, 100.0, 150.0, 200.0])],
        "tolerance": common_tol,
    }, RP1311_SOURCE.format(id="V-THERMO-03", ex=12, tol=TOL_WRAPPER,
                            extra="- The legacy output prints only the frozen tables for this case.\n"))
    write("V-THERMO-04", {
        "title": "RP-1311 Example 13: N2H4/Be/H2O2 tripropellant, BeO(L) inserted",
        "kind": "rp1311_rocket", "reference_table": "rocket_equilibrium", "model": "shifting",
        "inputs": {"propellants": {"fuel": [["N2H4(L)", 0.8, 298.15], ["Be(a)", 0.2, 298.15]],
                                   "oxidizer": [["H2O2(L)", 1.0, 298.15]]},
                   "of_from_reference": True, "pc_from_reference": True, "insert": ["BeO(L)"],
                   "transport": False},
        "columns": [{"col": 2, "pe_ratio": 3.0}, {"col": 3, "pe_ratio": 10.0},
                    {"col": 4, "pe_ratio": 30.0}, {"col": 5, "pe_ratio": 300.0}],
        "exclude": {"reason": "cp and gamma_s are undefined where BeO(L) is at its melting point "
                              "(CEA prints cp = 0, gamma_s < 1 at the throat and first exit); "
                              "compared quantities exclude cp and gamma_s where reference cp == 0",
                    "rule": "cp_zero"},
        "tolerance": common_tol,
    }, RP1311_SOURCE.format(id="V-THERMO-04", ex=13, tol=TOL_WRAPPER,
                            extra="- Reference is printed in calories/psia/ft-s; converted to SI by the extractor.\n"))
    write("V-THERMO-05", {
        "title": "RP-1311 Example 5: HP equilibrium, AP/Al/binder with a custom reactant (RQ3)",
        "kind": "rp1311_equilibrium", "problem": "HP",
        "inputs": {"reactants": [
            ["NH4CLO4(I)", 0.7206, 298.15],
            [{"id": "CHOS-Binder", "formula": {"C": 1.0, "H": 1.86955, "O": 0.031256, "S": 0.008415},
              "dHf_kJ_per_mol": -2999.082 * 4.184 / 1000.0, "T_K": 298.15,
              "source": "RP-1311 Example 5 input (h,cal=-2999.082)"}, 0.1858, 298.15],
            ["AL(cr)", 0.09, 298.15], ["MgO(cr)", 0.002, 298.15], ["H2O(L)", 0.0016, 298.15]],
            "basis": "mass", "omit": OMIT_5, "p_from_reference": True, "transport": False},
        "tolerance": common_tol,
    }, RP1311_SOURCE.format(id="V-THERMO-05", ex=5, tol=TOL_WRAPPER,
                            extra="- The binder is passed as an inline custom reactant (formula + enthalpy), so this\n  case is also RQ3 evidence for the custom-reactant path.\n"))
    write("V-THERMO-06", {
        "title": "RP-1311 Example 14: TP equilibrium H2/O2 with condensed water",
        "kind": "rp1311_equilibrium", "problem": "TP",
        "inputs": {"reactants": [["H2(L)", 100.0, None], ["O2(L)", 60.0, None]], "basis": "moles",
                   "p_from_reference": True, "T_from_reference": True, "transport": False},
        "tolerance": common_tol,
    }, RP1311_SOURCE.format(id="V-THERMO-06", ex=14, tol=TOL_WRAPPER,
                            extra="- Checks M (1/n) and MW as water condenses between 305 K and 300 K.\n"))


PAIRS = [
    ("V-THERMO-10", "LOX/RP-1", [("RP-1", "fuel")], [("O2(L)", "oxidizer")], [2.0, 2.6, 3.0],
     [2.0e6, 7.0e6, 20.0e6], 20.0, ["C(gr)"], "auto"),
    ("V-THERMO-11", "LOX/LH2", [("H2(L)", "fuel")], [("O2(L)", "oxidizer")], [4.0, 6.0, 8.0],
     [2.0e6, 7.0e6, 20.0e6], 20.0, [], "never"),
    ("V-THERMO-12", "LOX/CH4", [("CH4(L)", "fuel")], [("O2(L)", "oxidizer")], [2.8, 3.4, 4.0],
     [2.0e6, 7.0e6, 20.0e6], 20.0, ["C(gr)"], "auto"),
    ("V-THERMO-13", "N2O/HTPB", [("HTPB", "fuel")], [("N2O", "oxidizer")], [5.0, 7.0, 9.0],
     [1.0e6, 3.0e6, 6.0e6], 8.0, ["C(gr)"], "auto"),
    ("V-THERMO-14", "N2O/paraffin", [("paraffin", "fuel")], [("N2O", "oxidizer")], [6.0, 8.0, 10.0],
     [1.0e6, 3.0e6, 6.0e6], 8.0, ["C(gr)"], "auto"),
    ("V-THERMO-15", "KNSB", [("sorbitol", "fuel")], [("KNO3", "oxidizer")], [1.5, 65.0 / 35.0, 70.0 / 30.0],
     [1.0e6, 3.0e6, 6.0e6], 8.0,
     # Cantera 3.2 nasa_condensed.yaml names (venvdev log, T1): one solid K2CO3(s), KOH(a)/(b)
     ["K2CO3(s)", "K2CO3(L)", "KOH(a)", "KOH(b)", "KOH(L)", "C(gr)"], "always"),
]


def cantera_cases():
    for cid, pair, fuels, oxids, ofs, pcs, eps, cond, mp in PAIRS:
        reac = [cantera_reactant(n, r) for n, r in fuels + oxids]
        prop = {"fuel": [[n, 1.0, cantera_reactant(n, r)["T_K"]] for n, r in fuels],
                "oxidizer": [[n, 1.0, cantera_reactant(n, r)["T_K"]] for n, r in oxids]}
        write(cid, {
            "title": f"{pair}: NASA CEA vs independent Cantera equilibrium + isentropic expansion",
            "kind": "cantera_rocket", "pair": pair,
            "grid": {"of": ofs, "pc_Pa": pcs, "eps": eps, "models": ["shifting", "frozen_chamber"]},
            "cea": {"propellants": prop},
            "cantera": {"reactants": reac, "condensed": cond, "multiphase": mp},
            **({"scope": {"frozen_chamber": {
                "rule": "refused", "expected_code": "FROZEN_CONDENSED_UNSUPPORTED",
                "decision": "FR-T1-02 option A, 2026-11-06: frozen models are not offered when the "
                            "chamber contains condensed products; V4 checks that every point is "
                            "refused with this code and that no numbers are returned"}}}
               if pair == "KNSB" else {}),
            "tolerance": TOL_CANTERA,
            "tolerance_source": "PLAN 8.3 'VERIFIED vs Cantera (independent)', proposed, frozen at G1",
        }, f"""# {cid} source: {pair}

- Reference: `tools/thermo_ref/cantera_ref.py` run in the dev-only venv (Cantera, BSD-3-Clause),
  output `results/T1/cantera_ref.json`. Independent code: chamber HP equilibrium, isentropic
  expansion (shifting = SP equilibrium; frozen = composition fixed at the chamber), throat by
  maximum mass flux, exit by area ratio, c* = pc/G_t, c_vac = u_e + p_e/G_e.
- Shared with CEA on purpose: NASA Glenn species data (Cantera's nasa_gas.yaml and
  nasa_condensed.yaml) and the reactant enthalpies listed in case.yaml with their sources.
- Grid: O/F {ofs}, pc {[p / 1e6 for p in pcs]} MPa, area ratio {eps}; shifting and frozen-at-chamber.
- Condensed candidates (Cantera side): {cond or 'none'}; multiphase: {mp}.
- Tolerances: PLAN 8.3, relative: Tc 0.5 %, M 0.5 %, gamma 1 %, c* 0.5 %, Isp 1 % (Isp_vac).
""")


SP125_CITATION = {
    "book": "Huzel, D.K., Huang, D.H., Design of Liquid Propellant Rocket Engines, 2nd ed., "
            "NASA SP-125, 1967 (public domain; NTRS 19710019929)",
    "page": "27",
    "verified": True,
    "transcription": (
        "Transcribed in T1 (2026-11-06) from the OCR text layer of the SP-125 PDF (rrs.org mirror of "
        "NTRS 19710019929; the NTRS download failed from the session). Checks applied: (1) Is = "
        "c*·Ct/g0 holds for every row used (within the printed rounding, e.g. 5920 x 1.632 / 32.174 "
        "= 300.3 vs 300); (2) the volume mixture ratio matches rw x rho_fuel/rho_ox; (3) the notes "
        "state Tc in deg F, c* in ft/s, Is in lb-sec/lb. The scanned page image itself was not "
        "viewed; a visual check of p.27 would close the last doubt."),
    "conditions": "Notes for Tables 1-7 to 1-10: pc = 1000 psia; exit = ambient = 14.7 psia "
                  "(optimum sea-level expansion); infinite contraction ratio; adiabatic; isentropic "
                  "expansion with shifting equilibrium; cryogens at their boiling point",
}
F_TO_K = lambda f: (f + 459.67) / 1.8          # noqa: E731
FT = 0.3048


def sp125_row(rw, tc_f, mw, cstar_fts, ct, isp_s):
    return {"of": rw, "Tc_K": F_TO_K(tc_f), "M_kg_mol": mw / 1000.0, "cstar_m_s": cstar_fts * FT,
            "Cf_amb": ct, "Isp_amb_s": isp_s,
            "printed": {"rw": rw, "Tc_F": tc_f, "M": mw, "cstar_ft_s": cstar_fts, "Ct": ct, "Is_s": isp_s}}


def published_cases():
    """V-THERMO-20/21: NASA SP-125 Tables 1-9/1-10 (decision on FR-T1-01: option B, 2026-11-06)."""
    pc = 1000.0 * PSIA
    pe = 14.696 * PSIA
    common = {"kind": "published_rocket", "tolerance": TOL_PUBLISHED,
              "tolerance_source": "PLAN 8.3 'VERIFIED vs published tables', proposed",
              "decision": "FR-T1-01 option B (free NASA table instead of Sutton & Biblarz), 2026-11-06"}
    write("V-THERMO-20", {
        "title": "NASA SP-125 Table 1-9: LOX/RP-1, 1000 psia to 14.7 psia, shifting",
        "pair": "LOX/RP-1", **common,
        "citation": {**SP125_CITATION, "table": "Table 1-9, Theoretical Performance of Some High-Energy "
                                                "Cryogenic Liquid Rocket Bipropellant Combinations"},
        "cea": {"propellants": {"fuel": [["RP-1", 1.0, 298.15]], "oxidizer": [["O2(L)", 1.0, 90.17]]},
                "pc_Pa": pc, "pe_Pa": pe, "model": "shifting"},
        "rows": [sp125_row(2.00, 5760, 21.1, 5898, 1.605, 294),
                 sp125_row(2.40, 6100, 22.8, 5953, 1.620, 300),
                 sp125_row(2.56, 6150, 23.3, 5920, 1.632, 300),
                 {**sp125_row(2.73, 6200, 23.9, 5865, 1.642, 299), "M_kg_mol": None,
                  "omitted": {"M": "OCR of this value flagged as partly garbled; not used"}}],
    }, "# V-THERMO-20 source\n\n" + SP125_CITATION["book"] + ", " + "Table 1-9, p. 27.\n\n"
       + SP125_CITATION["conditions"] + ".\n\n" + SP125_CITATION["transcription"] + "\n")
    write("V-THERMO-21", {
        "title": "NASA SP-125 Table 1-10: LOX/LH2, 1000 psia to 14.7 psia, shifting",
        "pair": "LOX/LH2", **common,
        "citation": {**SP125_CITATION, "table": "Table 1-10, Theoretical Performance of Some Very-High-"
                                                "Energy Cryogenic Liquid Rocket Bipropellant Combinations"},
        "cea": {"propellants": {"fuel": [["H2(L)", 1.0, 20.27]], "oxidizer": [["O2(L)", 1.0, 90.17]]},
                "pc_Pa": pc, "pe_Pa": pe, "model": "shifting"},
        "rows": [sp125_row(4.02, 4935, 10.0, 7980, 1.578, 391)],
    }, "# V-THERMO-21 source\n\n" + SP125_CITATION["book"] + ", " + "Table 1-10, p. 27.\n\n"
       + SP125_CITATION["conditions"] + ".\n\n" + SP125_CITATION["transcription"] + "\n")


def custom_vs_db_case():
    write("V-THERMO-30", {
        "title": "RQ3: custom KNO3 (formula + dHf) reproduces CEA database KNO3(a) in KNSB 65/35",
        "kind": "custom_vs_database",
        "custom": {"fuel": [["sorbitol", 1.0, 298.15]], "oxidizer": [["KNO3", 1.0, 298.15]]},
        "database": {"fuel": [["sorbitol", 1.0, 298.15]], "oxidizer": [["KNO3(a)", 1.0, 298.15]]},
        "of": 65.0 / 35.0, "pc_Pa": 3.0e6, "eps": 8.0, "models": ["shifting", "frozen_chamber"],
        "quantities": ["Tc_K", "cstar_m_s", "Isp_vac_s", "M_kg_mol", "gamma"],
        "tolerance": 1.0e-4,
        "tolerance_source": "T1 proposal: same formula and same enthalpy at 298.15 K must give the "
                            "same answer up to solver convergence",
    }, """# V-THERMO-30 source

- Custom KNO3 in data/propellants/ingredients.json uses the formula and dHf(298.15) =
  -494000 J/mol of NASA thermo.inp species KNO3(a) (Gurvich 1982).
- The same KNSB point is solved twice, once with the custom reactant and once with CEA's
  database KNO3(a). Agreement shows the custom-reactant path (RQ3) carries formula and
  enthalpy into CEA correctly.
""")


if __name__ == "__main__":
    rp1311_cases()
    cantera_cases()
    published_cases()
    custom_vs_db_case()
    print("cases written:", sorted(p.name for p in CASES.glob("V-THERMO-*")))
